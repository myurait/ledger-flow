"""設計と実装の照合で見つかったずれの直しの試験。"""

import json

import pytest

from conftest import run_git
from ledger_flow import journal
from ledger_flow.config import normalize_document_path
from ledger_flow.errors import LedgerError
from ledger_flow.provenance import open_provenance
from test_aidlc_import import AUDIT, RECORD, build

INVALID_UTF8 = b"\xff\xfe\x80 not utf-8"


def rows_of(sample, op, uid=None):
    return [row for row in journal.read_all(sample.store) if row["op"] == op and (uid is None or row["uid"] == uid)]


def test_baseline_setが経緯のログにbaselineの行を足す(sample):
    commit = sample.ledger("baseline", "set").split(": ")[-1].strip()
    head = run_git(sample.repo, "rev-parse", "HEAD").strip()

    found = rows_of(sample, "baseline")
    assert len(found) == 1
    assert found[0]["uid"] == ""
    assert found[0]["after"] == {"baseline_commit": head}
    assert commit == head
    reports = sample.check()[1]
    assert not [report for report in reports if report["kind"] in ("経緯のログの変更", "原文の変更")]


@pytest.fixture
def outside_file(tmp_path):
    path = tmp_path / "outside.md"
    path.write_text("# 外\n\n- 外の記述。\n", encoding="utf-8")
    return path


def test_doc_addはシンボリックリンクで外を指す文書を登録せずエラーにする(sample, outside_file):
    (sample.repo / "docs/link.md").symlink_to(outside_file)
    before = (sample.store / "config.yml").read_text(encoding="utf-8")

    error = sample.ledger_error("doc", "add", "docs/link.md")

    assert "リポジトリの外" in error
    assert (sample.store / "config.yml").read_text(encoding="utf-8") == before


def test_aidlc_importは外を指す監査ログのファイルを取得せずエラーにする(tmp_path):
    record = build(tmp_path / "repo")
    outside = tmp_path / "outside-audit.md"
    outside.write_bytes(INVALID_UTF8)
    audit = record.repo / AUDIT
    audit.unlink()
    audit.symlink_to(outside)

    error = record.sample.ledger_error("aidlc", "import", "--record", record.repo / RECORD)

    assert "リポジトリの外" in error
    assert not [node for node in record.nodes().values() if node["origin"] == "補完"]


def test_aidlc_importは記録ディレクトリが外を指すときエラーにする(tmp_path):
    record = build(tmp_path / "repo")
    outside = tmp_path / "outside-record"
    (outside / "audit").mkdir(parents=True)
    (outside / "audit" / "host-1.md").write_bytes(INVALID_UTF8)
    link = record.repo / "aidlc/link-record"
    link.symlink_to(outside)

    error = record.sample.ledger_error("aidlc", "import", "--record", link)

    assert "リポジトリの外" in error


def test_ドットドットで始まる名前の通常のファイルは拒否しない(tmp_path):
    assert normalize_document_path("..memo.md", tmp_path) == "..memo.md"
    assert normalize_document_path("docs/..memo.md", tmp_path) == "docs/..memo.md"
    assert normalize_document_path("...", tmp_path) == "..."


@pytest.mark.parametrize("value", ["..", "../outside.md", "docs/../../outside.md", "docs/../x.md"])
def test_パスの要素にドットドットがあれば拒否する(tmp_path, value):
    with pytest.raises(LedgerError):
        normalize_document_path(value, tmp_path)


def test_絶対パスはリポジトリの外なら拒否し中なら相対にする(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert normalize_document_path(str(repo / "docs" / "a.md"), repo) == "docs/a.md"
    with pytest.raises(LedgerError):
        normalize_document_path(str(tmp_path / "other.md"), repo)


def test_doc_addはドットドットで始まる名前のファイルを登録できる(sample):
    (sample.repo / "..memo.md").write_text("# メモ\n\n- 記述。\n", encoding="utf-8")
    assert sample.ledger("doc", "add", "..memo.md") == "文書を登録しました: ..memo.md"


def test_空の本文のanswerは保存せずエラーにする(sample):
    count = len(list((sample.store / "log").glob("*.jsonl")))
    with open_provenance(sample.store, sample.repo) as prov:
        nodes = len(prov.nodes())
    rows = len(journal.read_all(sample.store))

    for args in (("--text", ""), ("--text", "  \n")):
        error = sample.ledger_error("answer", "--origin", "一次回答", *args)
        assert "空" in error
    error = sample.ledger_error(
        "answer", "--origin", "一次回答", "--source", "docs/requirements.md", "--text", ""
    )
    assert "空" in error

    with open_provenance(sample.store, sample.repo) as prov:
        assert len(prov.nodes()) == nodes
    assert len(journal.read_all(sample.store)) == rows
    assert len(list((sample.store / "log").glob("*.jsonl"))) == count


def test_空の発言を本文にするpromptのanswerもエラーにする(sample):
    inbox = sample.store / ".inbox"
    inbox.mkdir()
    (inbox / "s1.jsonl").write_text(
        json.dumps({"id": 1, "ts": "2026-01-01T00:00:00.000Z", "session_id": "s1", "text": ""}) + "\n",
        encoding="utf-8",
    )
    error = sample.ledger_error("answer", "--origin", "一次回答", "--prompt", 1, "--session", "s1")
    assert "空" in error


def test_空でないanswerは従来どおり保存される(sample):
    assert sample.ledger("answer", "--origin", "一次回答", "--text", "答え")


def cycle_marks(sample, names):
    """親が改定される回答と、その回答を親にした記述が、リンクで循環する構成を作り、親を直した後の印を返す。"""
    a_name, b_name = names
    u = sample.uids
    with open_provenance(sample.store, sample.repo) as prov:
        first = prov.create_node(
            "QA", text="循環の回答", origin="一次回答", parents=[(u["fr1"], "前提")], op="answer", name=a_name
        )
        second = prov.create_node(
            "QA", text="循環の記述", origin="一次回答", parents=[(first.uid, "前提")], op="answer", name=b_name
        )
    sample.approve(first.uid, second.uid)
    with open_provenance(sample.store, sample.repo) as prov:
        links = [{u["fr1"]: prov.fingerprint(prov.node(u["fr1"]))}, {second.uid: prov.fingerprint(second)}]
    sample.edit_node(first.uid, {"links": links, "roles": {u["fr1"]: "前提", second.uid: "前提"}})
    requirements = sample.repo / "docs/requirements.md"
    requirements.write_text(requirements.read_text(encoding="utf-8").replace("タスクとする", "タスク群とする"), encoding="utf-8")
    sample.ledger("import")
    marks, _ = sample.check()
    return first.uid, second.uid, marks


@pytest.mark.parametrize("names", [("aaaaaaaa", "zzzzzzzz"), ("zzzzzzzz", "aaaaaaaa")])
def test_循環のある構成の印はノードの名前の並びに依らず同じ集合になる(sample, names):
    first, second, marks = cycle_marks(sample, names)

    assert {reason["parent"] for reason in marks[first]["reasons"]} == {sample.uids["fr1"]}
    assert second in marks


def test_循環のある構成の印の集合は名前を入れ替えても変わらない(sample_template, tmp_path):
    import shutil

    results = []
    for index, names in enumerate([("aaaaaaaa", "zzzzzzzz"), ("zzzzzzzz", "aaaaaaaa")]):
        destination = tmp_path / f"copy{index}" / "repo"
        shutil.copytree(sample_template.repo, destination)
        sample = sample_template.moved_to(destination)
        first, second, marks = cycle_marks(sample, names)
        label = {first: "first", second: "second"}
        results.append({(label.get(uid, uid), bool(mark["reasons"])) for uid, mark in marks.items()})
    assert results[0] == results[1]
