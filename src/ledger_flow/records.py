from ledger_flow.config import find_document_entry, normalize_document_path, save_config
from ledger_flow.errors import LedgerError
from ledger_flow.vocab import (
    APPROVAL,
    ORGANIZED,
    PREFIX_DOCUMENT,
    PREFIX_QA,
    PREFIX_STATEMENT,
    PRIMARY,
    ROLE_PREMISE,
    ROLE_TARGET,
    STATE_VALID,
    STATES,
    SUPPLEMENT,
    UNIT_DOCUMENT,
    UNIT_STATEMENT,
)


def doc_add(prov, path, upstream=()):
    """対象の文書の一覧に文書を足し、文書のノードを作る。"""
    path = normalize_document_path(path, prov.repo)
    upstream = [normalize_document_path(item, prov.repo) for item in upstream]
    config = prov.config()
    if any(entry.get("path") == path for entry in config["documents"]):
        raise LedgerError(f"文書はすでに登録されています: {path}")
    if not (prov.repo / path).is_file():
        raise LedgerError(f"文書のファイルがありません: {prov.repo / path}")
    for item in upstream:
        find_document_entry(config, item)
    node = prov.create_node(
        PREFIX_DOCUMENT,
        text=path,
        origin="",
        unit=UNIT_DOCUMENT,
        parents=[],
        op="doc_add",
        path=path,
    )
    config["documents"].append({"path": path, "upstream": upstream})
    save_config(prov.store, config)
    return node.uid


def ask(prov, doc, text, premises=()):
    """質問・提案（補完のノード）を登録する。"""
    path = _registered_path(prov, doc)
    parents = _dedupe([(uid, ROLE_PREMISE) for uid in premises])
    node = prov.create_node(
        PREFIX_QA,
        text=text,
        origin=SUPPLEMENT,
        unit=UNIT_STATEMENT,
        parents=parents,
        op="ask",
        path=path,
    )
    return node.uid


def answer(prov, origin, text, to=(), premises=(), doc=None, verbatim_ref=""):
    """回答・承認のノードを保存する。既定 1 と既定 2 の前提は、ここで結ぶ。"""
    if origin not in (PRIMARY, APPROVAL):
        raise LedgerError(f"回答の出所は {PRIMARY} か {APPROVAL} にしてください: {origin}")
    if origin == APPROVAL and not to:
        raise LedgerError("承認には、対象（--to）が 1 つ以上要ります")
    parents = [(uid, ROLE_TARGET) for uid in to]
    parents += [(uid, ROLE_PREMISE) for uid in premises]
    path = ""
    if doc:
        path = _registered_path(prov, doc)
        entry = find_document_entry(prov.config(), path)
        parents += [(prov.document_node(up).uid, ROLE_PREMISE) for up in entry.get("upstream") or []]
        if not premises:
            parents += [(node.uid, ROLE_PREMISE) for node in _earlier_answers(prov, path)]
    node = prov.create_node(
        PREFIX_QA,
        text=text,
        origin=origin,
        unit=UNIT_STATEMENT,
        parents=_dedupe(parents),
        op="answer",
        path=path,
        verbatim_ref=verbatim_ref or "",
        ref=verbatim_ref or None,
    )
    return node.uid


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
        unit=UNIT_STATEMENT,
        parents=_dedupe([(uid, ROLE_PREMISE) for uid in parents]),
        op="register",
        path=path,
        tag_from_uid=True,
    )
    return node.uid


def set_node_state(prov, uid, state, basis=None):
    """ノードの state を変えて保存する内部の関数。コマンドは A4 の ledger resolve で作る。"""
    if state not in STATES:
        raise LedgerError(f"state は {'・'.join(STATES)} のどれかにしてください: {state}")
    prov.change_state(prov.node(uid), state, "resolve", basis=basis)


def _registered_path(prov, doc):
    path = normalize_document_path(doc, prov.repo)
    find_document_entry(prov.config(), path)
    return path


def _earlier_answers(prov, path):
    found = [
        node
        for node in prov.nodes().values()
        if node.prefix == PREFIX_QA
        and node.origin in (PRIMARY, APPROVAL)
        and node.state == STATE_VALID
        and node.path == path
    ]
    return sorted(found, key=lambda node: (node.recorded_at, node.uid))


def _dedupe(parents):
    seen = set()
    result = []
    for uid, role in parents:
        if str(uid) not in seen:
            seen.add(str(uid))
            result.append((str(uid), role))
    return result
