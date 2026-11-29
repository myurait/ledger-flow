from ledger_flow.errors import LedgerError
from ledger_flow.marks import run_check
from ledger_flow.statements import find_by_tag, split_statements
from ledger_flow.vocab import (
    APPROVAL,
    ORGANIZED,
    ROLE_TARGET,
    STATE_REPLACED,
    STATE_VALID,
    STATE_WITHDRAWN,
    SUPPLEMENT,
)


def resolve(
    prov,
    uid,
    *,
    keep=False,
    rewritten=False,
    by=None,
    ai_reason=None,
    replaced_by=None,
    withdraw=False,
    replace_parent=None,
):
    """印を解消する。条件に合わなければ、何も保存せずに LedgerError にする。結果を日本語の 1 行で返す。"""
    _check_options(keep, rewritten, by, ai_reason, replaced_by, withdraw, replace_parent)
    node = prov.node(uid)
    if node.state != STATE_VALID:
        raise LedgerError(f"{uid} は {node.state} のため解消できません")
    if replaced_by:
        return _replace(prov, node, replaced_by)
    if withdraw:
        prov.change_state(node, STATE_WITHDRAWN, "resolve")
        return f"取り下げにしました: {uid}"
    return _restamp(prov, node, by, ai_reason, rewritten, replace_parent)


def _check_options(keep, rewritten, by, ai_reason, replaced_by, withdraw, replace_parent):
    modes = [keep, rewritten, bool(replaced_by), withdraw]
    if sum(modes) != 1:
        raise LedgerError("解消の指定は --keep、--rewritten、--replaced-by、--withdraw のどれか 1 つにしてください")
    if keep and bool(by) == bool(ai_reason):
        raise LedgerError("--keep には、--by か --ai-reason のどちらか 1 つを付けてください")
    if rewritten and not ai_reason:
        raise LedgerError("--rewritten には --ai-reason が要ります")
    if by and not keep:
        raise LedgerError("--by は --keep と一緒に指定してください")
    if ai_reason and not (keep or rewritten):
        raise LedgerError("--ai-reason は --keep か --rewritten と一緒に指定してください")
    if replace_parent and not (keep or rewritten):
        raise LedgerError("--replace-parent は --keep か --rewritten と一緒に指定してください")


def _replace(prov, node, replaced_by):
    if replaced_by == node.uid:
        raise LedgerError("置き換え先に、解消するノード自身は指定できません")
    prov.node(replaced_by)
    prov.change_state(node, STATE_REPLACED, "resolve", replaced_by=replaced_by)
    return f"置き換え済みにしました: {node.uid}（置き換え先 {replaced_by}）"


def _restamp(prov, node, by, ai_reason, rewritten, replace_parent):
    parents = _parents_after(prov, node, replace_parent)
    if by:
        approval = _approval_for(prov, node, by)
        basis = by
    else:
        if node.origin not in (ORGANIZED, SUPPLEMENT):
            raise LedgerError(
                f"{node.uid} は {node.origin or '出所なし'} のため、AI の判定では解消できません"
                "（ユーザーの承認のノードを --keep --by で指定してください）"
            )
        marked = {mark["uid"] for mark in run_check(prov).marks}
        remaining = [uid for uid, _ in parents if uid in marked]
        if remaining:
            raise LedgerError(f"親に印が残っています: {'、'.join(remaining)}")
        if rewritten:
            _check_imported(prov, node)
        basis = ai_reason
        approval = None
    prov.resave_links(node, parents, "resolve", basis)
    if approval:
        prov.add_keeps(approval, node.uid)
    kind = "書き直し" if rewritten else "維持"
    return f"{kind}として解消しました: {node.uid}（根拠 {basis}）"


def _parents_after(prov, node, replace_parent):
    roles = node.roles
    parents = [(uid, roles.get(uid, "")) for uid, _ in node.links]
    if not replace_parent:
        return parents
    old, new = replace_parent
    if old not in dict(parents):
        raise LedgerError(f"{old} は {node.uid} の親ではありません")
    if new in dict(parents):
        raise LedgerError(f"{new} はすでに {node.uid} の親です")
    if new == node.uid:
        raise LedgerError("新しい親に、解消するノード自身は指定できません")
    prov.node(new)
    return [(new if uid == old else uid, role) for uid, role in parents]


def _approval_for(prov, node, by):
    approval = prov.node(by)
    if approval.origin != APPROVAL:
        raise LedgerError(f"{by} は承認のノードではありません")
    if approval.state != STATE_VALID:
        raise LedgerError(f"{by} は {approval.state} のため、根拠にできません")
    targets = {uid for uid, _ in approval.links if approval.roles.get(uid) == ROLE_TARGET}
    if node.uid not in targets:
        raise LedgerError(f"{by} は {node.uid} を対象に持っていません")
    return approval


def _check_imported(prov, node):
    text = prov.document_text(node.path) if node.path else None
    statement = find_by_tag(split_statements(text), node.tag) if text is not None and node.tag else None
    if statement is None:
        raise LedgerError(f"{node.uid} に対応する文書の記述が見つかりません")
    if statement.body != node.text:
        raise LedgerError(f"{node.uid} の取り込みが済んでいません（ledger import を実行してください）")
