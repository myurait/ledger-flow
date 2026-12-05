import posixpath
from pathlib import Path

import yaml

from ledger_flow.errors import LedgerError

CONFIG_FILE = "config.yml"
SCHEMA = 2
OLD_SCHEMA_MESSAGE = "保存場所のスキーマが古い。作り直しが要る"


def load_config(store):
    path = Path(store) / CONFIG_FILE
    if not path.is_file():
        raise LedgerError(f"設定ファイルがありません: {path}（ledger init で作ってください）")
    config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    config.setdefault("documents", [])
    if config["documents"] is None:
        config["documents"] = []
    return config


def check_schema(store):
    """スキーマが古い保存場所では LedgerError にする。"""
    if load_config(store).get("schema") != SCHEMA:
        raise LedgerError(OLD_SCHEMA_MESSAGE)


def save_config(store, config):
    text = yaml.safe_dump(config, allow_unicode=True, sort_keys=False, default_flow_style=False)
    (Path(store) / CONFIG_FILE).write_text(text, encoding="utf-8")


def normalize_document_path(value, repo):
    """文書のパスを、リポジトリの根からの相対パス（スラッシュ区切り）にする。"""
    path = Path(value)
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(Path(repo).resolve())
        except ValueError:
            raise LedgerError(f"文書がリポジトリの外にあります: {value}") from None
    normalized = posixpath.normpath(path.as_posix())
    if ".." in path.parts or normalized == ".":
        raise LedgerError(f"文書のパスが不正です: {value}")
    return normalized


def find_document_entry(config, path):
    for entry in config["documents"]:
        if entry.get("path") == path:
            return entry
    raise LedgerError(f"文書が登録されていません: {path}（ledger doc add で足してください）")
