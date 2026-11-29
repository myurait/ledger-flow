import json
from collections import defaultdict
from dataclasses import dataclass, field

from ledger_flow import journal, reports
from ledger_flow.vocab import (
    APPROVAL,
    INACTIVE_STATES,
    MARK_ANCESTOR,
    MARK_REVISED,
    ORGANIZED,
    ORIGINS,
    PREFIX_STATEMENT,
    ROLE_TARGET,
    UNIT_DOCUMENT,
)

REPORT_NO_TARGET = "承認が対象を持たない"
REPORT_NO_PARENT = "整理が親を持たない"
REPORT_BAD_ORIGIN = "出所が不正"
REPORT_BAD_BASIS = "解消の根拠が不正"
REPORT_ORPHAN_APPROVAL = "対象の提案が残っていない承認"


@dataclass
class _Mark:
    revised: list = field(default_factory=list)
    inherited: set = field(default_factory=set)
    sources: set = field(default_factory=set)


@dataclass
class CheckResult:
    marks: list
    reports: list

    def as_dict(self):
        return {"marks": self.marks, "reports": self.reports}

    def to_json(self):
        return json.dumps(self.as_dict(), ensure_ascii=False, indent=2)

    def format_text(self):
        if not self.marks and not self.reports:
            return "覆される可能性のあるノードも、出所の形の報告もありません。"
        lines = []
        for mark in self.marks:
            lines.append(
                f"覆される可能性あり（{mark['kind']}）: {mark['uid']} [{mark['origin'] or '出所なし'}・{mark['unit']}]"
            )
            for reason in mark["reasons"]:
                lines.extend(f"  {line}" for line in reason_lines(reason))
        for report in self.reports:
            subject = f"{report['uid']} " if report["uid"] else ""
            lines.append(f"報告（{report['kind']}）: {subject}{report['detail']}")
        return "\n".join(lines)


def valid_basis_for(nodes, node):
    """印の計算から外す条件を満たす basis_for か。出所が承認で、basis_for の各 UID のノードがあり、そのノードを対象に持つ。"""
    if not node.basis_for or node.origin != APPROVAL:
        return False
    targets = {uid for uid, _ in node.links if node.roles.get(uid) == ROLE_TARGET}
    return all(uid in nodes and uid in targets for uid in node.basis_for)


def run_check(prov):
    """印の計算と出所の形の報告。ファイルは保存しない。"""
    nodes = prov.nodes()
    fingerprints = {}

    def current(uid):
        if uid not in fingerprints:
            fingerprints[uid] = prov.fingerprint(nodes[uid])
        return fingerprints[uid]

    recorded = index_recorded(journal.read_all(prov.store))
    statements_of = defaultdict(list)
    for node in nodes.values():
        if node.prefix == PREFIX_STATEMENT and node.path:
            statements_of[node.path].append(node.uid)

    done = {}

    def evaluate(uid, stack):
        if uid in done:
            return done[uid]
        if uid in stack:
            return None
        node = nodes[uid]
        if node.state in INACTIVE_STATES or valid_basis_for(nodes, node):
            done[uid] = None
            return None
        stack.add(uid)
        mark = _Mark()
        inherited = set()
        for parent_uid, stored in node.links:
            if parent_uid not in nodes:
                continue
            parent = nodes[parent_uid]
            now = current(parent_uid)
            if stored and stored != now:
                entry = recorded_entry(recorded, uid, parent_uid, stored)
                reason = {"kind": MARK_REVISED, "parent": parent_uid, "role": node.roles.get(parent_uid, "")}
                if parent.unit == UNIT_DOCUMENT:
                    reason["path"] = parent.text
                    reason["recorded_commit"] = entry.get("commit") if entry else None
                else:
                    reason["recorded_text"] = entry.get("text") if entry else None
                    reason["current_text"] = prov.body_of(parent)
                mark.revised.append(reason)
            parent_mark = evaluate(parent_uid, stack)
            if parent_mark:
                inherited |= parent_mark.sources
        if node.unit == UNIT_DOCUMENT:
            for statement_uid in statements_of.get(node.text, []):
                statement_mark = evaluate(statement_uid, stack)
                if statement_mark:
                    inherited |= statement_mark.sources
        stack.discard(uid)
        inherited.discard(uid)
        mark.revised.sort(key=lambda reason: reason["parent"])
        mark.sources = set(inherited)
        if mark.revised:
            mark.sources.add(uid)
        mark.inherited = inherited
        done[uid] = mark if (mark.revised or inherited) else None
        return done[uid]

    marks = []
    for uid in sorted(nodes):
        mark = evaluate(uid, set())
        if not mark:
            continue
        reasons = list(mark.revised)
        reasons += [{"kind": MARK_ANCESTOR, "ancestor": source} for source in sorted(mark.inherited)]
        node = nodes[uid]
        marks.append(
            {
                "uid": uid,
                "origin": node.origin,
                "unit": node.unit,
                "kind": MARK_REVISED if mark.revised else MARK_ANCESTOR,
                "reasons": reasons,
            }
        )
    return CheckResult(marks, _shape_reports(nodes) + reports.collect(prov))


def _shape_reports(nodes):
    reports = []
    for uid in sorted(nodes):
        node = nodes[uid]
        parents = {parent for parent, _ in node.links}
        if node.basis_for and not valid_basis_for(nodes, node):
            reports.append(
                {
                    "kind": REPORT_BAD_BASIS,
                    "uid": uid,
                    "detail": f"basis_for が、承認のノードの、対象に持つノードを指していません: {'、'.join(node.basis_for)}",
                }
            )
        if node.origin not in ORIGINS:
            if node.origin or not (node.unit == UNIT_DOCUMENT or node.baseline):
                reports.append(
                    {
                        "kind": REPORT_BAD_ORIGIN,
                        "uid": uid,
                        "detail": f"出所が一次回答・整理・補完・承認のどれでもありません: 「{node.origin}」",
                    }
                )
        elif node.origin == APPROVAL:
            if not any(node.roles.get(parent) == ROLE_TARGET for parent in parents):
                if node.said_at:
                    reports.append(
                        {
                            "kind": REPORT_ORPHAN_APPROVAL,
                            "uid": uid,
                            "detail": f"導入前の承認（発言の時点 {node.said_at}）の、対象の提案が残っていません",
                        }
                    )
                else:
                    reports.append({"kind": REPORT_NO_TARGET, "uid": uid, "detail": "承認に、対象がありません"})
        elif node.origin == ORGANIZED and not parents:
            reports.append({"kind": REPORT_NO_PARENT, "uid": uid, "detail": "整理に、親がありません"})
    return reports


def index_recorded(rows):
    """子の UID ごとに、親の UID と、その親を記録した行の対応を作る。"""
    index = defaultdict(list)
    for row in rows:
        for parent in row.get("parents") or []:
            index[(row["uid"], parent["uid"])].append(parent)
    return index


def recorded_entry(index, uid, parent_uid, stored):
    """経緯のログのうち、保存したフィンガープリントに合う親の行。無ければ最後の行。"""
    entries = index.get((uid, parent_uid), [])
    for entry in reversed(entries):
        if entry.get("fingerprint") == stored:
            return entry
    return entries[-1] if entries else None


def commit_phrase(commit):
    return f"記録した時点のコミット {commit[:7]}" if commit else "記録した時点のコミットなし"


def reason_lines(reason):
    """印の理由 1 つを、テキストの行にする。"""
    if reason["kind"] == MARK_REVISED:
        head = f"親が改定された: {reason['parent']}（{reason['role']}）"
        if "path" in reason:
            return [f"{head}文書 {reason['path']}（{commit_phrase(reason['recorded_commit'])}）"]
        return [
            head,
            f"  記録した時点: {one_line(reason['recorded_text'])}",
            f"  現在: {one_line(reason['current_text'])}",
        ]
    return [f"祖先の印が解消されていない: {reason['ancestor']}"]


def one_line(text):
    if text is None:
        return "（経緯のログに記録がありません）"
    flat = " ".join(str(text).split())
    return flat if len(flat) <= 80 else flat[:80] + "…"
