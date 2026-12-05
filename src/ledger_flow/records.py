from datetime import datetime, timezone

from ledger_flow import history, journal
from ledger_flow.config import find_document_entry, normalize_document_path, save_config
from ledger_flow.errors import LedgerError
from ledger_flow.resolver import descendants
from ledger_flow.statements import document_body
from ledger_flow.vocab import (
    APPROVAL,
    ORGANIZED,
    PREFIX_DOCUMENT,
    PREFIX_QA,
    PREFIX_STATEMENT,
    PRIMARY,
    ROLE_PREMISE,
    ROLE_TARGET,
    STATE_REPLACED,
    STATE_VALID,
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
    if not prov.inside_repo(path):
        raise LedgerError(f"文書がリポジトリの外を指しています: {path}")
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


def ask(prov, text, premises=(), doc=None):
    """質問・提案（補完のノード）を登録する。doc は、質問が属する対象の文書（無くてよい）。"""
    path = _registered_path(prov, doc) if doc else ""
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
    answered_at=None,
    op="answer",
    ref=None,
    thread=None,
    consumed=(),
):
    """回答・承認のノードを保存する。既定 1 と既定 2 の前提は、ここで結ぶ。said_at があれば導入前の回答・承認にする。replaces があれば、旧い回答を置き換え済みにする。answered_at は、導入前の扱いにせず、上位の文書のフィンガープリントだけを回答の時点から計算する。thread は、doc の代わりに既定 2 の範囲にする質問ファイルのパス（対象の文書の一覧に無くてよい）。consumed は、既定 1 で前提に結ぶ対象の文書のパス。"""
    if origin not in (PRIMARY, APPROVAL):
        raise LedgerError(f"回答の出所は {PRIMARY} か {APPROVAL} にしてください: {origin}")
    if origin == APPROVAL and not to and not said_at:
        raise LedgerError("承認には、対象（--to）が 1 つ以上要ります")
    old = _replaced_answer(prov, replaces, to, premises) if replaces else None
    stamp = history.parse_said_at(said_at) if said_at else None
    if source:
        verbatim_ref = _verbatim_source(prov, source, text)
    parents = [(uid, ROLE_TARGET) for uid in to]
    parents += [(uid, ROLE_PREMISE) for uid in premises]
    path = ""
    upstream = [_registered_path(prov, item) for item in consumed]
    if doc:
        path = _registered_path(prov, doc)
        upstream += find_document_entry(prov.config(), path).get("upstream") or []
    elif thread:
        path = normalize_document_path(thread, prov.repo)
    parents += [(prov.document_node(up).uid, ROLE_PREMISE) for up in upstream]
    if path:
        if not premises:
            earlier = _earlier_answers(prov, path, stamp)
            if old:
                # 旧い回答の子孫を前提にすると、置き換え先が置き換えるノードの子孫になる。
                below = descendants(prov, old.uid)
                earlier = [node for node in earlier if node is not old and node.uid not in below]
            parents += [(node.uid, ROLE_PREMISE) for node in earlier]
    parents = _dedupe(parents)
    if old:
        _check_not_below(prov, old, parents)
    node = prov.create_node(
        PREFIX_QA,
        text=text,
        origin=origin,
        unit=UNIT_STATEMENT,
        parents=parents,
        op=op,
        path=path,
        verbatim_ref=verbatim_ref or "",
        baseline=bool(stamp),
        said_at=stamp,
        parent_overrides=_fingerprints_at(prov, parents, stamp or answered_at, live=not stamp) if stamp or answered_at else None,
        ref=ref or verbatim_ref or None,
    )
    if old:
        prov.change_state(old, STATE_REPLACED, "resolve", basis=node.uid, replaced_by=node.uid)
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
    below = descendants(prov, old.uid)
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


def _fingerprints_at(prov, parents, said_at, live=False):
    """文書のノードの親ごとに、発言の時点の文書から計算したフィンガープリントを作る。取得できなければ現在の値にして fallback を立てる。live が真なら、発言の時刻より後に変更されていないファイルは、現在の内容を発言の時点の内容として使う（コミットしていない作業中の文書に答えた回答のため）。"""
    overrides = {}
    for uid, _ in parents:
        node = prov.node(uid)
        if node.unit != UNIT_DOCUMENT:
            continue
        if live and _unchanged_since(prov, node.text, said_at):
            continue
        commit = history.commit_before(prov.repo, node.text, said_at) if prov.inside_repo(node.text) else None
        old = history.file_at(prov.repo, commit, node.text) if commit else None
        if old is None:
            overrides[uid] = {"fingerprint": prov.fingerprint(node), "commit": None, "fallback": True}
        else:
            overrides[uid] = {
                "fingerprint": prov.fingerprint_with_body(node, document_body(old)),
                "commit": commit,
                "fallback": False,
            }
    return overrides


def _unchanged_since(prov, path, said_at):
    if not prov.inside_repo(path):
        return False
    try:
        changed = datetime.fromtimestamp((prov.repo / path).stat().st_mtime, timezone.utc)
    except OSError:
        return False
    return changed <= datetime.fromisoformat(said_at.replace("Z", "+00:00"))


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


def _registered_path(prov, doc):
    path = normalize_document_path(doc, prov.repo)
    find_document_entry(prov.config(), path)
    return path


def _earlier_answers(prov, path, said_at=None):
    found = [
        node
        for node in prov.nodes().values()
        if node.prefix == PREFIX_QA
        and node.origin in (PRIMARY, APPROVAL)
        and node.state == STATE_VALID
        and node.path == path
    ]
    if said_at:
        found = [node for node in found if node.baseline and node.said_at and node.said_at < said_at]
    return sorted(found, key=lambda node: (node.said_at or node.recorded_at, node.uid))


def _dedupe(parents):
    seen = set()
    result = []
    for uid, role in parents:
        if str(uid) not in seen:
            seen.add(str(uid))
            result.append((str(uid), role))
    return result
