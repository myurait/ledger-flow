import hashlib
import secrets
import string
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from doorstop.core.types import Stamp

from ledger_flow import history, journal
from ledger_flow.config import load_config
from ledger_flow.doorstop_env import doorstop_tree
from ledger_flow.errors import LedgerError
from ledger_flow.statements import document_body, find_by_tag, split_statements
from ledger_flow.vocab import STATE_VALID, UNIT_DOCUMENT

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
    def unit(self):
        return _text(self.item.get("unit"))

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
    def basis_for(self):
        return [str(uid) for uid in (self.item.get("basis_for") or [])]

    @property
    def baseline(self):
        return bool(self.item.get("baseline"))

    @property
    def derived(self):
        return bool(self.item.derived)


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

    def document_node(self, path):
        for node in self.nodes().values():
            if node.unit == UNIT_DOCUMENT and node.text == path:
                return node
        raise LedgerError(f"文書のノードがありません: {path}（ledger doc add で足してください）")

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

    def body_of(self, node):
        """フィンガープリントの計算に使う本文。"""
        if node.unit == UNIT_DOCUMENT:
            return document_body(self.document_text(node.text) or "")
        if node.tag and node.path:
            text = self.document_text(node.path)
            if text is not None:
                statement = find_by_tag(split_statements(text), node.tag)
                if statement:
                    return statement.body
        return node.text

    def fingerprint(self, node):
        return self.fingerprint_with_body(node, self.body_of(node))

    def fingerprint_with_body(self, node, body):
        """本文を body に差し替えて計算したフィンガープリント。ファイルは保存しない。"""
        if node.unit == UNIT_DOCUMENT:
            return str(Stamp(node.item.uid, body, node.state))
        return _stamp_with_text(node.item, body)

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

    def create_node(
        self,
        prefix,
        *,
        text,
        origin,
        unit,
        parents,
        op,
        path="",
        tag_from_uid=False,
        verbatim_ref="",
        derived=None,
        baseline=False,
        said_at=None,
        parent_overrides=None,
        ref=None,
        name=None,
        tag="",
    ):
        """ノードを作って保存し、経緯のログに 1 行を足す。parents は (UID, 役割) の並び。

        tag_from_uid が真なら、location のタグを、払い出した UID を角括弧で囲んだ形にする。tag を渡すと、location のタグをその値にする。
        name を渡すと、UID の名前をその値にする。
        parent_overrides は、親の UID ごとの {fingerprint, commit, fallback}。文書のノードの親に、発言の時点の値を入れるときに渡す。
        """
        parent_nodes = [(self.node(uid), role) for uid, role in parents]
        overrides = parent_overrides or {}
        fingerprints = {
            node.uid: overrides[node.uid]["fingerprint"] if node.uid in overrides else self.fingerprint(node)
            for node, _ in parent_nodes
        }
        document = self.tree.find_document(prefix)
        item = self._new_item(document, name)
        item.auto = False
        item.set_attributes(
            {
                "text": text,
                "links": [{node.uid: fingerprints[node.uid]} for node, _ in parent_nodes],
                "roles": {node.uid: role for node, role in parent_nodes},
                "origin": origin,
                "unit": unit,
                "state": STATE_VALID,
                "location": {"path": path, "tag": tag or (f"[{item.uid}]" if tag_from_uid else "")},
                "verbatim_ref": verbatim_ref,
                "recorded_at": journal.recorded_at(),
                "replaced_by": "",
                "baseline": baseline,
                "derived": (not parent_nodes) if derived is None else derived,
                **({"said_at": said_at} if said_at else {}),
            }
        )
        item.save()
        node = Node(item)
        self.nodes()[node.uid] = node
        head = head_commit(self.repo) if any(p.unit == UNIT_DOCUMENT for p, _ in parent_nodes) else None
        journal.append(
            self.store,
            op,
            node.uid,
            None,
            {"text": node.text, "state": node.state, "links": fingerprints},
            parents=[
                self._parent_entry(parent, role, fingerprints[parent.uid], head, overrides.get(parent.uid))
                for parent, role in parent_nodes
            ],
            ref=ref,
        )
        return node

    def _parent_entry(self, parent, role, fingerprint, commit, override=None):
        entry = {"uid": parent.uid, "role": role, "text": None, "fingerprint": fingerprint}
        if parent.unit == UNIT_DOCUMENT:
            entry["commit"] = override["commit"] if override else commit
            if override and override.get("fallback"):
                entry["fallback"] = True
        else:
            entry["text"] = self.body_of(parent)
        return entry

    def change_state(self, node, state, op, basis=None, replaced_by=None):
        """ノードの state を変えて保存し、経緯のログに 1 行を足す。"""
        before = self._snapshot(node)
        attributes = {"state": state}
        if replaced_by:
            attributes["replaced_by"] = replaced_by
        self._edit(node, attributes)
        after = self._snapshot(node)
        if replaced_by:
            after["replaced_by"] = replaced_by
        journal.append(self.store, op, node.uid, before, after, basis=basis)

    def change_text(self, node, text, op):
        """ノードの本文を変えて保存し、経緯のログに 1 行を足す。"""
        before = self._snapshot(node)
        self._edit(node, {"text": text})
        journal.append(self.store, op, node.uid, before, self._snapshot(node))

    def resave_links(self, node, parents, op, basis):
        """親へのリンクを、親の現在の内容から計算したフィンガープリントで保存し直す。parents は (UID, 役割) の並び。"""
        parent_nodes = [(self.node(uid), role) for uid, role in parents]
        fingerprints = {parent.uid: self.fingerprint(parent) for parent, _ in parent_nodes}
        before = self._snapshot(node)
        self._edit(
            node,
            {
                "links": [{parent.uid: fingerprints[parent.uid]} for parent, _ in parent_nodes],
                "roles": {parent.uid: role for parent, role in parent_nodes},
            },
        )
        commit = head_commit(self.repo) if any(p.unit == UNIT_DOCUMENT for p, _ in parent_nodes) else None
        journal.append(
            self.store,
            op,
            node.uid,
            before,
            self._snapshot(node),
            parents=[self._parent_entry(parent, role, fingerprints[parent.uid], commit) for parent, role in parent_nodes],
            basis=basis,
        )

    def add_basis_for(self, node, uid):
        """承認のノードに、解消の根拠にしたノードの UID を足して保存する。"""
        before = node.basis_for
        self._edit(node, {"basis_for": sorted({*before, uid})})
        journal.append(
            self.store,
            "resolve",
            node.uid,
            {"basis_for": before},
            {"basis_for": node.basis_for},
            basis=uid,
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


def head_commit(repo):
    """リポジトリの HEAD のコミット。git のリポジトリでない・コミットが無いときは None。"""
    try:
        result = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True)
    except OSError:
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def _stamp_with_text(item, body):
    """項目の auto を切り、本文を差し替えて stamp を計算する。ファイルは保存しない。"""
    item.load()
    original = str(item.text)
    was_auto = item.auto
    item.auto = False
    try:
        item.text = body
        return str(item.stamp())
    finally:
        item.text = original
        item.auto = was_auto


@contextmanager
def open_provenance(store, repo=None):
    store = Path(store).resolve()
    repo = Path(repo).resolve() if repo else store.parent
    with doorstop_tree(store) as tree:
        yield Provenance(store, repo, tree)
