import pytest

from ledger_flow import history


@pytest.mark.parametrize("value", ["--output=/tmp/x", "-p", "HEAD", "main", "", None, "abc", "g" * 40])
def test_コミットのハッシュの形でない値はgitに渡さない(tmp_path, value):
    assert not history.is_commit_hash(value)
    assert history.file_at(tmp_path, value, "docs/requirements.md") is None
    assert history.diff_since(tmp_path, value, "docs/requirements.md") is None


@pytest.mark.parametrize("value", ["b8476b3", "a" * 40, "0" * 64])
def test_コミットのハッシュの形の値は通す(value):
    assert history.is_commit_hash(value)
