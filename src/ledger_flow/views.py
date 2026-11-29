import json
from collections import defaultdict

from ledger_flow import history, journal
from ledger_flow.marks import commit_phrase, index_recorded, one_line, reason_lines, recorded_entry, run_check
from ledger_flow.statements import split_statements
from ledger_flow.vocab import (
    APPROVAL,
    MARK_REVISED,
    PREFIX_STATEMENT,
    ROLE_TARGET,
    STATE_VALID,
    SUPPLEMENT,
    UNIT_DOCUMENT,
)

TREE_TEXT_LIMIT = 50


def to_json(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def _marks_by_uid(prov):
    return {mark["uid"]: mark for mark in run_check(prov).marks}


def _children_map(nodes):
    children = defaultdict(set)
    document_of = {node.text: node.uid for node in nodes.values() if node.unit == UNIT_DOCUMENT}
    for node in nodes.values():
        for parent_uid, _ in node.links:
            children[parent_uid].add(node.uid)
        if node.prefix == PREFIX_STATEMENT and node.path in document_of:
            children[document_of[node.path]].add(node.uid)
    return children


def _node_text(prov, node):
    return node.text if node.unit == UNIT_DOCUMENT else prov.body_of(node)


def _mark_summary(mark):
    clauses = []
    ancestors = []
    for reason in mark["reasons"]:
        if reason["kind"] == MARK_REVISED:
            clauses.append(f"{reason['role']}の{reason['parent']}が改定された")
        else:
            ancestors.append(reason["ancestor"])
    if ancestors:
        clauses.append(f"祖先の{'、'.join(ancestors)}の印が解消されていない")
    return "／".join(clauses)


def tree(prov, uid, up=False):
    """選んだノードから下（up なら上）のツリー。ファイルは保存しない。"""
    nodes = prov.nodes()
    prov.node(uid)
    marks = _marks_by_uid(prov)
    children = _children_map(nodes)

    def neighbours(current):
        if up:
            return sorted({parent for parent, _ in nodes[current].links if parent in nodes})
        return sorted(children.get(current, ()))

    def build(current, branch):
        node = nodes[current]
        entry = {
            "uid": current,
            "origin": node.origin,
            "unit": node.unit,
            "state": node.state,
            "text": _node_text(prov, node),
            "mark": marks.get(current),
            "repeated": current in branch,
            "children": [],
        }
        if not entry["repeated"]:
            entry["children"] = [build(child, branch | {current}) for child in neighbours(current)]
        return entry

    return {"direction": "up" if up else "down", "root": build(uid, frozenset())}


def _tree_line(entry):
    label = _origin_label_of(entry)
    if entry["state"] != STATE_VALID:
        label = f"{label}・{entry['state']}"
    text = " ".join(str(entry["text"]).split())
    if len(text) > TREE_TEXT_LIMIT:
        text = text[:TREE_TEXT_LIMIT] + "…"
    line = f"{entry['uid']} [{label}] {text}"
    if entry["mark"]:
        line += f"   ⚠ 覆される可能性あり: {_mark_summary(entry['mark'])}"
    if entry["repeated"]:
        line += "   （この枝で既出）"
    return line


def _origin_label_of(entry):
    if entry["unit"] == UNIT_DOCUMENT:
        return "文書"
    return entry["origin"] or "出所なし"


def format_tree(data):
    lines = [_tree_line(data["root"])]

    def walk(entry, indent):
        for index, child in enumerate(entry["children"]):
            last = index == len(entry["children"]) - 1
            lines.append(f"{indent}{'└─ ' if last else '├─ '}{_tree_line(child)}")
            walk(child, indent + ("   " if last else "│  "))

    walk(data["root"], "")
    return "\n".join(lines)


def show(prov, uid):
    """ノードの詳細。ファイルは保存しない。"""
    nodes = prov.nodes()
    node = prov.node(uid)
    marks = _marks_by_uid(prov)
    recorded = index_recorded(journal.read_all(prov.store))
    children = _children_map(nodes)

    parents = []
    for parent_uid, stored in node.links:
        entry = recorded_entry(recorded, uid, parent_uid, stored)
        item = {"uid": parent_uid, "role": node.roles.get(parent_uid, ""), "unit": "", "origin": ""}
        parent = nodes.get(parent_uid)
        if parent is not None:
            item["unit"], item["origin"] = parent.unit, parent.origin
        if parent is not None and parent.unit == UNIT_DOCUMENT:
            item["path"] = parent.text
            item["recorded_commit"] = entry.get("commit") if entry else None
        else:
            item["recorded_text"] = entry.get("text") if entry else None
            item["current_text"] = prov.body_of(parent) if parent is not None else None
        parents.append(item)

    data = {
        "uid": uid,
        "origin": node.origin,
        "unit": node.unit,
        "state": node.state,
        "location": {"path": node.path, "tag": node.tag},
        "verbatim_ref": node.verbatim_ref,
        "recorded_at": node.recorded_at,
        "text": _node_text(prov, node),
        "parents": parents,
        "mark": _mark_with_diffs(prov, node, marks.get(uid), recorded),
        "children": sorted(children.get(uid, ())),
        "journal": [{"ts": row["ts"], "op": row["op"]} for row in journal.read_all(prov.store) if row["uid"] == uid],
    }
    if node.said_at:
        data["said_at"] = node.said_at
    return data


def _mark_with_diffs(prov, node, mark, recorded):
    """親が文書のノードの理由に、記録した時点のコミットの文書と、現在の文書の差分を足す。"""
    if not mark:
        return mark
    stored = dict(node.links)
    reasons = []
    for reason in mark["reasons"]:
        if "path" in reason:
            entry = recorded_entry(recorded, node.uid, reason["parent"], stored.get(reason["parent"], ""))
            diff, note = _document_diff(prov, reason["path"], reason["recorded_commit"], bool(entry and entry.get("fallback")))
            reason = {**reason, "diff": diff, "diff_note": note}
        reasons.append(reason)
    return {**mark, "reasons": reasons}


def _document_diff(prov, path, commit, fallback):
    if fallback:
        return None, "発言の時点の文書を取得できなかったため、差分は出せません（現在の内容から計算した値を保存しています）"
    if not commit:
        return None, "記録した時点のコミットがないため、差分は出せません"
    out = history.diff_since(prov.repo, commit, path) if prov.inside_repo(path) else None
    if out is None:
        return None, "差分を取得できませんでした"
    if not out.strip():
        return None, "コミットと作業ツリーに差分がありません（記録した時点の文書に、コミットされていない内容が含まれていた可能性があります）"
    return out, None


def format_show(data):
    origin = data["origin"] or ("文書" if data["unit"] == UNIT_DOCUMENT else "出所なし")
    location = data["location"]["path"] or "なし"
    if data["location"]["tag"]:
        location += f" {data['location']['tag']}"
    lines = [
        data["uid"],
        f"  出所: {origin}",
        f"  単位: {data['unit']}",
        f"  状態: {data['state']}",
        f"  場所: {location}",
        f"  原文の出どころ: {data['verbatim_ref'] or 'なし'}",
        f"  記録の時刻: {data['recorded_at']}",
    ]
    if data.get("said_at"):
        lines.append(f"  発言の時点: {data['said_at']}")
    lines.append(f"  本文: {data['text']}")
    if data["parents"]:
        lines.append("  親:")
        for parent in data["parents"]:
            head = f"    {parent['uid']}（{parent['role']}）"
            if "path" in parent:
                lines.append(f"{head} 文書 {parent['path']}（{commit_phrase(parent['recorded_commit'])}）")
            else:
                lines.append(head)
                lines.append(f"      記録した時点: {one_line(parent['recorded_text'])}")
                lines.append(f"      現在: {one_line(parent['current_text'])}")
    else:
        lines.append("  親: なし")
    mark = data["mark"]
    if mark:
        lines.append(f"  印: 覆される可能性あり（{mark['kind']}）")
        for reason in mark["reasons"]:
            lines.extend(f"    {line}" for line in reason_lines(reason))
            lines.extend(f"    {line}" for line in _diff_lines(reason))
    else:
        lines.append("  印: なし")
    lines.append(f"  子: {', '.join(data['children']) if data['children'] else 'なし'}")
    lines.append("  経緯:")
    lines.extend(f"    {row['ts']} {row['op']}" for row in data["journal"])
    return "\n".join(lines)


def _diff_lines(reason):
    if "path" not in reason:
        return []
    if reason.get("diff"):
        head = f"  差分（{commit_phrase(reason['recorded_commit'])} と現在の作業ツリー）:"
        return [head, *(f"    {line}" for line in reason["diff"].rstrip("\n").split("\n"))]
    return [f"  差分: {reason['diff_note']}"] if reason.get("diff_note") else []


def documents(prov):
    """文書ごとの、印の立ったノードと、承認されていない補完。ファイルは保存しない。"""
    nodes = prov.nodes()
    marked = set(_marks_by_uid(prov))
    approved = set()
    for node in nodes.values():
        if node.origin == APPROVAL and node.state == STATE_VALID:
            approved.update(uid for uid, _ in node.links if node.roles.get(uid) == ROLE_TARGET)

    result = []
    for entry in prov.config()["documents"]:
        path = entry["path"]
        belonging = [node for node in nodes.values() if node.path == path and node.unit != UNIT_DOCUMENT]
        text = prov.document_text(path)
        before_introduction = prov.baseline_untagged(path, split_statements(text)) if text is not None else []
        result.append(
            {
                "path": path,
                "document": prov.document_node(path).uid,
                "upstream": list(entry.get("upstream") or []),
                "baseline_statements": len(before_introduction),
                "marked": sorted(node.uid for node in belonging if node.uid in marked),
                "unapproved_supplements": [
                    {"uid": node.uid, "text": _node_text(prov, node)}
                    for node in sorted(belonging, key=lambda item: item.uid)
                    if node.origin == SUPPLEMENT and node.state == STATE_VALID and node.uid not in approved
                ],
            }
        )
    return {"documents": result}


def format_documents(data):
    lines = []
    for entry in data["documents"]:
        lines.append(f"文書 {entry['path']}（{entry['document']}）")
        lines.append(f"  出所の記録なし（導入前）の記述: {entry['baseline_statements']}")
        if entry["marked"]:
            lines.append(f"  覆される可能性のあるノード: あり（{', '.join(entry['marked'])}）")
        else:
            lines.append("  覆される可能性のあるノード: なし")
        if entry["unapproved_supplements"]:
            lines.append("  承認されていない補完:")
            lines.extend(f"    {item['uid']} {one_line(item['text'])}" for item in entry["unapproved_supplements"])
        else:
            lines.append("  承認されていない補完: なし")
    return "\n".join(lines) if lines else "対象の文書がありません。"
