import pytest

OLD_DIRECTORIES = ["roles", "rules", "scripts", "templates"]
NEW_PATHS = ["src/ledger_flow", "aidlc-plugin/ledger-flow", "tests", "design"]


@pytest.mark.parametrize("name", NEW_PATHS)
def test_A1_1_新しい構成のディレクトリがある(repo_root, name):
    assert (repo_root / name).is_dir()


@pytest.mark.parametrize("name", OLD_DIRECTORIES)
def test_A1_1_旧ledger_flowのディレクトリが無い(repo_root, name):
    assert not (repo_root / name).exists()


def test_A1_1_aidlc_pluginの定義がある(repo_root):
    import json

    plugin = json.loads((repo_root / "aidlc-plugin/ledger-flow/.aidlc-plugin/plugin.json").read_text(encoding="utf-8"))
    assert plugin["name"] == "ledger-flow"
    assert plugin["dependencies"] == ["core"]
