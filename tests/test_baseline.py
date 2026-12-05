"""導入前の記録からの取り込み（導入の時点・導入前の記述の adopt・導入前の回答と承認）の試験。日付の違うコミットの履歴を持つリポジトリを作って確認する。"""

import json
import time
from dataclasses import dataclass

import pytest

from conftest import commit_at, run_git
from ledger_flow.errors import LedgerError
from ledger_flow.history import parse_said_at
from ledger_flow.provenance import open_provenance
from sample import APPROVE_TEXT, UTTERANCE_DOC, Sample, ledger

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
    (repo / UTTERANCE_DOC).write_text(f"# 発言の記録\n\n- {APPROVE_TEXT}\n", encoding="utf-8")
    sample = Sample(repo, {})
    ledger("init", "--store", sample.store, "--repo", repo)
    sample.ledger("doc", "add", "docs/requirements.md")
    sample.ledger("doc", "add", "docs/decisions.md")
    return History(sample, commits)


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


def test_A6_3_said_atは発言の時点とbaselineを保存するだけで親を自動では結ばない(history):
    uid = history.answer(BETWEEN)
    node = history.node(uid)

    assert node["baseline"] is True
    assert node["said_at"] == "2026-02-15T12:00:00Z"
    assert node["verbatim_ref"] == "docs/decisions.md"
    assert node["links"] == {} and node["roles"] == {}
    assert history.journal_parents(uid) == {}


def test_A6_3_said_atを付けた回答の親は指定したノードだけで承認待ちから始まる(history):
    first = history.answer(BETWEEN)
    second = history.answer(LATER, SAID_2, "一次回答", "--premise", first)
    assert history.node(second)["roles"] == {first: "前提"}
    assert history.node(second)["baseline"] is True
    pending = {r["uid"] for r in reports_of(history.sample, "親の指定の承認待ち")}
    assert pending == {second}
    history.sample.approve(second)
    assert reports_of(history.sample, "親の指定の承認待ち") == []


def test_A6_3_発言の原文の文書は現在の内容にそのまま現れリポジトリの中のファイルに限る(history):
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


def test_A6_3_日付だけの発言の時点はその日の終わりになり日時はUTCに直す(monkeypatch):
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
    run("doc", "add", "docs/decisions.md")
    run("baseline", "set", commits["d2"])
    uid = run(
        "answer", "--origin", "承認", "--text", SAID, "--doc", "docs/decisions.md",
        "--source", "docs/decisions.md", "--said-at", BETWEEN,
    )
    assert uid in run("check")
    assert uid in run("tree", uid)
    assert "docs/decisions.md" in run("docs")

    assert (store / "config.yml").is_file() and (store / "log").is_dir()
    assert run_git(repo, "status", "--porcelain") == ""
    assert not (repo / "provenance").exists()


def adopt_history(history, commit="d2"):
    history.sample.ledger("baseline", "set", history.commits[commit])
    return history.sample


def test_A6_2_adoptは導入前の記述だけをノードにして文書の記述にタグを付ける(history):
    sample = adopt_history(history)
    uids = sample.ledger("adopt", "docs/requirements.md").split()
    assert len(uids) == 1

    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(uids[0])
        assert (node.origin, node.baseline, node.links, node.state) == ("", True, [], "有効")
        assert node.text == "検索結果は新しい順に出す。"
        assert (node.path, node.tag) == ("docs/requirements.md", f"[{uids[0]}]")
    lines = (sample.repo / "docs/requirements.md").read_text(encoding="utf-8").splitlines()
    assert f"- 検索結果は新しい順に出す。 [{uids[0]}]" in lines
    assert "- 検索結果は100件までにする。" in lines

    documents = {entry["path"]: entry for entry in json.loads(sample.ledger("docs", "--json"))["documents"]}
    assert documents["docs/requirements.md"]["baseline_statements"] == 0
    kinds = {report["kind"] for report in sample.check()[1] if report["uid"] == uids[0]}
    assert kinds == set()


def test_A6_2_adoptのtextは指定した導入前の記述だけをノードにする(history):
    sample = adopt_history(history)
    uid = sample.ledger("adopt", "docs/decisions.md", "--text", "オーナー: 検索の単位はタスクでよい。")
    assert uid.startswith("ST-")
    documents = {entry["path"]: entry for entry in json.loads(sample.ledger("docs", "--json"))["documents"]}
    assert documents["docs/decisions.md"]["baseline_statements"] == 1


def test_A6_2_adoptはbaseline_commitが無いときと導入前の記述でないtextのときエラーで何も保存しない(history):
    sample = history.sample
    docs_before = (sample.repo / "docs/requirements.md").read_bytes()
    assert "導入の時点のコミット" in sample.ledger_error("adopt", "docs/requirements.md")

    adopt_history(history)
    assert "導入前の記述ではありません" in sample.ledger_error(
        "adopt", "docs/requirements.md", "--text", "検索結果は100件までにする。"
    )
    assert "導入前の記述ではありません" in sample.ledger_error("adopt", "docs/requirements.md", "--text", "文書に無い文")
    assert (sample.repo / "docs/requirements.md").read_bytes() == docs_before
    config = (sample.store / "config.yml").read_text(encoding="utf-8")
    with open_provenance(sample.store, sample.repo) as prov:
        assert prov.nodes() == {}
    assert history.commits["d2"] in config


def test_A4_3_adoptしたノードの記述を文書で改めて取り込むとユーザーへの提案が要る仕様に出る(history):
    sample = adopt_history(history)
    uid = sample.ledger("adopt", "docs/requirements.md")
    assert reports_of(sample, "ユーザーへの提案が要る仕様") == []

    path = sample.repo / "docs/requirements.md"
    path.write_text(path.read_text(encoding="utf-8").replace("新しい順に出す。", "古い順に出す。"), encoding="utf-8")
    assert "本文を文書に合わせて保存しました" in sample.ledger("import")
    found = reports_of(sample, "ユーザーへの提案が要る仕様")
    assert [(report["uid"], report["detail"]) for report in found] == [(uid, "検索結果は古い順に出す。")]
    docs = json.loads(sample.ledger("docs", "--json"))["documents"]
    assert {entry["path"]: entry["needs_proposal"] for entry in docs}["docs/requirements.md"] == 1

    approval = sample.ledger("answer", "--origin", "承認", "--to", uid, "--text", "古い順でよい")
    sample.approve(approval)
    assert reports_of(sample, "ユーザーへの提案が要る仕様") == []
