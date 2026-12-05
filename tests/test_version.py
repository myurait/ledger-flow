import re
import subprocess
import sys
from pathlib import Path

from conftest import run_ledger


def declared_version(repo_root):
    text = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    return re.search(r'^version = "([^"]+)"', text, re.MULTILINE).group(1)


def test_A1_2_python_mでバージョンを表示する(repo_root):
    result = run_ledger("version")
    assert result.returncode == 0
    assert declared_version(repo_root) in result.stdout


def test_A1_2_コンソールスクリプトでバージョンを表示する(repo_root):
    script = Path(sys.executable).parent / "ledger"
    result = subprocess.run([str(script), "version"], capture_output=True, text=True)
    assert result.returncode == 0
    assert declared_version(repo_root) in result.stdout
