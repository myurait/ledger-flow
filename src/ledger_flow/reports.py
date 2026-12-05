import json
import subprocess
from pathlib import Path

from ledger_flow import journal
from ledger_flow.aidlc_version import version_problem
from ledger_flow.statements import split_statements
from ledger_flow.vocab import APPROVAL, PREFIX_STATEMENT, PRIMARY, STATE_VALID, SUPPLEMENT

REPORT_UNTAGGED = "タグの無い記述"
REPORT_UNREGISTERED = "登録の無い記述"
REPORT_NOT_IMPORTED = "取り込みがまだの記述"
REPORT_ORIGINAL_CHANGED = "原文の変更"
REPORT_LINK = "リンク"
REPORT_UNAPPROVED = "承認されていない補完"
REPORT_UNFOUNDED_RESAVE = "根拠の無い保存し直し"
REPORT_JOURNAL_CHANGED = "経緯のログの変更"
REPORT_PENDING = "親の指定の承認待ち"
REPORT_NEEDS_PROPOSAL = "ユーザーへの提案が要る仕様"
REPORT_AIDLC_VERSION = "AI-DLCのバージョン"

SNIPPET_LIMIT = 40


def collect(prov):
    """出所の形の報告以外の報告。ファイルは保存しない。"""
    nodes = prov.nodes()
    rows = journal.read_all(prov.store)
    reports = []
    reports += _statement_reports(prov, nodes)
    reports += _original_text_reports(nodes, rows)
    reports += _link_reports(prov, nodes)
    reports += _unapproved_supplement_reports(prov, nodes)
    reports += _unfounded_resave_reports(nodes, rows)
    reports += _pending_reports(prov, nodes)
    reports += _proposal_reports(prov, nodes)
    reports += _journal_reports(prov.store)
    reports += _aidlc_version_reports(prov)
    return reports


def _report(kind, uid, detail):
    return {"kind": kind, "uid": uid, "detail": detail}


def _snippet(text):
    flat = " ".join(str(text).split())
    return flat if len(flat) <= SNIPPET_LIMIT else flat[:SNIPPET_LIMIT] + "…"


def _statement_reports(prov, nodes):
    reports = []
    for entry in prov.config()["documents"]:
        path = entry["path"]
        text = prov.document_text(path)
        if text is None:
            continue
        statements = split_statements(text)
        before_introduction = {id(item) for item in prov.baseline_untagged(path, statements)}
        for statement in statements:
            place = f"{path}:{statement.start + 1}"
            if id(statement) in before_introduction:
                continue
            if statement.tag is None:
                reports.append(_report(REPORT_UNTAGGED, "", f"{place} {_snippet(statement.body)}"))
                continue
            node = nodes.get(statement.tag)
            if node is None:
                reports.append(
                    _report(REPORT_UNREGISTERED, statement.tag, f"{place} タグのノードがありません。取り込みで補完として保存されます")
                )
            elif node.origin not in (PRIMARY, APPROVAL) and node.text != statement.body:
                reports.append(
                    _report(REPORT_NOT_IMPORTED, node.uid, f"{place} ノードの本文が文書の記述と違います")
                )
    return reports


def _original_text_reports(nodes, rows):
    created = {}
    for row in rows:
        if row.get("before") is None and row["uid"] not in created and row.get("after"):
            created[row["uid"]] = row["after"].get("text")
    reports = []
    for uid in sorted(nodes):
        node = nodes[uid]
        if node.origin in (PRIMARY, APPROVAL) and uid in created and node.text.strip() != str(created[uid]).strip():
            reports.append(
                _report(REPORT_ORIGINAL_CHANGED, uid, f"経緯のログに残る作成の時点の本文と違います: {_snippet(created[uid])}")
            )
    return reports


def _link_reports(prov, nodes):
    reports = []
    for uid in sorted(nodes):
        node = nodes[uid]
        for parent_uid, stored in node.links:
            if parent_uid not in nodes:
                reports.append(_report(REPORT_LINK, uid, f"リンクの先のノードがありません: {parent_uid}"))
            if not stored:
                reports.append(_report(REPORT_LINK, uid, f"リンクのフィンガープリントが空です: {parent_uid}"))
        for path in sorted(item for item in {node.path} if item and not prov.inside_repo(item)):
            reports.append(_report(REPORT_LINK, uid, f"文書のパスがリポジトリの外を指しています（取得していません）: {path}"))
    reports += _cycle_reports(nodes)
    return reports


def _cycle_reports(nodes):
    """リンクをたどって自分に戻るノードごとに、戻る経路を 1 つ報告する。"""
    reports = []
    for start in sorted(nodes):
        route = _route_back(nodes, start)
        if route:
            reports.append(_report(REPORT_LINK, start, f"リンクをたどると自分に戻ります: {' → '.join(route)}"))
    return reports


def _route_back(nodes, start):
    came_from = {}
    queue = [start]
    while queue:
        uid = queue.pop(0)
        for parent_uid, _ in nodes[uid].links:
            if parent_uid == start:
                route = [uid]
                while route[-1] != start:
                    route.append(came_from[route[-1]])
                return [*reversed(route), start]
            if parent_uid in nodes and parent_uid not in came_from:
                came_from[parent_uid] = uid
                queue.append(parent_uid)
    return None


def proposal_needed(prov):
    """親を記述できない仕様のノード。親を持たない補完の記述と、導入の後に親を指定せずに改められた導入前の記述。承認か一次回答が記録されたものは除く。"""
    nodes = prov.nodes()
    answered = prov.answered_uids()
    found = []
    for uid in sorted(nodes):
        node = nodes[uid]
        if node.prefix != PREFIX_STATEMENT or node.state != STATE_VALID or node.links or uid in answered:
            continue
        if node.origin == SUPPLEMENT:
            found.append(node)
        elif (
            not node.origin
            and node.baseline
            and node.path
            and prov.config().get("baseline_commit")
            and prov.body_of(node) not in prov.baseline_bodies(node.path)
        ):
            found.append(node)
    return found


def unapproved_supplements(prov):
    nodes = prov.nodes()
    answered = prov.answered_uids()
    proposed = {node.uid for node in proposal_needed(prov)}
    return [
        nodes[uid]
        for uid in sorted(nodes)
        if nodes[uid].origin == SUPPLEMENT
        and nodes[uid].state == STATE_VALID
        and uid not in answered
        and uid not in proposed
    ]


def _unapproved_supplement_reports(prov, nodes):
    return [_report(REPORT_UNAPPROVED, node.uid, _snippet(prov.body_of(node))) for node in unapproved_supplements(prov)]


def _proposal_reports(prov, nodes):
    return [_report(REPORT_NEEDS_PROPOSAL, node.uid, _snippet(prov.body_of(node))) for node in proposal_needed(prov)]


def _pending_reports(prov, nodes):
    return [
        _report(
            REPORT_PENDING,
            uid,
            "、".join(f"{parent}（{role}）" for parent, role in nodes[uid].parents),
        )
        for uid in sorted(nodes)
        if prov.is_pending(nodes[uid])
    ]


def _unfounded_resave_reports(nodes, rows):
    last = {}
    last_approved = {}
    for row in rows:
        uid = row["uid"]
        for parent in row.get("parents") or []:
            last[(uid, parent["uid"])] = parent["fingerprint"]
        if row["op"] == "approve":
            last_approved[uid] = (row.get("after") or {}).get("parents_approved") or {}
    reports = []
    for uid in sorted(nodes):
        for parent_uid, stored in nodes[uid].links:
            if (uid, parent_uid) in last and last[(uid, parent_uid)] != stored:
                reports.append(
                    _report(REPORT_UNFOUNDED_RESAVE, uid, f"{parent_uid} へのリンクのフィンガープリントが、経緯のログに残る最後の値と違います")
                )
        approved = nodes[uid].parents_approved
        if approved != last_approved.get(uid, {}):
            reports.append(
                _report(REPORT_UNFOUNDED_RESAVE, uid, "parents_approved が、経緯のログに残る最後の approve の行の値と違います")
            )
    return reports


def _journal_reports(store):
    reports = []
    log_dir = Path(store) / journal.LOG_DIR
    for path in sorted(log_dir.glob("*.jsonl")) if log_dir.is_dir() else []:
        times = [row["ts"] for row in _rows_of(path)]
        if times != sorted(times):
            reports.append(_report(REPORT_JOURNAL_CHANGED, "", f"{path.name} の行の時刻が、行の順に並んでいません"))

    listed = _git(store, "ls-tree", "--name-only", "HEAD", f"{journal.LOG_DIR}/")
    for name in (listed or b"").decode("utf-8").split():
        file = Path(store) / name
        committed = _git(store, "show", f"HEAD:./{name}")
        if committed is None:
            continue
        if not file.is_file():
            reports.append(_report(REPORT_JOURNAL_CHANGED, "", f"{file.name} がコミット済みの内容から消えています"))
        elif not file.read_bytes().startswith(committed):
            reports.append(_report(REPORT_JOURNAL_CHANGED, "", f"{file.name} の、コミット済みの内容が書き換えられています"))
    return reports


def _aidlc_version_reports(prov):
    problem = version_problem(prov.repo)
    return [_report(REPORT_AIDLC_VERSION, "", problem)] if problem else []


def _rows_of(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _git(directory, *args):
    """git の出力。git のリポジトリでない・コミットが無い・失敗したときは None。"""
    try:
        result = subprocess.run(["git", "-C", str(directory), *args], capture_output=True)
    except OSError:
        return None
    return result.stdout if result.returncode == 0 else None
