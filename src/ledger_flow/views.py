import json
from collections import defaultdict

from ledger_flow import journal, reports
from ledger_flow.marks import index_recorded, one_line, reason_lines, recorded_entry, run_check
from ledger_flow.statements import split_statements
from ledger_flow.vocab import STATE_VALID

TREE_TEXT_LIMIT = 50


def to_json(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def _marks_by_uid(prov):
    return {mark["uid"]: mark for mark in run_check(prov).marks}


def _children_map(nodes):
    children = defaultdict(set)
    for node in nodes.values():
        for parent_uid, _ in node.links:
            children[parent_uid].add(node.uid)
    return children


def tree(prov, uid, up=False):
    """選んだノードから下（up なら上）のツリー。ファイルは保存しない。"""
    nodes = prov.nodes()
    prov.node(uid)
    marks = _marks_by_uid(prov)
    pending = prov.pending_uids()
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
            "state": node.state,
            "text": prov.body_of(node),
            "mark": marks.get(current),
            "pending": current in pending,
            "repeated": current in branch,
            "children": [],
        }
        if not entry["repeated"]:
            entry["children"] = [build(child, branch | {current}) for child in neighbours(current)]
        return entry

    return {"direction": "up" if up else "down", "root": build(uid, frozenset())}


def _tree_line(entry):
    label = entry["origin"] or "出所なし"
    if entry["state"] != STATE_VALID:
        label = f"{label}・{entry['state']}"
    text = " ".join(str(entry["text"]).split())
    if len(text) > TREE_TEXT_LIMIT:
        text = text[:TREE_TEXT_LIMIT] + "…"
    line = f"{entry['uid']} [{label}] {text}"
    if entry["mark"]:
        line += "   ⚠ 失効"
    if entry["pending"]:
        line += "   承認待ち"
    if entry["repeated"]:
        line += "   （この枝で既出）"
    return line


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
        parent = nodes.get(parent_uid)
        parents.append(
            {
                "uid": parent_uid,
                "role": node.roles.get(parent_uid, ""),
                "origin": parent.origin if parent is not None else "",
                "recorded_text": entry.get("text") if entry else None,
                "current_text": prov.body_of(parent) if parent is not None else None,
            }
        )

    approved = node.parents_approved
    data = {
        "uid": uid,
        "origin": node.origin,
        "state": node.state,
        "location": {"path": node.path, "tag": node.tag},
        "verbatim_ref": node.verbatim_ref,
        "recorded_at": node.recorded_at,
        "text": prov.body_of(node),
        "parents": parents,
        "parents_approved": {"ref": approved.get("ref", ""), "at": approved.get("at", "")} if approved else None,
        "pending": prov.is_pending(node),
        "mark": marks.get(uid),
        "children": sorted(children.get(uid, ())),
        "journal": [{"ts": row["ts"], "op": row["op"]} for row in journal.read_all(prov.store) if row["uid"] == uid],
    }
    if node.said_at:
        data["said_at"] = node.said_at
    if node.replaced_by:
        data["replaced_by"] = node.replaced_by
    return data


def format_show(data):
    origin = data["origin"] or "出所なし"
    location = data["location"]["path"] or "なし"
    if data["location"]["tag"]:
        location += f" {data['location']['tag']}"
    lines = [
        data["uid"],
        f"  出所: {origin}",
        f"  状態: {data['state']}",
        f"  場所: {location}",
        f"  原文の出どころ: {data['verbatim_ref'] or 'なし'}",
        f"  記録の時刻: {data['recorded_at']}",
    ]
    if data.get("said_at"):
        lines.append(f"  発言の時点: {data['said_at']}")
    if data.get("replaced_by"):
        lines.append(f"  置き換え先: {data['replaced_by']}")
    lines.append(f"  本文: {data['text']}")
    if data["parents"]:
        lines.append("  親:")
        for parent in data["parents"]:
            lines.append(f"    {parent['uid']}（{parent['role']}）")
            lines.append(f"      記録した時点: {one_line(parent['recorded_text'])}")
            lines.append(f"      現在: {one_line(parent['current_text'])}")
        approved = data["parents_approved"]
        if approved:
            lines.append(f"  親の指定の承認: {approved['at']}（{approved['ref']}）")
        else:
            lines.append("  親の指定の承認: なし")
        if data["pending"]:
            lines.append("  承認待ち")
    else:
        lines.append("  親: なし")
    mark = data["mark"]
    if mark:
        lines.append("  印: 失効")
        for reason in mark["reasons"]:
            lines.extend(f"    {line}" for line in reason_lines(reason))
    else:
        lines.append("  印: なし")
    lines.append(f"  子: {', '.join(data['children']) if data['children'] else 'なし'}")
    lines.append("  経緯:")
    lines.extend(f"    {row['ts']} {row['op']}" for row in data["journal"])
    return "\n".join(lines)


def documents(prov):
    """文書ごとの、場所がその文書にあるノードの印・承認待ち・提案が要る仕様・承認されていない補完の数と、導入前の記述の数。ファイルは保存しない。"""
    marked = set(_marks_by_uid(prov))
    pending = prov.pending_uids()
    proposals = {node.uid for node in reports.proposal_needed(prov)}
    unapproved = {node.uid for node in reports.unapproved_supplements(prov)}
    nodes = prov.nodes()

    result = []
    for entry in prov.config()["documents"]:
        path = entry["path"]
        own = {uid for uid, node in nodes.items() if node.path == path}
        text = prov.document_text(path)
        before_introduction = prov.baseline_untagged(path, split_statements(text)) if text is not None else []
        result.append(
            {
                "path": path,
                "marked": len(own & marked),
                "pending_approval": len(own & pending),
                "needs_proposal": len(own & proposals),
                "unapproved_supplements": len(own & unapproved),
                "baseline_statements": len(before_introduction),
            }
        )
    return {"documents": result}


def format_documents(data):
    lines = []
    for entry in data["documents"]:
        lines.append(f"文書 {entry['path']}")
        lines.append(f"  失効したノード: {entry['marked']}")
        lines.append(f"  親の指定の承認待ちのノード: {entry['pending_approval']}")
        lines.append(f"  ユーザーへの提案が要る仕様: {entry['needs_proposal']}")
        lines.append(f"  承認されていない補完: {entry['unapproved_supplements']}")
        lines.append(f"  出所の記録なし（導入前）の記述: {entry['baseline_statements']}")
    return "\n".join(lines) if lines else "対象の文書がありません。"
