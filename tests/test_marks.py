import json

import pytest

from conftest import run_git, run_ledger
from ledger_flow.provenance import open_provenance
from sample import FR1_TEXT, Sample, tag_statement

NEW_FR1_TEXT = "検索の単位はタスクグループとする。"


def rewrite_fr1(repo):
    requirements = repo / "docs/requirements.md"
    text = requirements.read_text(encoding="utf-8")
    assert FR1_TEXT in text
    requirements.write_text(text.replace(FR1_TEXT, NEW_FR1_TEXT), encoding="utf-8")


def add_statement(sample, parent, text, doc="docs/rules.md"):
    """文書に記述を足し、親を指定して登録してタグを付ける。親の指定はまだ承認しない。"""
    path = sample.repo / doc
    path.write_text(path.read_text(encoding="utf-8") + f"\n- {text}\n", encoding="utf-8")
    uid = sample.ledger("register", "--doc", doc, "--origin", "整理", "--parent", parent, "--text", text)
    tag_statement(path, text, uid)
    return uid


def parents_of(mark):
    return {reason["parent"] for reason in mark["reasons"]}


def pending_uids(reports):
    return {report["uid"] for report in reports if report["kind"] == "親の指定の承認待ち"}


def test_上位が改定されていなければ印も報告も出ない(sample):
    marks, reports = sample.check()
    assert marks == {}
    assert reports == []


def test_A2_3_記録の直後の親を持つノードは親の指定の承認待ちとして検査に出て_approveの後に出なくなる(sample):
    u = sample.uids
    uid = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", u["plan"], "--text", "次の計画")

    marks, reports = sample.check()
    assert marks == {}
    pending = [report for report in reports if report["kind"] == "親の指定の承認待ち"]
    assert [report["uid"] for report in pending] == [uid]
    assert pending[0]["detail"] == f"{u['plan']}（前提）"

    assert sample.approve(uid) == [uid]
    assert sample.check() == ({}, [])
    with open_provenance(sample.store, sample.repo) as prov:
        approved = prov.node(uid).parents_approved
        assert set(approved) == {"ref", "at", "fingerprint"}
        assert approved["fingerprint"] == prov.fingerprint(prov.node(uid))


def test_A2_7_一度も承認されていないノードは親が改定されても失効にならず下位へ失効を伝えない(sample):
    u = sample.uids
    unapproved = add_statement(sample, u["fr1"], "承認前の記述")
    below = add_statement(sample, unapproved, "承認前の記述の下位")
    sample.approve(below)

    rewrite_fr1(sample.repo)
    sample.ledger("import")
    marks, reports = sample.check()

    assert u["q5"] in marks
    assert unapproved not in marks
    assert below not in marks
    assert unapproved in pending_uids(reports)


def test_A2_5_承認済みのノードは親の本文が改定されると本文の改定で失効になり下位は理由の無い失効になる(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    sample.ledger("import")
    marks, reports = sample.check()

    assert set(marks) == {u["q5"], u["a5"], u["br1_1"], u["plan"], u["approval"]}
    assert pending_uids(reports) == {u["fr1"]}
    for key in ("first", "fr1"):
        assert u[key] not in marks

    direct = marks[u["q5"]]
    assert (direct["origin"], set(direct)) == ("補完", {"uid", "origin", "reasons"})
    assert direct["reasons"] == [
        {
            "parent": u["fr1"],
            "role": "前提",
            "cause": "本文の改定",
            "recorded_text": FR1_TEXT,
            "current_text": NEW_FR1_TEXT,
        }
    ]
    assert parents_of(marks[u["a5"]]) == {u["fr1"]}
    for key in ("br1_1", "plan", "approval"):
        assert marks[u[key]]["reasons"] == [], key


def test_A2_8_失効したノードの本文を文書で改めて取り込んでも失効は消えず承認待ちにも出て_approveの後に両方消える(sample):
    u = sample.uids
    statement = add_statement(sample, u["fr1"], "改める前の記述")
    sample.approve(statement)
    rewrite_fr1(sample.repo)
    sample.ledger("import")
    marks, reports = sample.check()
    assert marks[statement]["reasons"][0]["cause"] == "本文の改定"
    assert statement not in pending_uids(reports)

    rules = sample.repo / "docs/rules.md"
    rules.write_text(rules.read_text(encoding="utf-8").replace("改める前の記述", "改めた後の記述"), encoding="utf-8")
    assert "本文を文書に合わせて保存しました" in sample.ledger("import")
    marks, reports = sample.check()
    assert statement in marks
    assert statement in pending_uids(reports)

    sample.approve(statement)
    marks, reports = sample.check()
    assert statement not in marks
    assert statement not in pending_uids(reports)


@pytest.fixture
def chain(sample):
    """fr1 の下に、承認済みの記述 upper と、その下位の承認済みの記述 lower があり、fr1 が書き直された状態。"""
    upper = add_statement(sample, sample.uids["fr1"], "上位の記述")
    lower = add_statement(sample, upper, "下位の記述")
    sample.approve(upper, lower)
    assert sample.check() == ({}, [])
    rewrite_fr1(sample.repo)
    sample.ledger("import")
    marks, _ = sample.check()
    assert marks[upper]["reasons"] and marks[lower]["reasons"] == []
    return upper, lower


def test_A4_7_上位のノードをapproveで再有効化しても下位は失効のままで理由は親の指定の承認し直しになり下位もapproveすると消える(sample, chain):
    upper, lower = chain
    sample.approve(upper)
    marks, _ = sample.check()
    assert upper not in marks
    assert marks[lower]["reasons"] == [
        {
            "parent": upper,
            "role": "前提",
            "cause": "親の指定の承認し直し",
            "recorded_text": "上位の記述",
            "current_text": "上位の記述",
        }
    ]

    sample.approve(lower)
    assert sample.check()[0].keys().isdisjoint({upper, lower})


def test_A4_7_上位と下位を1回のapproveに指定すると上位から順に処理されて両方の失効が消える(sample, chain):
    upper, lower = chain
    assert sample.approve(lower, upper) == [upper, lower]
    marks, reports = sample.check()
    assert upper not in marks and lower not in marks
    assert pending_uids(reports) <= {sample.uids["fr1"]}


def test_A4_6_親が破棄されると破棄を理由にした失効になる(sample):
    u = sample.uids
    sample.ledger("discard", u["q5"], "--text", "破棄してよい", "--verbatim-ref", "試験の発言")
    marks, _ = sample.check()
    assert u["q5"] not in marks
    assert marks[u["a5"]]["reasons"][0]["parent"] == u["q5"]
    assert marks[u["a5"]]["reasons"][0]["cause"] == "破棄"
    assert marks[u["br1_1"]]["reasons"] == []


@pytest.mark.parametrize("edited", [False, True])
def test_A2_9_検査の前後でprovenanceのファイルとgitの状態が変わらない(sample, edited):
    if edited:
        rewrite_fr1(sample.repo)
    files_before = snapshot(sample.store)
    status_before = run_git(sample.repo, "status", "--porcelain")
    assert (status_before == "") is (not edited)

    sample.ledger("check")
    sample.ledger("check", "--json")

    assert snapshot(sample.store) == files_before
    assert run_git(sample.repo, "status", "--porcelain") == status_before


def snapshot(directory):
    return {
        str(path.relative_to(directory)): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def test_A2_10_2つのクローンで取り込んでも衝突せず取り込み後の検査で回答に印が立つ(sample, tmp_path):
    u = sample.uids
    branch = run_git(sample.repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    clone_a, clone_b = tmp_path / "clone-a", tmp_path / "clone-b"
    run_git(tmp_path, "clone", "-q", str(sample.repo), str(clone_a))
    run_git(tmp_path, "clone", "-q", str(sample.repo), str(clone_b))

    rewrite_fr1(clone_a)
    Sample(clone_a, u).ledger("import")
    side_a = Sample(clone_a, u).ledger(
        "answer", "--origin", "一次回答", "--text", "A側の別の回答", "--doc", "docs/plan.md",
        "--verbatim-ref", "audit/test.md#1",
    )
    run_git(clone_a, "add", "-A")
    run_git(clone_a, "commit", "-q", "-m", "FR1を書き直す")

    side_b = Sample(clone_b, u).ledger(
        "answer", "--origin", "一次回答", "--text", "FR1を前提にした回答", "--premise", u["fr1"],
        "--doc", "docs/rules.md", "--verbatim-ref", "audit/test.md#2",
    )
    Sample(clone_b, u).approve(side_b)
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

    marks, reports = merged.check()
    assert [report for report in reports if report["kind"] != "親の指定の承認待ち"] == []
    reason = marks[side_b]["reasons"][0]
    assert (reason["parent"], reason["cause"]) == (u["fr1"], "本文の改定")
    assert reason["recorded_text"] == FR1_TEXT
    assert reason["current_text"] == NEW_FR1_TEXT
    assert marks[u["a5"]]["reasons"]


def test_A2_11_出所の形の不備を検査が報告する(sample):
    u = sample.uids
    with open_provenance(sample.store, sample.repo) as prov:
        make = lambda prefix, **kwargs: prov.create_node(  # noqa: E731
            prefix, op="answer", path="docs/rules.md", **{"parents": [], **kwargs}
        ).uid
        no_target = make("QA", text="対象なし", origin="承認")
        premise_only = make("QA", text="前提だけ", origin="承認", parents=[(u["fr1"], "前提")])
        orphan = make("ST", text="親なし", origin="整理")
        unknown = make("QA", text="出所不明", origin="推測")
        blank = make("ST", text="出所なし", origin="")
        baseline = make("ST", text="導入前の記述", origin="", baseline=True)

    _, reports = sample.check()
    by_uid = {}
    for report in reports:
        if report["kind"] in ("親の指定の承認待ち",):
            continue
        by_uid.setdefault(report["uid"], []).append(report["kind"])
        assert set(report) == {"kind", "uid", "detail"}
        assert report["detail"]

    assert by_uid == {
        no_target: ["承認が対象を持たない", "原文の出どころが無い"],
        premise_only: ["承認が対象を持たない", "原文の出どころが無い"],
        orphan: ["整理が親を持たない"],
        unknown: ["出所が不正"],
        blank: ["出所が不正"],
    }
    assert baseline not in by_uid


def test_A2_11_原文の出どころが無い一次回答と承認を検査が報告し破棄したノードには出さない(sample):
    kind = "原文の出どころが無い"

    def missing():
        return sorted(report["uid"] for report in sample.check()[1] if report["kind"] == kind)

    assert missing() == []
    u = sample.uids
    bare_answer = sample.ledger("answer", "--origin", "一次回答", "--text", "原文だけの回答", "--doc", "docs/rules.md")
    bare_approval = sample.ledger(
        "answer", "--origin", "承認", "--to", u["q5"], "--text", "原文だけの承認", "--doc", "docs/rules.md"
    )
    kept_answer = sample.ledger(
        "answer", "--origin", "一次回答", "--text", "出どころ付きの回答", "--doc", "docs/rules.md",
        "--verbatim-ref", "audit/test.md#4",
    )
    kept_approval = sample.ledger(
        "answer", "--origin", "承認", "--to", u["q5"], "--text", "出どころ付きの承認", "--doc", "docs/rules.md",
        "--verbatim-ref", "audit/test.md#5",
    )
    assert missing() == sorted([bare_answer, bare_approval])
    assert kept_answer not in missing() and kept_approval not in missing()

    sample.ledger("discard", bare_answer, "--text", "破棄", "--verbatim-ref", "audit/test.md#6")
    assert missing() == [bare_approval]
    sample.ledger("discard", bare_approval, "--text", "破棄", "--verbatim-ref", "audit/test.md#7")
    assert missing() == []


def test_印や報告があっても終了コードは0で出力は日本語になる(sample):
    rewrite_fr1(sample.repo)
    sample.ledger("import")
    with open_provenance(sample.store, sample.repo) as prov:
        prov.create_node("QA", text="対象なし", origin="承認", parents=[], op="answer")
    result = run_ledger("check", "--store", str(sample.store), "--repo", str(sample.repo))
    assert result.returncode == 0, result.stderr
    assert "失効" in result.stdout
    assert "理由: 本文の改定" in result.stdout
    assert "報告（承認が対象を持たない）" in result.stdout
    assert "報告（親の指定の承認待ち）" in result.stdout

    as_json = run_ledger("check", "--json", "--store", str(sample.store), "--repo", str(sample.repo))
    assert as_json.returncode == 0
    data = json.loads(as_json.stdout)
    assert set(data) == {"marks", "reports"}
    assert all(set(mark) == {"uid", "origin", "reasons"} for mark in data["marks"])


def test_A2_6_同じ文書の親子の関係が無い別の記述を書き直しても元のノードにも下位にも失効が立たない(sample):
    u = sample.uids
    kept = add_statement(sample, u["fr1"], "書き直さない記述")
    kept_below = add_statement(sample, kept, "書き直さない記述の下位")
    other = add_statement(sample, u["fr1"], "書き直す別の記述")
    sample.approve(kept, kept_below, other)
    assert sample.check() == ({}, [])

    rules = sample.repo / "docs/rules.md"
    rules.write_text(rules.read_text(encoding="utf-8").replace("書き直す別の記述", "書き直した別の記述"), encoding="utf-8")
    assert "本文を文書に合わせて保存しました" in sample.ledger("import")
    marks, reports = sample.check()

    assert other in pending_uids(reports)
    assert kept not in marks and kept_below not in marks
    assert marks == {}


def link_fingerprints(sample, uid):
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(uid)
        stored = dict(node.links)
        current = {parent: prov.fingerprint(prov.node(parent)) for parent in stored}
    return stored, current


@pytest.mark.parametrize("kind", ["補完の記述", "一次回答", "承認"])
def test_A4_7_出所が整理でないノードの失効はapproveで消えリンクのフィンガープリントが親の現在の値になる(sample, kind):
    u = sample.uids
    if kind == "補完の記述":
        rules = sample.repo / "docs/rules.md"
        rules.write_text(rules.read_text(encoding="utf-8") + "\n- 補完の記述\n", encoding="utf-8")
        uid = sample.ledger("register", "--doc", "docs/rules.md", "--origin", "補完", "--parent", u["fr1"], "--text", "補完の記述")
        tag_statement(rules, "補完の記述", uid)
        origin = "補完"
    elif kind == "一次回答":
        uid = sample.ledger("answer", "--origin", "一次回答", "--text", "FR1を前提にした回答", "--premise", u["fr1"], "--doc", "docs/rules.md")
        origin = "一次回答"
    else:
        uid = sample.ledger(
            "answer", "--origin", "承認", "--to", u["first"], "--premise", u["fr1"], "--doc", "docs/rules.md", "--text", "承認します",
        )
        origin = "承認"
    sample.approve(uid)
    assert sample.origin_of(uid) == origin
    marks, reports = sample.check()
    assert marks == {} and uid not in pending_uids(reports)

    rewrite_fr1(sample.repo)
    sample.ledger("import")
    marks, _ = sample.check()
    assert marks[uid]["reasons"][0]["parent"] == u["fr1"]
    stored, current = link_fingerprints(sample, uid)
    assert stored[u["fr1"]] != current[u["fr1"]]

    sample.approve(uid)
    marks, _ = sample.check()
    assert uid not in marks
    stored, current = link_fingerprints(sample, uid)
    assert stored == current
    assert all(stored.values())
