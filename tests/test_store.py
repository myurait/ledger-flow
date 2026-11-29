import pytest

from conftest import run_ledger
from ledger_flow.errors import LedgerError
from ledger_flow.store import find_store


def test_上へたどってprovenanceを見つける(git_repo):
    run_ledger("init", cwd=git_repo)
    nested = git_repo / "a" / "b"
    nested.mkdir(parents=True)
    assert find_store(cwd=nested, env={}) == (git_repo / "provenance").resolve()


def test_store指定が環境変数より優先される(tmp_path):
    explicit = tmp_path / "explicit"
    from_env = tmp_path / "from-env"
    explicit.mkdir()
    from_env.mkdir()
    assert find_store(explicit, {"LEDGER_STORE": str(from_env)}, cwd=tmp_path) == explicit.resolve()


def test_環境変数で指定できる(tmp_path):
    from_env = tmp_path / "from-env"
    from_env.mkdir()
    assert find_store(None, {"LEDGER_STORE": str(from_env)}, cwd=tmp_path) == from_env.resolve()


def test_保存場所が無いとエラーになる(tmp_path):
    with pytest.raises(LedgerError, match="provenance"):
        find_store(cwd=tmp_path, env={})


def test_指定した保存場所が無いとエラーになる(tmp_path):
    with pytest.raises(LedgerError, match="--store"):
        find_store(tmp_path / "missing", {}, cwd=tmp_path)
