import os
from pathlib import Path

from ledger_flow.errors import LedgerError

STORE_DIRNAME = "provenance"
STORE_ENV = "LEDGER_STORE"


def find_store(explicit=None, env=None, cwd=None):
    """--store、環境変数、上へたどった provenance/ の順にノードの保存場所を決める。"""
    env = os.environ if env is None else env
    cwd = Path.cwd() if cwd is None else Path(cwd)
    if explicit:
        return _existing(Path(explicit), "--store")
    if env.get(STORE_ENV):
        return _existing(Path(env[STORE_ENV]), STORE_ENV)
    for directory in [cwd, *cwd.parents]:
        candidate = directory / STORE_DIRNAME
        if candidate.is_dir():
            return candidate.resolve()
    raise LedgerError(
        f"ノードの保存場所（{STORE_DIRNAME}/）が見つかりません。"
        "ledger init で作るか、--store か環境変数 LEDGER_STORE で指定してください。"
    )


def target_store(explicit=None, env=None, cwd=None):
    """ledger init が作る保存場所。指定が無ければ、実行したディレクトリの provenance/ にする。"""
    env = os.environ if env is None else env
    cwd = Path.cwd() if cwd is None else Path(cwd)
    if explicit:
        return Path(explicit).resolve()
    if env.get(STORE_ENV):
        return Path(env[STORE_ENV]).resolve()
    return (cwd / STORE_DIRNAME).resolve()


def _existing(path, source):
    if not path.is_dir():
        raise LedgerError(f"{source} で指定されたノードの保存場所がありません: {path}")
    return path.resolve()
