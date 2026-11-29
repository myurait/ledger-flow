import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def run_git(directory, *args):
    return subprocess.run(
        ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def run_ledger(*args, cwd=None, env=None):
    return subprocess.run(
        [sys.executable, "-m", "ledger_flow", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )


@pytest.fixture
def repo_root():
    return REPO_ROOT


@pytest.fixture
def git_repo(tmp_path):
    directory = tmp_path / "target"
    directory.mkdir()
    run_git(directory, "init", "-q")
    return directory
