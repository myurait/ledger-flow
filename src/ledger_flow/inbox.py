import json
import re
from pathlib import Path

from ledger_flow import journal
from ledger_flow.errors import LedgerError

INBOX_DIR = ".inbox"


def safe_session(session_id):
    """セッションの識別子をファイル名にする。パスの区切りなどは「_」にする。"""
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(session_id)) or "_"


def _file(store, session):
    return Path(store) / INBOX_DIR / f"{safe_session(session)}.jsonl"


def add_prompt(store, session_id, text):
    """発言の原文を、セッションのファイルに 1 行足す。足した行を返す。"""
    path = _file(store, session_id)
    path.parent.mkdir(exist_ok=True)
    number = len(_rows(path)) + 1
    row = {"id": number, "ts": journal.timestamp_ms(), "session_id": session_id, "text": text}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def _rows(path):
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def resolve_session(store, session=None):
    """--session があればその識別子、無ければ発言の置き場所で最も新しいファイルの識別子。"""
    if session:
        return safe_session(session)
    files = sorted(
        (Path(store) / INBOX_DIR).glob("*.jsonl"),
        key=lambda path: (path.stat().st_mtime_ns, path.name),
    ) if (Path(store) / INBOX_DIR).is_dir() else []
    if not files:
        raise LedgerError("発言の置き場所に発言がありません（フックが保存した発言が要ります）")
    return files[-1].stem


def list_prompts(store, session=None):
    """(セッションの識別子, 発言の行の一覧)。"""
    name = resolve_session(store, session)
    path = Path(store) / INBOX_DIR / f"{name}.jsonl"
    if not path.is_file():
        raise LedgerError(f"発言の置き場所にセッションがありません: {name}")
    return name, _rows(path)


def verbatim_text(store, number, session=None, excerpt=None):
    """発言の原文の全体か、原文にそのまま現れる抜粋。(本文, 原文の出どころ) を返す。"""
    name, rows = list_prompts(store, session)
    row = next((item for item in rows if item["id"] == number), None)
    if row is None:
        raise LedgerError(f"発言 {number} がありません（セッション {name}）")
    original = row["text"]
    text = original
    if excerpt is not None:
        if not excerpt.strip() or excerpt not in original:
            raise LedgerError("抜粋が、発言の原文の中にそのまま現れません。保存しません")
        text = excerpt
    return text, f"セッション {name} 発言 {number}"
