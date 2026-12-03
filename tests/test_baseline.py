"""12_実装の計画.md の A6（導入前の記録からの取り込み）の試験 1〜5。日付の違うコミットの履歴を持つリポジトリを作って確認する。"""

import json
import time
from dataclasses import dataclass

import pytest
from doorstop.core.types import UID, Stamp

from conftest import commit_at, run_git
from ledger_flow.errors import LedgerError
from ledger_flow.history import parse_said_at
from ledger_flow.provenance import open_provenance
from ledger_flow.statements import document_body
from sample import Sample, ledger

D1 = "2026-01-10T12:00:00+00:00"
D2 = "2026-02-10T12:00:00+00:00"
D3 = "2026-03-10T12:00:00+00:00"
BEFORE_D1 = "2025-12-31T12:00:00+00:00"
BETWEEN = "2026-02-15T12:00:00+00:00"
LATER = "2026-02-20T12:00:00+00:00"
EARLIER = "2026-02-01T12:00:00+00:00"
AFTER_D3 = "2026-04-01T12:00:00+00:00"

REQUIREMENTS_V1 = "# 要件\n\n- 検索の単位はタスクとする。\n- 検索結果は新しい順に出す。\n"
REQUIREMENTS_V3 = "# 要件\n\n- 検索の単位はタスクとコメントとする。\n- 検索結果は新しい順に出す。\n- 検索結果は100件までにする。\n"
DECISIONS = "# 判断の記録\n\n- オーナー: 検索の単位はタスクでよい。\n- オーナー: 並び順は新しい順にする。\n"
SAID = "検索の単位はタスクでよい。"
SAID_2 = "並び順は新しい順にする。"
UNTAGGED = "タグの無い記述"
ORPHAN = "対象の提案が残っていない承認"


@dataclass
class History:
    sample: Sample
    commits: dict

    def answer(self, said_at, text=SAID, origin="一次回答", *extra):
        return self.sample.ledger(
            "answer", "--origin", origin, "--text", text, "--doc", "docs/decisions.md",
            "--source", "docs/decisions.md", "--said-at", said_at, *extra,
        )

    def node(self, uid):
        with open_provenance(self.sample.store, self.sample.repo) as prov:
            node = prov.node(uid)
            return {
                "links": dict(node.links),
                "roles": node.roles,
                "baseline": node.baseline,
                "said_at": node.said_at,
                "verbatim_ref": node.verbatim_ref,
                "origin": node.origin,
            }

    def journal_parents(self, uid):
        from ledger_flow import journal

        row = [row for row in journal.read_all(self.sample.store) if row["uid"] == uid][0]
        return {entry["uid"]: entry for entry in row["parents"]}


def build_repo(repo):
    """上位の文書を作る（D1）→ 発言を別の文書に残す（D2）→ 上位の文書を改定する（D3）の履歴を作る。"""
    repo.mkdir(parents=True)
    run_git(repo, "init", "-q")
    (repo / "docs").mkdir()
    (repo / "docs/requirements.md").write_text(REQUIREMENTS_V1, encoding="utf-8")
    commits = {"d1": commit_at(repo, D1, "要件を作る")}
    (repo / "docs/decisions.md").write_text(DECISIONS, encoding="utf-8")
    commits["d2"] = commit_at(repo, D2, "判断を残す")
    (repo / "docs/requirements.md").write_text(REQUIREMENTS_V3, encoding="utf-8")
    commits["d3"] = commit_at(repo, D3, "要件を改定する")
    return commits


@pytest.fixture
def history(tmp_path):
    repo = tmp_path / "repo"
    commits = build_repo(repo)
    sample = Sample(repo, {})
    ledger("init", "--store", sample.store, "--repo", repo)
    sample.ledger("doc", "add", "docs/requirements.md")
    sample.ledger("doc", "add", "docs/decisions.md", "--upstream", "docs/requirements.md")
    with open_provenance(sample.store, repo) as prov:
        sample.uids["doc_requirements"] = prov.document_node("docs/requirements.md").uid
    return History(sample, commits)


def requirements_stamp(history, body):
    return str(Stamp(UID(history.sample.uids["doc_requirements"]), document_body(body), "有効"))


def reports_of(sample, kind):
    _, reports = sample.check()
    return [report for report in reports if report["kind"] == kind]


def test_A6_1_導入の時点のコミットから変わっていない記述は導入前として数えられ導入の後の記述だけがタグの無い記述になる(history):
    sample = history.sample
    assert len(reports_of(sample, UNTAGGED)) == 5

    output = sample.ledger("baseline", "set", history.commits["d2"])
    assert history.commits["d2"] in output
    assert history.commits["d2"] in (sample.store / "config.yml").read_text(encoding="utf-8")

    untagged = reports_of(sample, UNTAGGED)
    details = " ".join(report["detail"] for report in untagged)
    assert len(untagged) == 2
    assert "検索の単位はタスクとコメントとする。" in details
    assert "検索結果は100件までにする。" in details
    assert "検索結果は新しい順に出す。" not in details
    assert "オーナー" not in details

    documents = {entry["path"]: entry for entry in json.loads(sample.ledger("docs", "--json"))["documents"]}
    assert documents["docs/requirements.md"]["baseline_statements"] == 1
    assert documents["docs/decisions.md"]["baseline_statements"] == 2
    text = sample.ledger("docs")
    assert "出所の記録なし（導入前）の記述: 1" in text and "出所の記録なし（導入前）の記述: 2" in text


def test_A6_1_導入の時点にその文書が無ければ導入前の記述は無く指定しなければ現在のコミットになる(history):
    sample = history.sample
    sample.ledger("baseline", "set", history.commits["d1"])
    documents = {entry["path"]: entry for entry in json.loads(sample.ledger("docs", "--json"))["documents"]}
    assert documents["docs/requirements.md"]["baseline_statements"] == 1
    assert documents["docs/decisions.md"]["baseline_statements"] == 0
    assert len(reports_of(sample, UNTAGGED)) == 2 + 2

    sample.ledger("baseline", "set")
    assert history.commits["d3"] in (sample.store / "config.yml").read_text(encoding="utf-8")
    assert "コミットを取得できません" in sample.ledger_error("baseline", "set", "no-such-commit")


def test_A6_2_発言の時点の上位の文書の内容によるフィンガープリントが前提に入る(history):
    uid = history.answer(BETWEEN)
    node = history.node(uid)
    doc = history.sample.uids["doc_requirements"]

    assert node["baseline"] is True
    assert node["said_at"] == "2026-02-15T12:00:00Z"
    assert node["verbatim_ref"] == "docs/decisions.md"
    assert node["roles"][doc] == "前提"
    assert node["links"][doc] == requirements_stamp(history, REQUIREMENTS_V1)
    entry = history.journal_parents(uid)[doc]
    assert entry["commit"] == history.commits["d1"]
    assert "fallback" not in entry

    later = history.answer(AFTER_D3, SAID_2, "承認", "--premise", doc)
    assert history.node(later)["links"][doc] == requirements_stamp(history, REQUIREMENTS_V3)
    assert history.journal_parents(later)[doc]["commit"] == history.commits["d3"]


def test_A6_2_履歴から取得できなかったノードは現在の値になり経緯のログのfallbackで区別できる(history):
    uid = history.answer(BEFORE_D1)
    doc = history.sample.uids["doc_requirements"]
    assert history.node(uid)["links"][doc] == requirements_stamp(history, REQUIREMENTS_V3)
    entry = history.journal_parents(uid)[doc]
    assert entry["fallback"] is True and entry["commit"] is None


def test_A6_2_既定2は発言の時点がそのノードより前の同じ文書の導入前の回答と承認だけを結ぶ(history):
    doc = history.sample.uids["doc_requirements"]
    first = history.answer(BETWEEN)
    second = history.answer(LATER, SAID_2)
    earlier = history.answer(EARLIER)
    ordinary = history.sample.ledger(
        "answer", "--origin", "一次回答", "--text", "あとで答え直す", "--doc", "docs/decisions.md"
    )

    assert set(history.node(first)["roles"]) == {doc}
    assert history.node(second)["roles"] == {doc: "前提", first: "前提"}
    assert history.node(earlier)["roles"] == {doc: "前提"}
    assert {first, second, earlier} <= set(history.node(ordinary)["roles"])


def test_A6_2_発言の原文の文書は現在の内容にそのまま現れリポジトリの中のファイルに限る(history):
    sample = history.sample
    base = ("answer", "--origin", "一次回答", "--said-at", BETWEEN)
    assert "そのまま現れません" in sample.ledger_error(*base, "--text", "文書に無い文", "--source", "docs/decisions.md")
    assert "取得できません" in sample.ledger_error(*base, "--text", SAID, "--source", "docs/missing.md")
    outside = sample.repo.parent / "outside.md"
    outside.write_text(SAID, encoding="utf-8")
    assert "リポジトリの外" in sample.ledger_error(*base, "--text", SAID, "--source", str(outside))
    (sample.repo / "docs/link.md").symlink_to(outside)
    assert "取得できません" in sample.ledger_error(*base, "--text", SAID, "--source", "docs/link.md")

    (sample.repo / "memo.md").write_text(f"メモ: {SAID}\n", encoding="utf-8")
    uid = sample.ledger(*base, "--text", SAID, "--source", "memo.md")
    assert history.node(uid)["verbatim_ref"] == "memo.md"


def test_A6_2_日付だけの発言の時点はその日の終わりになり日時はUTCに直す(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    try:
        assert parse_said_at("2026-02-15") == "2026-02-15T23:59:59Z"
        assert parse_said_at("2026-02-15T12:00:00Z") == "2026-02-15T12:00:00Z"
        assert parse_said_at("2026-02-15T21:00:00+09:00") == "2026-02-15T12:00:00Z"
        assert parse_said_at("2026-02-15 08:30") == "2026-02-15T08:30:00Z"
    finally:
        monkeypatch.undo()
        time.tzset()
    with pytest.raises(LedgerError, match="ISO 8601"):
        parse_said_at("来週")


def test_A6_3_発言の日付より後に上位の文書が改定されている回答に印が立ち発言の時点との差分がshowに出る(history):
    sample = history.sample
    doc = sample.uids["doc_requirements"]
    stale = history.answer(BETWEEN)
    fresh = history.answer(AFTER_D3, SAID_2, "承認", "--premise", doc)

    marks, _ = sample.check()
    assert marks[stale]["kind"] == "premise-revised"
    assert [reason["parent"] for reason in marks[stale]["reasons"]] == [doc]
    assert fresh not in marks

    output = sample.ledger("show", stale)
    assert f"差分（記録した時点のコミット {history.commits['d1'][:7]} と現在の作業ツリー）" in output
    assert "-- 検索の単位はタスクとする。" in output
    assert "+- 検索の単位はタスクとコメントとする。" in output
    assert "+- 検索結果は100件までにする。" in output
    assert "発言の時点: 2026-02-15T12:00:00Z" in output

    shown = json.loads(sample.ledger("show", stale, "--json"))
    assert "+- 検索結果は100件までにする。" in shown["mark"]["reasons"][0]["diff"]
    assert json.loads(sample.ledger("show", fresh, "--json"))["mark"] is None


def test_A6_3_発言の時点の文書を取得できなかった回答は差分を出さずその旨を出す(history):
    sample = history.sample
    uid = history.answer(BEFORE_D1)
    (sample.repo / "docs/requirements.md").write_text(REQUIREMENTS_V3 + "- 追加の要件\n", encoding="utf-8")
    assert sample.check()[0][uid]["kind"] == "premise-revised"
    assert "差分: 発言の時点の文書を取得できなかったため、差分は出せません" in sample.ledger("show", uid)
    assert json.loads(sample.ledger("show", uid, "--json"))["mark"]["reasons"][0]["diff"] is None


def test_A6_4_提案が残っていない承認は対象の提案が残っていない承認と表示される(history):
    sample = history.sample
    uid = history.answer(BETWEEN, SAID, "承認")
    assert history.node(uid)["origin"] == "承認"

    kinds = {(report["kind"], report["uid"]) for report in sample.check()[1]}
    assert (ORPHAN, uid) in kinds
    assert not any(kind == "承認が対象を持たない" for kind, _ in kinds)
    assert f"報告（{ORPHAN}）: {uid}" in sample.ledger("check")

    message = sample.ledger_error("answer", "--origin", "承認", "--text", SAID, "--doc", "docs/decisions.md")
    assert "対象（--to）" in message


def test_A6_5_ノードをリポジトリの外に保存する指定で実行しても見本のリポジトリに差分が出ない(tmp_path):
    repo = tmp_path / "repo"
    commits = build_repo(repo)
    store = tmp_path / "external-store"

    def run(*args):
        return ledger(*args, "--store", store, "--repo", repo)

    assert run_git(repo, "status", "--porcelain") == ""
    run("init")
    run("doc", "add", "docs/requirements.md")
    run("doc", "add", "docs/decisions.md", "--upstream", "docs/requirements.md")
    run("baseline", "set", commits["d2"])
    uid = run(
        "answer", "--origin", "承認", "--text", SAID, "--doc", "docs/decisions.md",
        "--source", "docs/decisions.md", "--said-at", BETWEEN,
    )
    assert uid in run("check")
    assert "差分" in run("show", uid)
    assert uid in run("tree", uid)
    assert "docs/decisions.md" in run("docs")
    with open_provenance(store, repo) as prov:
        document = prov.document_node("docs/requirements.md").uid
    assert document in run("tree", document)

    assert (store / "config.yml").is_file() and (store / "log").is_dir()
    assert run_git(repo, "status", "--porcelain") == ""
    assert not (repo / "provenance").exists()
