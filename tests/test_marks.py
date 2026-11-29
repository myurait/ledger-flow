import json

import pytest

from conftest import run_git, run_ledger
from ledger_flow.provenance import open_provenance
from sample import FR1_TEXT, UNCONFIRMED_ORGANIZE, Sample

NEW_FR1_TEXT = "検索の単位はタスクグループとする。"
REVISED = "親が改定された"
ANCESTOR = "祖先の印が解消されていない"


def check(sample):
    result = json.loads(sample.ledger("check", "--json"))
    reports = [report for report in result["reports"] if report["kind"] != UNCONFIRMED_ORGANIZE]
    return {mark["uid"]: mark for mark in result["marks"]}, reports


def rewrite_fr1(repo):
    requirements = repo / "docs/requirements.md"
    text = requirements.read_text(encoding="utf-8")
    assert FR1_TEXT in text
    requirements.write_text(text.replace(FR1_TEXT, NEW_FR1_TEXT), encoding="utf-8")


def revised_parents(mark):
    return {reason["parent"] for reason in mark["reasons"] if reason["kind"] == REVISED}


def ancestors(mark):
    return {reason["ancestor"] for reason in mark["reasons"] if reason["kind"] == ANCESTOR}


def test_上位が改定されていなければ印も報告も出ない(sample):
    marks, reports = check(sample)
    assert marks == {}
    assert reports == []


def test_A2_3_FR1を書き直すと回答に親が改定された印が立ち下流に祖先の印が立つ(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    sample.ledger("import")
    marks, reports = check(sample)

    assert reports == []
    assert set(marks) == {
        u["q5"], u["a5"], u["br1_1"], u["plan"], u["approval"], u["doc_rules"], u["doc_plan"],
    }

    answer = marks[u["a5"]]
    assert answer["kind"] == REVISED
    assert (answer["origin"], answer["unit"]) == ("承認", "記述")
    assert revised_parents(answer) == {u["fr1"], u["doc_requirements"]}
    fr1_reason = next(reason for reason in answer["reasons"] if reason["parent"] == u["fr1"])
    assert fr1_reason["role"] == "前提"
    assert fr1_reason["recorded_text"] == FR1_TEXT
    assert fr1_reason["current_text"] == NEW_FR1_TEXT

    for key in ("br1_1", "plan", "approval"):
        assert marks[u[key]]["kind"] == ANCESTOR, key
        assert u["a5"] in ancestors(marks[u[key]]), key
    assert revised_parents(marks[u["br1_1"]]) == set()

    for key in ("first", "fr1", "doc_requirements"):
        assert u[key] not in marks, key


def test_A2_3_印の理由は取得できる形で出力される(sample):
    rewrite_fr1(sample.repo)
    text = sample.ledger("check")
    assert "覆される可能性あり（親が改定された）" in text
    assert "覆される可能性あり（祖先の印が解消されていない）" in text
    assert FR1_TEXT in text
    assert NEW_FR1_TEXT in text


def test_A2_3_親が文書のノードのときの理由は文書のパスと記録した時点のコミットを出す(sample):
    u = sample.uids
    head = run_git(sample.repo, "rev-parse", "HEAD").strip()
    after_commit = sample.ledger("answer", "--origin", "一次回答", "--text", "コミットの後", "--doc", "docs/rules.md")
    rewrite_fr1(sample.repo)
    marks, _ = check(sample)

    for uid, commit in ((after_commit, head), (u["a5"], None)):
        reason = next(
            reason for reason in marks[uid]["reasons"]
            if reason["kind"] == REVISED and reason["parent"] == u["doc_requirements"]
        )
        assert reason == {
            "kind": REVISED,
            "parent": u["doc_requirements"],
            "role": "前提",
            "path": "docs/requirements.md",
            "recorded_commit": commit,
        }

    text = sample.ledger("check")
    assert f"親が改定された: {u['doc_requirements']}（前提）文書 docs/requirements.md（記録した時点のコミット {head[:7]}）" in text
    assert f"親が改定された: {u['doc_requirements']}（前提）文書 docs/requirements.md（記録した時点のコミットなし）" in text


def test_A2_4_記述の単位の前提を宣言していない回答にも上位の文書が変われば印が立つ(sample):
    u = sample.uids
    undeclared = sample.ledger("answer", "--origin", "一次回答", "--text", "前提の宣言なし", "--doc", "docs/rules.md")
    requirements = sample.repo / "docs/requirements.md"
    requirements.write_text(requirements.read_text(encoding="utf-8") + "\n- 追加の要件。\n", encoding="utf-8")

    marks, _ = check(sample)
    assert marks[undeclared]["kind"] == REVISED
    assert revised_parents(marks[undeclared]) == {u["doc_requirements"]}
    assert revised_parents(marks[u["a5"]]) == {u["doc_requirements"]}
    assert u["fr1"] not in marks


def test_A2_5_置き換え済みのノードには印が立たずその子には印が立つ(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    sample.replace(u["a5"])

    marks, _ = check(sample)
    assert u["a5"] not in marks
    assert u["q5"] in marks
    assert marks[u["br1_1"]]["kind"] == REVISED
    reason = marks[u["br1_1"]]["reasons"][0]
    assert (reason["parent"], reason["role"]) == (u["a5"], "前提")
    assert u["br1_1"] in ancestors(marks[u["plan"]])


@pytest.mark.parametrize("state", ["置き換え済み", "取り下げ"])
def test_A2_5_状態だけが変わっても子の親が改定された印になる(sample, state):
    u = sample.uids
    if state == "取り下げ":
        approval = sample.withdraw(u["a5"])
    else:
        approval = sample.replace(u["a5"])

    marks, _ = check(sample)
    assert approval not in marks
    assert set(marks) == {u["br1_1"], u["plan"], u["approval"], u["doc_rules"], u["doc_plan"]}
    assert marks[u["br1_1"]]["kind"] == REVISED
    assert revised_parents(marks[u["br1_1"]]) == {u["a5"]}
    assert marks[u["plan"]]["kind"] == ANCESTOR
    assert ancestors(marks[u["plan"]]) == {u["br1_1"]}


def test_A2_5_取り下げたノードは印の計算で子へ印を伝えない(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    sample.withdraw(u["br1_1"])
    marks, _ = check(sample)
    assert u["br1_1"] not in marks
    assert revised_parents(marks[u["plan"]]) == {u["br1_1"]}
    assert ancestors(marks[u["plan"]]) == set()


def snapshot(directory):
    return {
        str(path.relative_to(directory)): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


@pytest.mark.parametrize("edited", [False, True])
def test_A2_6_検査の前後でprovenanceのファイルとgitの状態が変わらない(sample, edited):
    if edited:
        rewrite_fr1(sample.repo)
    files_before = snapshot(sample.store)
    status_before = run_git(sample.repo, "status", "--porcelain")
    assert (status_before == "") is (not edited)

    sample.ledger("check")
    sample.ledger("check", "--json")

    assert snapshot(sample.store) == files_before
    assert run_git(sample.repo, "status", "--porcelain") == status_before


def test_A2_7_2つのクローンで取り込んでも衝突せず取り込み後の検査で回答に印が立つ(sample, tmp_path):
    u = sample.uids
    branch = run_git(sample.repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    clone_a, clone_b = tmp_path / "clone-a", tmp_path / "clone-b"
    run_git(tmp_path, "clone", "-q", str(sample.repo), str(clone_a))
    run_git(tmp_path, "clone", "-q", str(sample.repo), str(clone_b))

    rewrite_fr1(clone_a)
    Sample(clone_a, u).ledger("import")
    side_a = Sample(clone_a, u).ledger(
        "answer", "--origin", "一次回答", "--text", "A側の別の回答", "--doc", "docs/plan.md"
    )
    run_git(clone_a, "add", "-A")
    run_git(clone_a, "commit", "-q", "-m", "FR1を書き直す")

    side_b = Sample(clone_b, u).ledger(
        "answer", "--origin", "一次回答", "--text", "FR1を前提にした回答", "--premise", u["fr1"],
        "--doc", "docs/rules.md",
    )
    run_git(clone_b, "add", "-A")
    run_git(clone_b, "commit", "-q", "-m", "FR1を前提にした回答を記録する")

    run_git(clone_b, "pull", "--no-rebase", "--no-edit", str(clone_a), branch)
    assert run_git(clone_b, "ls-files", "--unmerged") == ""
    assert run_git(clone_b, "status", "--porcelain") == ""

    merged = Sample(clone_b, u)
    assert (merged.store / "QA" / f"{side_a}.yml").is_file()
    assert (merged.store / "QA" / f"{side_b}.yml").is_file()
    logs = sorted(path.name for path in (merged.store / "log").glob("*.jsonl"))
    assert len(logs) == 3

    marks, reports = check(merged)
    assert reports == []
    mark = marks[side_b]
    assert mark["kind"] == REVISED
    reason = next(reason for reason in mark["reasons"] if reason["parent"] == u["fr1"])
    assert reason["recorded_text"] == FR1_TEXT
    assert reason["current_text"] == NEW_FR1_TEXT
    assert marks[u["a5"]]["kind"] == REVISED


def test_A2_8_出所の形の不備を検査が報告する(sample):
    u = sample.uids
    with open_provenance(sample.store, sample.repo) as prov:
        make = lambda prefix, **kwargs: prov.create_node(  # noqa: E731
            prefix, unit="記述", op="answer", path="docs/rules.md", **{"parents": [], **kwargs}
        ).uid
        no_target = make("QA", text="対象なし", origin="承認")
        premise_only = make("QA", text="前提だけ", origin="承認", parents=[(u["fr1"], "前提")])
        orphan = make("ST", text="親なし", origin="整理")
        unknown = make("QA", text="出所不明", origin="推測")
        blank = make("ST", text="出所なし", origin="")
        baseline = make("ST", text="導入前の記述", origin="", baseline=True)
        fine = make("ST", text="親のある整理", origin="整理", parents=[(u["fr1"], "前提")])

    _, reports = check(sample)
    by_uid = {}
    for report in reports:
        by_uid.setdefault(report["uid"], []).append(report["kind"])
        assert set(report) == {"kind", "uid", "detail"}
        assert report["detail"]

    assert by_uid == {
        no_target: ["承認が対象を持たない"],
        premise_only: ["承認が対象を持たない"],
        orphan: ["整理が親を持たない"],
        unknown: ["出所が不正"],
        blank: ["出所が不正"],
    }
    assert baseline not in by_uid
    assert fine not in by_uid
    assert u["doc_rules"] not in by_uid


def test_印や報告があっても終了コードは0で出力は日本語になる(sample):
    rewrite_fr1(sample.repo)
    with open_provenance(sample.store, sample.repo) as prov:
        prov.create_node("QA", text="対象なし", origin="承認", unit="記述", parents=[], op="answer")
    result = run_ledger("check", "--store", str(sample.store), "--repo", str(sample.repo))
    assert result.returncode == 0, result.stderr
    assert "覆される可能性あり" in result.stdout
    assert "報告（承認が対象を持たない）" in result.stdout

    as_json = run_ledger("check", "--json", "--store", str(sample.store), "--repo", str(sample.repo))
    assert as_json.returncode == 0
    data = json.loads(as_json.stdout)
    assert set(data) == {"marks", "reports"}
    assert all(set(mark) == {"uid", "origin", "unit", "kind", "reasons"} for mark in data["marks"])
