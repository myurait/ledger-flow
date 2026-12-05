import hashlib
import json
import secrets
import string
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

from doorstop.core.types import Stamp

from ledger_flow import history, journal
from ledger_flow.config import check_schema, load_config
from ledger_flow.doorstop_env import doorstop_tree
from ledger_flow.errors import LedgerError
from ledger_flow.statements import find_by_tag, split_statements
from ledger_flow.vocab import APPROVAL, PRIMARY, ROLE_TARGET, STATE_DISCARDED, STATE_VALID

_ALPHABET = string.ascii_lowercase + string.digits


def new_name():
    """英小文字で始まる、英小文字と数字の 8 文字。時刻と乱数から作る。"""
    seed = hashlib.sha256(f"{time.time_ns()}:{secrets.token_hex(16)}".encode()).digest()
    number = int.from_bytes(seed, "big")
    chars = []
    for _ in range(8):
        number, index = divmod(number, len(_ALPHABET))
        chars.append(_ALPHABET[index])
    chars[0] = string.ascii_lowercase[_ALPHABET.index(chars[0]) % 26]
    return "".join(chars)


def _text(value):
    # Doorstop は長い文字列を末尾に改行を足した形で保存するので、取得のたびに空白を落とす。
    return str(value or "").strip()


class Node:
    """Doorstop の項目を、ledger-flow の欄の名前で取得する。"""

    def __init__(self, item):
        self.item = item

    @property
    def uid(self):
        return str(self.item.uid)

    @property
    def prefix(self):
        return str(self.item.document.prefix)

    @property
    def text(self):
        return str(self.item.text)

    @property
    def links(self):
        return sorted((str(uid), str(uid.stamp)) for uid in self.item.links)

    @property
    def roles(self):
        return {str(uid): _text(role) for uid, role in (self.item.get("roles") or {}).items()}

    @property
    def origin(self):
        return _text(self.item.get("origin"))

    @property
    def state(self):
        return _text(self.item.get("state"))

    @property
    def path(self):
        return _text((self.item.get("location") or {}).get("path"))

    @property
    def tag(self):
        return _text((self.item.get("location") or {}).get("tag"))

    @property
    def verbatim_ref(self):
        return _text(self.item.get("verbatim_ref"))

    @property
    def recorded_at(self):
        return _text(self.item.get("recorded_at"))

    @property
    def said_at(self):
        return _text(self.item.get("said_at"))

    @property
    def replaced_by(self):
        return _text(self.item.get("replaced_by"))

    @property
    def parents_approved(self):
        value = self.item.get("parents_approved") or {}
        return {str(key): _text(item) for key, item in value.items()} if isinstance(value, dict) else {}

    @property
    def baseline(self):
        return bool(self.item.get("baseline"))

    @property
    def derived(self):
        return bool(self.item.derived)

    @property
    def parents(self):
        roles = self.roles
        return [(uid, roles.get(uid, "")) for uid, _ in self.links]


def fingerprint_of(uid, body, state, links):
    """UID・本文・state と、親の UID とリンクのフィンガープリントの組（UID の順）から計算する。"""
    payload = json.dumps([uid, body, state, sorted([parent, stored] for parent, stored in links)], ensure_ascii=False)
    return Stamp.digest(payload)


class Provenance:
    def __init__(self, store, repo, tree):
        self.store = store
        self.repo = repo
        self.tree = tree
        self._nodes = None
        self._documents = {}
        self._baseline = {}

    def config(self):
        return load_config(self.store)

    def nodes(self):
        if self._nodes is None:
            self._nodes = {}
            for document in self.tree.documents:
                for item in document:
                    node = Node(item)
                    self._nodes[node.uid] = node
        return self._nodes

    def node(self, uid):
        try:
            return self.nodes()[str(uid)]
        except KeyError:
            raise LedgerError(f"ノードが見つかりません: {uid}") from None

    def inside_repo(self, path):
        """文書のパスが、リポジトリの根の配下を指すか。絶対パスと、根の外に出るパスは指さない。"""
        try:
            return (self.repo / path).resolve().is_relative_to(self.repo.resolve())
        except (OSError, ValueError):
            return False

    def document_text(self, path):
        """文書の本文。リポジトリの外を指すパスと、ファイルが無いパスでは None。"""
        if path not in self._documents:
            file = self.repo / path
            readable = bool(path) and self.inside_repo(path) and file.is_file()
            self._documents[path] = file.read_text(encoding="utf-8") if readable else None
        return self._documents[path]

    def write_document(self, path, text):
        (self.repo / path).write_text(text, encoding="utf-8")
        self._documents[path] = text

    def body_of(self, node):
        """フィンガープリントの計算に使う本文。"""
        if node.tag and node.path:
            text = self.document_text(node.path)
            if text is not None:
                statement = find_by_tag(split_statements(text), node.tag)
                if statement:
                    return statement.body
        return node.text

    def fingerprint(self, node):
        return fingerprint_of(node.uid, self.body_of(node), node.state, node.links)

    def baseline_bodies(self, path):
        """導入の時点のコミットの文書の、記述の本文の集合。導入の時点が無い・その時点に文書が無ければ空。"""
        commit = self.config().get("baseline_commit")
        if not commit:
            return set()
        if path not in self._baseline:
            bodies = history.statement_bodies(self.repo, commit, path) if self.inside_repo(path) else None
            self._baseline[path] = bodies or set()
        return self._baseline[path]

    def baseline_untagged(self, path, statements):
        """タグの無い記述のうち、導入の時点の同じ文書に同じ本文の記述があるもの（出所の記録なし（導入前））。"""
        bodies = self.baseline_bodies(path)
        return [statement for statement in statements if statement.tag is None and statement.body in bodies]

    def is_pending(self, node):
        """親の指定の承認待ちか。親を持つ有効なノードで、承認が無いか、承認の後に本文が改められている。"""
        if node.state != STATE_VALID or not node.links:
            return False
        approved = node.parents_approved
        return not approved or approved.get("fingerprint") != self.fingerprint(node)

    def pending_uids(self):
        return {uid for uid, node in self.nodes().items() if self.is_pending(node)}

    def answered_uids(self):
        """承認待ちでない、有効な一次回答・承認のノードが、対象にしているノードの UID。"""
        answered = set()
        for node in self.nodes().values():
            if node.origin in (APPROVAL, PRIMARY) and node.state == STATE_VALID and not self.is_pending(node):
                answered.update(uid for uid, role in node.parents if role == ROLE_TARGET)
        return answered

    def descendants(self, uid):
        children = defaultdict(set)
        for node in self.nodes().values():
            for parent_uid, _ in node.links:
                children[parent_uid].add(node.uid)
        found, queue = set(), [uid]
        while queue:
            for child in children.get(queue.pop(), ()):
                if child not in found:
                    found.add(child)
                    queue.append(child)
        return found

    def create_node(
        self,
        prefix,
        *,
        text,
        origin,
        parents,
        op,
        path="",
        tag_from_uid=False,
        verbatim_ref="",
        derived=None,
        baseline=False,
        said_at=None,
        ref=None,
        name=None,
        tag="",
    ):
        """ノードを作って保存し、経緯のログに 1 行を足す。parents は (UID, 役割) の並び。

        tag_from_uid が真なら、location のタグを、払い出した UID を角括弧で囲んだ形にする。tag を渡すと、location のタグをその値にする。
        name を渡すと、UID の名前をその値にする。
        """
        parent_nodes = [(self.node(uid), role) for uid, role in parents]
        fingerprints = {node.uid: self.fingerprint(node) for node, _ in parent_nodes}
        document = self.tree.find_document(prefix)
        item = self._new_item(document, name)
        item.auto = False
        item.set_attributes(
            {
                "text": text,
                "links": [{node.uid: fingerprints[node.uid]} for node, _ in parent_nodes],
                "roles": {node.uid: role for node, role in parent_nodes},
                "origin": origin,
                "state": STATE_VALID,
                "location": {"path": path, "tag": tag or (f"[{item.uid}]" if tag_from_uid else "")},
                "verbatim_ref": verbatim_ref,
                "recorded_at": journal.recorded_at(),
                "replaced_by": "",
                "baseline": baseline,
                "derived": (not parent_nodes) if derived is None else derived,
                "parents_approved": {},
                **({"said_at": said_at} if said_at else {}),
            }
        )
        item.save()
        node = Node(item)
        self.nodes()[node.uid] = node
        journal.append(
            self.store,
            op,
            node.uid,
            None,
            {"text": node.text, "state": node.state, "links": fingerprints},
            parents=self._parent_entries(parent_nodes, fingerprints),
            ref=ref,
        )
        return node

    def _parent_entries(self, parent_nodes, fingerprints):
        return [
            {"uid": parent.uid, "role": role, "text": self.body_of(parent), "fingerprint": fingerprints[parent.uid]}
            for parent, role in parent_nodes
        ]

    def discard(self, node, said, ref, replaced_by=None):
        """ノードの state を破棄にして保存し、経緯のログに discard の行を足す。"""
        before = {"state": node.state}
        attributes = {"state": STATE_DISCARDED}
        after = {"state": STATE_DISCARDED}
        if replaced_by:
            attributes["replaced_by"] = replaced_by
            after["replaced_by"] = replaced_by
        self._edit(node, attributes)
        journal.append(self.store, "discard", node.uid, before, after, ref=ref, said=said)

    def change_text(self, node, text, op):
        """ノードの本文を変えて保存し、経緯のログに 1 行を足す。"""
        before = self._snapshot(node)
        self._edit(node, {"text": text})
        journal.append(self.store, op, node.uid, before, self._snapshot(node))

    def approve(self, node, said, ref):
        """親へのリンクを、親の現在の内容から計算したフィンガープリントで保存し直し、親の指定を承認済みにする。"""
        parents = node.parents
        parent_nodes = [(self.node(uid), role) for uid, role in parents]
        fingerprints = {parent.uid: self.fingerprint(parent) for parent, _ in parent_nodes}
        own = fingerprint_of(node.uid, self.body_of(node), node.state, fingerprints.items())
        approved = {"ref": ref, "at": journal.recorded_at(), "fingerprint": own}
        before = {"links": dict(node.links), "parents_approved": node.parents_approved}
        self._edit(
            node,
            {
                "links": [{parent.uid: fingerprints[parent.uid]} for parent, _ in parent_nodes],
                "roles": {parent.uid: role for parent, role in parent_nodes},
                "parents_approved": approved,
            },
        )
        journal.append(
            self.store,
            "approve",
            node.uid,
            before,
            {"links": fingerprints, "parents_approved": approved},
            parents=self._parent_entries(parent_nodes, fingerprints),
            ref=ref,
            said=said,
        )

    @staticmethod
    def _edit(node, attributes):
        """項目を取得してから属性を変えて保存する。取得せずに保存すると、ほかの属性が消える。"""
        node.item.load()
        node.item.set_attributes(attributes)

    @staticmethod
    def _snapshot(node):
        return {"text": node.text, "state": node.state, "links": dict(node.links)}

    def _new_item(self, document, name=None):
        directory = Path(document.path)
        if name:
            if (directory / f"{document.prefix}{document.sep}{name}.yml").exists():
                raise LedgerError(f"UID がすでにあります: {document.prefix}{document.sep}{name}")
            return document.add_item(name=name, reorder=False)
        for _ in range(100):
            name = new_name()
            if not (directory / f"{document.prefix}{document.sep}{name}.yml").exists():
                return document.add_item(name=name, reorder=False)
        raise LedgerError("UID を払い出せませんでした")


@contextmanager
def open_provenance(store, repo=None):
    store = Path(store).resolve()
    check_schema(store)
    repo = Path(repo).resolve() if repo else store.parent
    with doorstop_tree(store) as tree:
        yield Provenance(store, repo, tree)
