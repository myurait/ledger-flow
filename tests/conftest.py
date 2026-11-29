import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def run_git(directory, *args, env=None):
    return subprocess.run(
        ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout


def commit_at(directory, date, message):
    """すべての変更を、コミットの日時を date（ISO 8601 の日時とオフセット）にしてコミットし、コミットのハッシュを返す。"""
    run_git(directory, "add", "-A")
    env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    run_git(directory, "commit", "-q", "-m", message, env=env)
    return run_git(directory, "rev-parse", "HEAD").strip()


def run_ledger(*args, cwd=None, env=None, input=None):
    return subprocess.run(
        [sys.executable, "-m", "ledger_flow", *args],
        cwd=cwd,
        env=env,
        input=input,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="session")
def sample_template(tmp_path_factory):
    from sample import build_sample

    return build_sample(tmp_path_factory.mktemp("sample") / "repo")


@pytest.fixture
def sample(sample_template, tmp_path):
    import shutil

    destination = tmp_path / "repo"
    shutil.copytree(sample_template.repo, destination)
    return sample_template.moved_to(destination)


@pytest.fixture
def repo_root():
    return REPO_ROOT


@pytest.fixture
def git_repo(tmp_path):
    directory = tmp_path / "target"
    directory.mkdir()
    run_git(directory, "init", "-q")
    return directory
