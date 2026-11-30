import os

import yaml
from doorstop import settings

from conftest import run_git, run_ledger
from ledger_flow.doorstop_env import DISABLED_SETTINGS, doorstop_tree


def snapshot(directory):
    return {
        str(path.relative_to(directory)): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def test_空のディレクトリで初期化すると保存場所ができる(git_repo):
    result = run_ledger("init", cwd=git_repo)
    assert result.returncode == 0, result.stderr

    store = git_repo / "provenance"
    config = yaml.safe_load((store / "config.yml").read_text(encoding="utf-8"))
    assert config == {"schema": 1, "tool_version": "0.2.0", "baseline_commit": None, "documents": []}
    for prefix in ("DOC", "QA", "ST"):
        assert (store / prefix / ".doorstop.yml").is_file()
    assert (store / "log").is_dir()


def test_Doorstopから3つの文書と親子が見える(git_repo):
    run_ledger("init", cwd=git_repo)
    store = git_repo / "provenance"

    with doorstop_tree(store) as tree:
        documents = {str(d.prefix): d for d in tree.documents}
        assert set(documents) == {"DOC", "QA", "ST"}
        assert documents["DOC"].parent is None
        assert documents["QA"].parent == "DOC"
        assert documents["ST"].parent == "QA"
        for document in documents.values():
            assert document.sep == "-"
            assert document.extended_reviewed == ["state"]


def test_gitignoreに3行が足される(git_repo):
    (git_repo / ".gitignore").write_text("__pycache__/", encoding="utf-8")
    run_ledger("init", cwd=git_repo)
    lines = (git_repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert lines == ["__pycache__/", "provenance/.clone-id", "provenance/.view/", "provenance/.inbox/"]


def test_gitattributesにノードを生成されたファイルとして宣言する行が足される(git_repo):
    (git_repo / ".gitattributes").write_text("*.png binary\n", encoding="utf-8")
    run_ledger("init", cwd=git_repo)
    run_ledger("init", cwd=git_repo)
    lines = (git_repo / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert lines == ["*.png binary", "provenance/** linguist-generated=true"]


def test_初期化は2回実行しても壊れない(git_repo):
    run_ledger("init", cwd=git_repo)
    first = snapshot(git_repo)
    result = run_ledger("init", cwd=git_repo)
    assert result.returncode == 0, result.stderr
    assert snapshot(git_repo) == first
    ignored = (git_repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ignored.count("provenance/.clone-id") == 1
    assert ignored.count("provenance/.view/") == 1
    assert ignored.count("provenance/.inbox/") == 1


def test_store指定の保存場所に作る(git_repo, tmp_path):
    store = tmp_path / "elsewhere" / "provenance"
    result = run_ledger("init", "--store", str(store), "--repo", str(git_repo))
    assert result.returncode == 0, result.stderr
    assert (store / "QA" / ".doorstop.yml").is_file()
    assert not (git_repo / ".gitignore").exists()
    assert not (git_repo / ".gitattributes").exists()


def test_環境変数で保存場所を指定できる(git_repo, tmp_path):
    store = tmp_path / "env-store"
    result = run_ledger("init", cwd=git_repo, env={**os.environ, "LEDGER_STORE": str(store)})
    assert result.returncode == 0, result.stderr
    assert (store / "DOC" / ".doorstop.yml").is_file()


def test_Doorstopの設定は呼んだ間だけ切れて戻る(git_repo):
    run_ledger("init", cwd=git_repo)
    store = git_repo / "provenance"
    before = {name: getattr(settings, name) for name in DISABLED_SETTINGS}
    assert all(before.values())

    with doorstop_tree(store):
        assert not any(getattr(settings, name) for name in DISABLED_SETTINGS)
    assert {name: getattr(settings, name) for name in DISABLED_SETTINGS} == before

    settings.REFORMAT = True
    with doorstop_tree(store):
        assert settings.REFORMAT is False


def test_Doorstopの検証の前後で保存場所とgitの状態が変わらない(git_repo):
    run_ledger("init", cwd=git_repo)
    store = git_repo / "provenance"

    with doorstop_tree(store) as tree:
        parent = tree.find_document("QA").add_item(name="k7f3q9xa")
        child = tree.find_document("ST").add_item(name="m2d8w5zc")
        child.link(parent.uid)
    run_git(git_repo, "add", "-A")
    run_git(git_repo, "commit", "-q", "-m", "init")

    before_files = snapshot(store)
    before_status = run_git(git_repo, "status", "--porcelain")
    assert before_status == ""

    with doorstop_tree(store) as tree:
        issues = list(tree.get_issues())
        assert {str(i.uid) for d in tree.documents for i in d} == {"QA-k7f3q9xa", "ST-m2d8w5zc"}
        assert isinstance(issues, list)

    assert snapshot(store) == before_files
    assert run_git(git_repo, "status", "--porcelain") == before_status
    assert run_git(git_repo, "diff", "--cached", "--name-only") == ""
