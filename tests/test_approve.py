import json

import pytest

from ledger_flow import journal
from ledger_flow.provenance import open_provenance
from sample import APPROVE_REF, APPROVE_TEXT, UTTERANCE_DOC
from test_marks import add_statement, rewrite_fr1, snapshot


def approve_rows(sample, uid):
    return [row for row in journal.read_all(sample.store) if row["op"] == "approve" and row["uid"] == uid]


def test_A2_3_approveは親の指定の承認を保存し経緯のログにユーザーの発言の原文を残す(sample):
    u = sample.uids
    uid = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", u["plan"], "--text", "次の計画")
    before = len(approve_rows(sample, uid))

    out = sample.ledger("approve", uid, "--text", "この親でよい", "--source", UTTERANCE_DOC)
    assert out == uid

    with open_provenance(sample.store, sample.repo) as prov:
        approved = prov.node(uid).parents_approved
        assert approved["ref"] == UTTERANCE_DOC
        assert approved["at"].endswith("Z")
        assert approved["fingerprint"] == prov.fingerprint(prov.node(uid))
        assert dict(prov.node(uid).links)[u["plan"]] == prov.fingerprint(prov.node(u["plan"]))
    rows = approve_rows(sample, uid)
    assert len(rows) == before + 1
    row = rows[-1]
    assert (row["said"], row["ref"]) == ("この親でよい", UTTERANCE_DOC)
    assert row["before"]["parents_approved"] == {}
    assert row["after"]["parents_approved"] == approved
    assert [(entry["uid"], entry["role"], entry["text"]) for entry in row["parents"]] == [(u["plan"], "前提", "キーの列を足すマイグレーションを作る。")]


def test_A2_3_1つの発言で複数のノードを承認しUIDを1行ずつ出力する(sample):
    u = sample.uids
    first = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", u["plan"], "--text", "計画の1")
    second = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", first, "--text", "計画の2")
    out = sample.ledger("approve", second, first, "--text", APPROVE_TEXT, "--source", UTTERANCE_DOC)
    assert out.splitlines() == [first, second]


def test_A2_3_approveのpromptは発言の置き場所から原文と出どころを取る(sample):
    u = sample.uids
    uid = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", u["plan"], "--text", "次の計画")
    inbox = sample.store / ".inbox"
    inbox.mkdir()
    (inbox / "s1.jsonl").write_text(
        json.dumps({"id": 1, "ts": "2026-01-01T00:00:00.000Z", "session_id": "s1", "text": "次の計画の親はそれでよい。"}) + "\n",
        encoding="utf-8",
    )
    sample.ledger("approve", uid, "--prompt", 1, "--session", "s1", "--text", "親はそれでよい")
    row = approve_rows(sample, uid)[-1]
    assert (row["said"], row["ref"]) == ("親はそれでよい", "セッション s1 発言 1")
    assert sample.ledger_error("approve", uid, "--prompt", 1, "--session", "s1", "--text", "原文に無い文")
    with open_provenance(sample.store, sample.repo) as prov:
        assert prov.node(uid).parents_approved["ref"] == "セッション s1 発言 1"


def test_A4_8_approveは発言の指定が足りないときエラーにする(sample):
    uid = sample.uids["q5"]
    assert "--prompt" in sample.ledger_error("approve", uid)
    assert "--prompt" in sample.ledger_error("approve", uid, "--text", "原文だけ")
    assert "--source" in sample.ledger_error("approve", uid, "--text", "原文だけ")


def test_A2_4_approveは条件に合わない指定をするとどのノードも保存せずエラーにする(sample):
    u = sample.uids
    discarded_parent = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", u["approval"], "--text", "破棄される親の下")
    sample.ledger("discard", u["approval"], "--text", "破棄", "--source", UTTERANCE_DOC)
    discarded = sample.ledger("answer", "--origin", "一次回答", "--text", "捨てる回答")
    sample.ledger("discard", discarded, "--text", "破棄", "--source", UTTERANCE_DOC)
    fresh = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", u["plan"], "--text", "承認前")

    cases = {
        "親を持たない": [u["first"]],
        "破棄のノード": [discarded],
        "存在しないUID": ["ST-zzzzzzzz"],
        "親に破棄のノードを持つ": [discarded_parent],
    }
    for name, uids in cases.items():
        before = snapshot(sample.store)
        error = sample.ledger_error("approve", fresh, *uids, "--text", APPROVE_TEXT, "--source", UTTERANCE_DOC)
        assert error, name
        assert snapshot(sample.store) == before, name


def test_A2_4_approveは親が失効しているノードをエラーにするが同じ操作で承認される親は認める(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    sample.ledger("import")
    marks, _ = sample.check()
    assert u["q5"] in marks

    before = snapshot(sample.store)
    error = sample.ledger_error("approve", u["a5"], "--text", APPROVE_TEXT, "--source", UTTERANCE_DOC)
    assert u["q5"] in error and "失効" in error
    assert snapshot(sample.store) == before

    assert sample.approve(u["a5"], u["q5"]) == [u["q5"], u["a5"]]
    marks, _ = sample.check()
    assert u["q5"] not in marks and u["a5"] not in marks


def test_A2_8_承認の後に本文を改めた記述は承認待ちに戻り下位の記述に本文の改定の失効が立つ(sample):
    u = sample.uids
    upper = add_statement(sample, u["fr1"], "承認する記述")
    lower = add_statement(sample, upper, "下位の記述")
    sample.approve(upper, lower)

    rules = sample.repo / "docs/rules.md"
    rules.write_text(rules.read_text(encoding="utf-8").replace("承認する記述", "改めた記述"), encoding="utf-8")
    sample.ledger("import")
    marks, reports = sample.check()
    assert upper in {r["uid"] for r in reports if r["kind"] == "親の指定の承認待ち"}
    assert marks[lower]["reasons"][0]["cause"] == "本文の改定"


def test_A4_8_approveとdiscardは原文が指定した文書にそのまま現れないとき何も保存せずエラーにする(sample, capsys):
    from ledger_flow.cli import main

    u = sample.uids
    outside = sample.repo.parent / "outside.md"
    outside.write_text("この親でよい\n", encoding="utf-8")
    location = ["--store", str(sample.store), "--repo", str(sample.repo)]
    cases = {
        "文書に原文が無い": ["--text", "文書に無い文", "--source", UTTERANCE_DOC],
        "文書が存在しない": ["--text", "この親でよい", "--source", "docs/missing.md"],
        "文書がリポジトリの外": ["--text", "この親でよい", "--source", str(outside)],
        "sourceもpromptも無い": ["--text", "この親でよい"],
        "verbatim-refは引数の誤り": ["--text", "この親でよい", "--verbatim-ref", UTTERANCE_DOC],
    }
    for command in ("approve", "discard"):
        for name, extra in cases.items():
            before = snapshot(sample.store)
            try:
                code = main([command, u["q5"], *extra, *location])
            except SystemExit as exit_:
                code = exit_.code
            capsys.readouterr()
            assert code not in (0, None), (command, name)
            assert snapshot(sample.store) == before, (command, name)


def test_A4_8_approveのsourceは原文が文書にそのまま現れるとき承認し経緯のログのrefに文書のパスを保存する(sample):
    u = sample.uids
    uid = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", u["plan"], "--text", "次の計画")

    assert sample.ledger("approve", uid, "--text", "親でよい", "--source", UTTERANCE_DOC) == uid

    row = approve_rows(sample, uid)[-1]
    assert (row["said"], row["ref"]) == ("親でよい", UTTERANCE_DOC)
    with open_provenance(sample.store, sample.repo) as prov:
        assert prov.node(uid).parents_approved["ref"] == UTTERANCE_DOC

    sample.ledger("discard", uid, "--text", "不要", "--source", UTTERANCE_DOC)
    discard_row = [r for r in journal.read_all(sample.store) if r["op"] == "discard"][-1]
    assert (discard_row["uid"], discard_row["said"], discard_row["ref"]) == (uid, "不要", UTTERANCE_DOC)
