import json

from ledger_flow.marks import one_line, run_check
from ledger_flow.vocab import STATUS_ACTIVE, STATUS_DISCARDED, STATUS_PROPOSED


def build_context(prov, *, doc=None):
    """AIエージェント向けに、有効仕様・参照禁止（失効/破棄）・未承認提案を分離したコンテキストを構築する。"""
    nodes = prov.nodes()
    result = run_check(prov)
    marks_by_uid = {m["uid"]: m for m in result.marks}

    active_items = []
    invalidated_items = []
    proposed_items = []
    discarded_items = []

    for uid in sorted(nodes):
        node = nodes[uid]
        if doc and node.path != doc:
            continue
        body = prov.body_of(node)
        base = {
            "id": node.id,
            "kind": node.kind,
            "origin": node.origin,
            "path": node.path,
            "parents": [link.id for link in node.parents],
            "text": body,
        }
        if node.status == STATUS_DISCARDED:
            discarded_items.append({**base, "replaced_by": node.replaced_by})
        elif uid in marks_by_uid:
            invalidated_items.append({**base, "reasons": marks_by_uid[uid]["reasons"]})
        elif node.status == STATUS_PROPOSED:
            proposed_items.append(base)
        elif node.status == STATUS_ACTIVE:
            active_items.append(base)

    return {
        "filter_doc": doc or None,
        "gate_blocked": bool(invalidated_items or proposed_items),
        "counts": {
            "active": len(active_items),
            "invalidated": len(invalidated_items),
            "proposed": len(proposed_items),
            "discarded": len(discarded_items),
        },
        "active": active_items,
        "invalidated": invalidated_items,
        "proposed": proposed_items,
        "discarded": discarded_items,
    }


def format_context_markdown(data):
    """AIのコンテキストウィンドウへそのまま渡せる構造化Markdownを返す。"""
    c = data["counts"]
    lines = [
        "# 仕様コンテキスト（ledger-flow）",
        "",
        f"- 有効（正の仕様）: {c['active']}件 / 失効（参照禁止）: {c['invalidated']}件 / 未承認提案: {c['proposed']}件 / 破棄済み: {c['discarded']}件",
        "",
    ]

    if data["invalidated"]:
        lines.append("## 参照禁止：失効済みノード（正の仕様として使用不可）")
        lines.append("")
        lines.append("以下のノードは上位前提が改定または破棄されたため失効しています。設計・実装の根拠にせず、`ledger ui` 等で再有効化・親付け替え・破棄を確定してください。")
        lines.append("")
        for item in data["invalidated"]:
            lines.append(f"- **{item['id']}** [{item['origin'] or '導入前'}]: {one_line(item['text'])}")
            for reason in item["reasons"]:
                lines.append(f"  - 原因: 親 `{reason['parent']}` の {reason['cause_label']}")
        lines.append("")

    if data["proposed"]:
        lines.append("## 未承認の提案（確定前）")
        lines.append("")
        for item in data["proposed"]:
            lines.append(f"- **{item['id']}** [{item['origin']}]: {one_line(item['text'])}")
        lines.append("")

    lines.append("## 有効な仕様・決定（正の仕様）")
    lines.append("")
    if not data["active"]:
        lines.append("（有効なノードはありません）")
    else:
        for item in data["active"]:
            parent_str = f" ← {', '.join(item['parents'])}" if item["parents"] else ""
            lines.append(f"- **{item['id']}** [{item['origin'] or '導入前'}]{parent_str}: {one_line(item['text'])}")
    lines.append("")

    if data["discarded"]:
        lines.append("## 参照禁止：破棄済みノード（過去の決定）")
        lines.append("")
        for item in data["discarded"]:
            repl = f" → 後継: `{item['replaced_by']}`" if item["replaced_by"] else ""
            lines.append(f"- ~~**{item['id']}**~~{repl}: {one_line(item['text'])}")
        lines.append("")

    return "\n".join(lines).rstrip()


def to_json(data):
    return json.dumps(data, ensure_ascii=False, indent=2)
