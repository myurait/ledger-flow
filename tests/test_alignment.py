"""設計と実装の照合で見つかったずれの直しの試験。"""

import json

import pytest

from conftest import run_git
from ledger_flow import journal
from ledger_flow.config import normalize_document_path
from ledger_flow.errors import LedgerError
from ledger_flow.provenance import open_provenance
from ledger_flow.vocab import MARK_ANCESTOR, MARK_REVISED
from sample import tag_statement
from test_aidlc_import import AUDIT, RECORD, build

INVALID_UTF8 = b"\xff\xfe\x80 not utf-8"


def rows_of(sample, op, uid=None):
    return [row for row in journal.read_all(sample.store) if row["op"] == op and (uid is None or row["uid"] == uid)]


def test_根拠にした承認のbasis_forを保存するとき承認のノードのresolveの行が足される(sample):
    first = sample.uids["first"]
    approval = sample.withdraw(first)

    found = rows_of(sample, "resolve", approval)
    assert len(found) == 1
    assert found[0]["after"] == {"basis_for": [first]}
    assert found[0]["basis"] == first


def test_維持の根拠にした承認でもbasis_forの行が足される(sample):
    u = sample.uids
    approval = sample.ledger("answer", "--origin", "承認", "--to", u["plan"], "--text", "維持してよい")
    sample.ledger("resolve", u["plan"], "--keep", "--by", approval)

    found = rows_of(sample, "resolve", approval)
    assert [row["after"] for row in found] == [{"basis_for": [u["plan"]]}]
    assert found[0]["basis"] == u["plan"]


def test_置き換えの行のbasisに置き換え先のノードのUIDが入る(sample):
    first = sample.uids["first"]
    new = sample.replace(first)

    found = rows_of(sample, "resolve", first)
    assert len(found) == 1
    assert found[0]["basis"] == new
    assert found[0]["after"]["replaced_by"] == new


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
    with open_provenance(sample.store, sample.repo) as prov:
        count = len(prov.nodes())

    error = sample.ledger_error("doc", "add", "docs/link.md")

    assert "リポジトリの外" in error
    assert (sample.store / "config.yml").read_text(encoding="utf-8") == before
    with open_provenance(sample.store, sample.repo) as prov:
        assert len(prov.nodes()) == count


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
    assert "（" in sample.ledger("doc", "add", "..memo.md")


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
    """文書のノードを前提に持つ回答と、その回答を親にした同じ文書の記述が循環する構成を作り、上位の記述を直した後の印を返す。"""
    a_name, s_name = names
    u = sample.uids
    rules = sample.repo / "docs/rules.md"
    with open_provenance(sample.store, sample.repo) as prov:
        answer = prov.create_node(
            "QA",
            text="循環の回答",
            origin="一次回答",
            unit="記述",
            parents=[(u["doc_rules"], "前提")],
            op="answer",
            path="docs/rules.md",
            name=a_name,
        )
        rules.write_text(rules.read_text(encoding="utf-8") + "\n- 循環の記述。\n", encoding="utf-8")
        statement = prov.create_node(
            "ST",
            text="循環の記述。",
            origin="整理",
            unit="記述",
            parents=[(answer.uid, "前提")],
            op="register",
            path="docs/rules.md",
            tag_from_uid=True,
            name=s_name,
        )
    tag_statement(rules, "循環の記述。", statement.uid)
    rules.write_text(rules.read_text(encoding="utf-8") + "\n- 上位の記述を直した。\n", encoding="utf-8")
    marks, _ = sample.check()
    return answer.uid, statement.uid, marks


@pytest.mark.parametrize("names", [("aaaaaaaa", "zzzzzzzz"), ("zzzzzzzz", "aaaaaaaa")])
def test_循環のある構成の印はノードの名前の並びに依らず同じ集合になる(sample, names):
    answer, statement, marks = cycle_marks(sample, names)
    document = sample.uids["doc_rules"]

    assert marks[answer]["kind"] == MARK_REVISED
    assert [reason["kind"] for reason in marks[answer]["reasons"]] == [MARK_REVISED]
    assert marks[answer]["reasons"][0]["parent"] == document
    assert marks[statement]["kind"] == MARK_ANCESTOR
    assert marks[statement]["reasons"] == [{"kind": MARK_ANCESTOR, "ancestor": answer}]
    assert marks[document]["kind"] == MARK_ANCESTOR
    assert marks[document]["reasons"] == [{"kind": MARK_ANCESTOR, "ancestor": answer}]


def test_循環のある構成の印の集合は名前を入れ替えても変わらない(sample_template, tmp_path):
    import shutil

    results = []
    for index, names in enumerate([("aaaaaaaa", "zzzzzzzz"), ("zzzzzzzz", "aaaaaaaa")]):
        destination = tmp_path / f"copy{index}" / "repo"
        shutil.copytree(sample_template.repo, destination)
        sample = sample_template.moved_to(destination)
        answer, statement, marks = cycle_marks(sample, names)
        label = {answer: "answer", statement: "statement"}
        results.append({(label.get(uid, uid), mark["kind"]) for uid, mark in marks.items()})
    assert results[0] == results[1]
