import json

from conftest import run_git
from ledger_flow import journal
from ledger_flow.provenance import open_provenance
from ledger_flow.records import set_node_state
from sample import ledger

ROW_FIELDS = {"ts", "clone", "op", "uid", "before", "after", "parents", "basis", "ref"}


def test_クローンの識別子は最初の保存のときに作られる(git_repo):
    store = git_repo / "provenance"
    ledger("init", "--store", store, "--repo", git_repo)
    (git_repo / "doc.md").write_text("- 記述\n", encoding="utf-8")
    assert not (store / ".clone-id").exists()
    assert list((store / "log").iterdir()) == []

    ledger("doc", "add", "doc.md", "--store", store, "--repo", git_repo)
    clone = (store / ".clone-id").read_text(encoding="utf-8").strip()
    assert clone
    files = list((store / "log").iterdir())
    assert [path.name for path in files] == [f"{journal.clone_label(store)}.jsonl"]
    assert files[0].name.endswith(f"-{clone}.jsonl")


def test_保存のたびに経緯のログへ1行が足される(sample):
    u = sample.uids
    rows = journal.read_all(sample.store)
    assert [row["op"] for row in rows] == [
        "doc_add", "doc_add", "doc_add", "answer", "register", "ask", "answer", "register", "register", "answer",
    ]
    assert all(set(row) == ROW_FIELDS for row in rows)
    assert [row["ts"] for row in rows] == sorted(row["ts"] for row in rows)

    a5 = next(row for row in rows if row["uid"] == u["a5"])
    assert a5["before"] is None
    assert a5["after"]["state"] == "有効"
    assert a5["after"]["text"] == "A"
    assert {entry["uid"]: entry["role"] for entry in a5["parents"]} == {
        u["q5"]: "対象", u["fr1"]: "前提", u["doc_requirements"]: "前提",
    }
    fr1_entry = next(entry for entry in a5["parents"] if entry["uid"] == u["fr1"])
    assert fr1_entry["text"] == "検索の単位はタスクとする。"
    assert a5["after"]["links"][u["fr1"]] == fr1_entry["fingerprint"]


def test_親が文書のノードのときは本文を入れずコミットを入れる(sample):
    u = sample.uids
    head = run_git(sample.repo, "rev-parse", "HEAD").strip()
    before_commit = next(row for row in journal.read_all(sample.store) if row["uid"] == u["a5"])
    entry = next(item for item in before_commit["parents"] if item["uid"] == u["doc_requirements"])
    assert entry["text"] is None
    assert entry["commit"] is None
    assert entry["fingerprint"]
    assert "commit" not in next(item for item in before_commit["parents"] if item["uid"] == u["fr1"])

    uid = sample.ledger("answer", "--origin", "一次回答", "--text", "コミットの後", "--doc", "docs/rules.md")
    row = next(row for row in journal.read_all(sample.store) if row["uid"] == uid)
    documents = [item for item in row["parents"] if item["uid"] == u["doc_requirements"]]
    assert [(item["text"], item["commit"]) for item in documents] == [(None, head)]
    statements = [item for item in row["parents"] if item["uid"] != u["doc_requirements"]]
    assert all(item["text"] is not None and "commit" not in item for item in statements)


def test_保存の操作を増やすとログの行も増える(sample):
    before = len(journal.read_all(sample.store))
    sample.ledger("ask", "--doc", "docs/rules.md", "--text", "もう1つの質問")
    with open_provenance(sample.store, sample.repo) as prov:
        set_node_state(prov, sample.uids["a5"], "取り下げ")
    rows = journal.read_all(sample.store)
    assert len(rows) == before + 2
    last = rows[-1]
    assert (last["op"], last["uid"]) == ("resolve", sample.uids["a5"])
    assert (last["before"]["state"], last["after"]["state"]) == ("有効", "取り下げ")


def test_ログは複数のファイルの行をtsの順にまとめる(tmp_path):
    store = tmp_path / "provenance"
    (store / "log").mkdir(parents=True)
    rows = {
        "a-1.jsonl": [{"ts": "2026-01-01T00:00:00.002Z", "uid": "x"}, {"ts": "2026-01-01T00:00:00.004Z", "uid": "z"}],
        "b-2.jsonl": [{"ts": "2026-01-01T00:00:00.001Z", "uid": "w"}, {"ts": "2026-01-01T00:00:00.003Z", "uid": "y"}],
    }
    for name, lines in rows.items():
        (store / "log" / name).write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
    assert [row["uid"] for row in journal.read_all(store)] == ["w", "x", "y", "z"]
