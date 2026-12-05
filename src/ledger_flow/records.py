from ledger_flow import history, journal
from ledger_flow.config import normalize_document_path, save_config, find_document_entry
from ledger_flow.errors import LedgerError
from ledger_flow.marks import run_check
from ledger_flow.statements import split_statements, tag_statement
from ledger_flow.vocab import (
    APPROVAL,
    ORGANIZED,
    PREFIX_QA,
    PREFIX_STATEMENT,
    PRIMARY,
    ROLE_PREMISE,
    ROLE_TARGET,
    STATE_DISCARDED,
    STATE_VALID,
    SUPPLEMENT,
)


def doc_add(prov, path):
    """対象の文書の一覧に文書を足す。"""
    path = normalize_document_path(path, prov.repo)
    config = prov.config()
    if any(entry.get("path") == path for entry in config["documents"]):
        raise LedgerError(f"文書はすでに登録されています: {path}")
    if not prov.inside_repo(path):
        raise LedgerError(f"文書がリポジトリの外を指しています: {path}")
    if not (prov.repo / path).is_file():
        raise LedgerError(f"文書のファイルがありません: {prov.repo / path}")
    config["documents"].append({"path": path})
    save_config(prov.store, config)
    return path


def ask(prov, text, premises=(), doc=None):
    """質問・提案（補完のノード）を登録する。doc は、質問が属する対象の文書（無くてよい）。"""
    path = _registered_path(prov, doc) if doc else ""
    parents = _dedupe([(uid, ROLE_PREMISE) for uid in premises])
    node = prov.create_node(PREFIX_QA, text=text, origin=SUPPLEMENT, parents=parents, op="ask", path=path)
    return node.uid


def baseline_set(prov, commit=None):
    """導入の時点のコミットを設定ファイルに保存し、解決したコミットを返す。"""
    resolved = history.resolve_commit(prov.repo, commit or "HEAD")
    if resolved is None:
        raise LedgerError(f"コミットを取得できません: {commit or 'HEAD'}")
    config = prov.config()
    config["baseline_commit"] = resolved
    save_config(prov.store, config)
    journal.append(prov.store, "baseline", "", None, {"baseline_commit": resolved})
    return resolved


def answer(
    prov,
    origin,
    text,
    to=(),
    premises=(),
    doc=None,
    verbatim_ref="",
    said_at=None,
    source=None,
    replaces=None,
    op="answer",
    ref=None,
    thread=None,
):
    """回答・承認のノードを保存する。said_at があれば導入前の回答・承認にする。replaces があれば、旧い回答を破棄にする。thread は、doc の代わりに場所にする質問ファイルのパス（対象の文書の一覧に無くてよい）。"""
    if origin not in (PRIMARY, APPROVAL):
        raise LedgerError(f"回答の出所は {PRIMARY} か {APPROVAL} にしてください: {origin}")
    if origin == APPROVAL and not to and not said_at:
        raise LedgerError("承認には、対象（--to）が 1 つ以上要ります")
    old = _replaced_answer(prov, replaces, to, premises) if replaces else None
    stamp = history.parse_said_at(said_at) if said_at else None
    if source:
        verbatim_ref = _verbatim_source(prov, source, text)
    parents = _dedupe([(uid, ROLE_TARGET) for uid in to] + [(uid, ROLE_PREMISE) for uid in premises])
    path = ""
    if doc:
        path = _registered_path(prov, doc)
    elif thread:
        path = normalize_document_path(thread, prov.repo)
    if old:
        _check_not_below(prov, old, parents)
    node = prov.create_node(
        PREFIX_QA,
        text=text,
        origin=origin,
        parents=parents,
        op=op,
        path=path,
        verbatim_ref=verbatim_ref or "",
        baseline=bool(stamp),
        said_at=stamp,
        ref=ref or verbatim_ref or None,
    )
    if old:
        prov.discard(old, said=text, ref=verbatim_ref or None, replaced_by=node.uid)
    return node.uid


def _replaced_answer(prov, uid, to, premises):
    old = prov.node(uid)
    if old.origin not in (PRIMARY, APPROVAL) or old.prefix != PREFIX_QA:
        raise LedgerError(f"--replaces には、一次回答か承認のノードを指定してください: {uid}")
    if old.state != STATE_VALID:
        raise LedgerError(f"{uid} は {old.state} のため、--replaces に指定できません")
    if uid in {str(item) for item in (*to, *premises)}:
        raise LedgerError(f"--to と --premise には、置き換える {uid} を指定できません")
    return old


def _check_not_below(prov, old, parents):
    below = prov.descendants(old.uid)
    bad = [uid for uid, _ in parents if uid in below]
    if bad:
        raise LedgerError(f"{old.uid} の子孫 {'、'.join(bad)} は、新しい回答の親にできません")


def _verbatim_source(prov, source, text):
    path = normalize_document_path(source, prov.repo)
    content = prov.document_text(path)
    if content is None:
        raise LedgerError(f"発言の原文が残っている文書を取得できません: {source}")
    if text not in content:
        raise LedgerError(f"--text の文が、{path} の中にそのまま現れません")
    return path


def register(prov, doc, origin, text, parents=()):
    """記述のノードを登録して UID を返す。タグは、返した UID を文書の記述に付ける。"""
    if origin not in (ORGANIZED, SUPPLEMENT):
        raise LedgerError(f"記述の出所は {ORGANIZED} か {SUPPLEMENT} にしてください: {origin}")
    if origin == ORGANIZED and not parents:
        raise LedgerError("整理には、親（--parent）が 1 つ以上要ります")
    path = _registered_path(prov, doc)
    node = prov.create_node(
        PREFIX_STATEMENT,
        text=text,
        origin=origin,
        parents=_dedupe([(uid, ROLE_PREMISE) for uid in parents]),
        op="register",
        path=path,
        tag_from_uid=True,
    )
    return node.uid


def adopt(prov, doc, text=None):
    """導入前の記述をノードにして、文書の記述にタグを付ける。作ったノードの UID を返す。"""
    if not prov.config().get("baseline_commit"):
        raise LedgerError("導入の時点のコミットがありません（ledger baseline set で設定してください）")
    path = _registered_path(prov, doc)
    content = prov.document_text(path)
    if content is None:
        raise LedgerError(f"文書を取得できません: {path}")
    candidates = prov.baseline_untagged(path, split_statements(content))
    if text is not None:
        wanted = text.strip()
        candidates = [statement for statement in candidates if statement.body == wanted][:1]
        if not candidates:
            raise LedgerError(f"--text の記述は、{path} の導入前の記述ではありません")
    uids = []
    for statement in candidates:
        node = prov.create_node(
            PREFIX_STATEMENT,
            text=statement.body,
            origin="",
            parents=[],
            op="adopt",
            path=path,
            tag_from_uid=True,
            baseline=True,
        )
        uids.append(node.uid)
    if uids:
        prov.write_document(path, tag_statement(content, candidates, uids))
    return uids


def approve(prov, uids, said, ref):
    """ノードの親の指定を承認する。上位のノードから順に処理し、処理した UID の並びを返す。"""
    uids = _unique(uids)
    if not uids:
        raise LedgerError("ノードの UID を指定してください")
    nodes = [prov.node(uid) for uid in uids]
    chosen = set(uids)
    marked = {mark["uid"] for mark in run_check(prov).marks}
    for node in nodes:
        if node.state == STATE_DISCARDED:
            raise LedgerError(f"{node.uid} は {node.state} のため、承認できません")
        if not node.links:
            raise LedgerError(f"{node.uid} は親を持たないため、承認できません")
        for parent_uid, _ in node.links:
            parent = prov.nodes().get(parent_uid)
            if parent is None:
                raise LedgerError(f"{node.uid} の親 {parent_uid} が見つかりません")
            if parent.state == STATE_DISCARDED:
                raise LedgerError(f"{node.uid} の親 {parent_uid} は {parent.state} のため、承認できません")
            if parent_uid in marked and parent_uid not in chosen:
                raise LedgerError(f"{node.uid} の親 {parent_uid} は失効しています（先に親を承認するか破棄してください）")
    ordered = _parents_first(nodes)
    for node in ordered:
        prov.approve(node, said, ref)
    return [node.uid for node in ordered]


def discard(prov, uids, said, ref, replaced_by=None):
    """ノードを破棄する。ノードのファイルと経緯のログは残す。破棄した UID の並びを返す。"""
    uids = _unique(uids)
    if not uids:
        raise LedgerError("ノードの UID を指定してください")
    nodes = [prov.node(uid) for uid in uids]
    for node in nodes:
        if node.state == STATE_DISCARDED:
            raise LedgerError(f"{node.uid} はすでに {node.state} です")
    if replaced_by:
        if len(nodes) != 1:
            raise LedgerError("--replaced-by は、破棄するノードが 1 つのときだけ指定できます")
        target = prov.node(replaced_by)
        if target.uid == nodes[0].uid:
            raise LedgerError("置き換え先に、破棄するノード自身は指定できません")
        if target.state != STATE_VALID:
            raise LedgerError(f"置き換え先の {replaced_by} は {target.state} のため、指定できません")
        if target.uid in prov.descendants(nodes[0].uid):
            raise LedgerError(f"置き換え先の {replaced_by} は {nodes[0].uid} の子孫のため、指定できません")
    for node in nodes:
        prov.discard(node, said, ref, replaced_by)
    return [node.uid for node in nodes]


def _unique(uids):
    return list(dict.fromkeys(str(uid) for uid in uids))


def _parents_first(nodes):
    remaining = list(nodes)
    ordered = []
    while remaining:
        waiting = {node.uid for node in remaining}
        ready = [node for node in remaining if not ({parent for parent, _ in node.links} & (waiting - {node.uid}))]
        step = ready[:1] or remaining[:1]
        ordered += step
        remaining = [node for node in remaining if node not in step]
    return ordered


def _registered_path(prov, doc):
    path = normalize_document_path(doc, prov.repo)
    find_document_entry(prov.config(), path)
    return path


def _dedupe(parents):
    seen = set()
    result = []
    for uid, role in parents:
        if str(uid) not in seen:
            seen.add(str(uid))
            result.append((str(uid), role))
    return result
