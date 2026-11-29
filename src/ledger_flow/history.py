import re
import subprocess
from datetime import datetime, time, timezone

from ledger_flow.errors import LedgerError
from ledger_flow.statements import split_statements

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_COMMIT = re.compile(r"[0-9a-f]{7,64}")


def is_commit_hash(value):
    """設定やログから来たコミットの値を git に渡してよい形か。オプションとして解釈される値を通さない。"""
    return isinstance(value, str) and _COMMIT.fullmatch(value) is not None


def parse_said_at(value):
    """ISO 8601 の日付か日時を、UTC の `YYYY-MM-DDTHH:MM:SSZ` にする。日付だけなら、その日の終わりにする。"""
    text = str(value).strip()
    try:
        if _DATE.fullmatch(text):
            moment = datetime.combine(datetime.fromisoformat(text).date(), time(23, 59, 59))
        else:
            moment = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        raise LedgerError(f"--said-at は ISO 8601 の日付か日時で指定してください: {value}") from None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone(timezone.utc).strftime(_UTC_FORMAT)


def git(repo, *args):
    """git の出力。git のリポジトリでない・失敗したときは None。"""
    try:
        result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    except OSError:
        return None
    return result.stdout.decode("utf-8", errors="replace") if result.returncode == 0 else None


def resolve_commit(repo, name):
    if name.startswith("-"):
        return None
    out = git(repo, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")
    return out.strip() or None if out is not None else None


def commit_before(repo, path, said_at):
    """said_at（UTC の正規形）より前で、path を最後に変えたコミット。無ければ None。"""
    moment = datetime.strptime(said_at, _UTC_FORMAT)
    out = git(repo, "log", "-1", f"--before={moment:%Y-%m-%d %H:%M:%S} +0000", "--format=%H", "--", path)
    return out.strip() or None if out is not None else None


def file_at(repo, commit, path):
    """コミットの時点のファイルの内容。取得できなければ None。"""
    if not is_commit_hash(commit):
        return None
    return git(repo, "show", f"{commit}:./{path}")


def diff_since(repo, commit, path):
    """コミットから作業ツリーまでの path の差分。取得できなければ None。"""
    if not is_commit_hash(commit):
        return None
    return git(repo, "diff", "--no-color", "--no-ext-diff", "--no-textconv", commit, "--", path)


def statement_bodies(repo, commit, path):
    """コミットの時点の文書の、記述の本文の集合。文書が無ければ None。"""
    text = file_at(repo, commit, path)
    return None if text is None else {statement.body for statement in split_statements(text)}
