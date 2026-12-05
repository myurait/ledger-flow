from pathlib import Path

import yaml

from ledger_flow.config import SCHEMA
from ledger_flow.doorstop_env import doorstop_tree

SEPARATOR = "-"
DOCUMENTS = (("QA", None), ("ST", "QA"))
REVIEWED_ATTRIBUTES = ["state"]
TOOL_VERSION = "0.2.0"

CONFIG_TEXT = f"""schema: {SCHEMA}
tool_version: "{TOOL_VERSION}"
baseline_commit: null
documents: []
"""


def init_store(store, repo=None):
    """ノードの保存場所を作る。すでにあるものは作り直さない。作った項目の名前を返す。"""
    store = Path(store)
    created = []
    store.mkdir(parents=True, exist_ok=True)

    config = store / "config.yml"
    if not config.exists():
        config.write_text(CONFIG_TEXT, encoding="utf-8")
        created.append("config.yml")

    log_dir = store / "log"
    if not log_dir.is_dir():
        log_dir.mkdir()
        created.append("log/")

    created.extend(_create_documents(store))

    repo = Path(repo) if repo else store.parent
    relative = _relative_to_repo(repo, store)
    if relative is not None:
        ignored = [f"{relative}/.clone-id", f"{relative}/.view/", f"{relative}/.inbox/"]
        if _add_lines(repo / ".gitignore", ignored):
            created.append(".gitignore")
        if _add_lines(repo / ".gitattributes", [f"{relative}/** linguist-generated=true"]):
            created.append(".gitattributes")
    return created


def _create_documents(store):
    created = []
    with doorstop_tree(store) as tree:
        existing = {str(document.prefix) for document in tree.documents}
        for prefix, parent in DOCUMENTS:
            if prefix in existing:
                continue
            document = tree.create_document(
                store / prefix, prefix, sep=SEPARATOR, parent=parent
            )
            _save_document_config(Path(document.config))
            created.append(f"{prefix}/")
    return created


def _save_document_config(config):
    """Document の属性への代入は .doorstop.yml を保存し直して欄を消すことがあるので、作った後にファイルとして保存する。"""
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    data["attributes"] = {"reviewed": list(REVIEWED_ATTRIBUTES)}
    config.write_text(
        yaml.safe_dump(data, default_flow_style=False, sort_keys=True),
        encoding="utf-8",
    )


def _relative_to_repo(repo, store):
    try:
        return store.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return None


def _add_lines(path, wanted):
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    present = set(text.splitlines())
    missing = [line for line in wanted if line not in present]
    if not missing:
        return False
    if text and not text.endswith("\n"):
        text += "\n"
    path.write_text(text + "\n".join(missing) + "\n", encoding="utf-8")
    return True
