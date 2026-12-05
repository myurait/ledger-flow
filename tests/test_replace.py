"""答え直し（ledger answer --replaces）。"""

from ledger_flow import journal
from ledger_flow.provenance import open_provenance
from sample import UTTERANCE_DOC
from test_marks import snapshot


def test_A4_9_answerのreplacesは旧い回答を破棄にして置き換え先を保存し経緯のログに旧い回答の破棄の行を足す(sample):
    u = sample.uids
    new = sample.ledger(
        "answer", "--origin", "承認", "--to", u["q5"], "--text", "B", "--source", UTTERANCE_DOC,
        "--doc", "docs/rules.md", "--replaces", u["a5"],
    )

    with open_provenance(sample.store, sample.repo) as prov:
        old = prov.node(u["a5"])
        assert (old.state, old.replaced_by) == ("破棄", new)
        assert prov.node(new).state == "有効"
        assert u["a5"] not in dict(prov.node(new).links)
    rows = [row for row in journal.read_all(sample.store) if row["op"] == "discard"]
    assert len(rows) == 1
    row = rows[0]
    assert row["uid"] == u["a5"]
    assert (row["said"], row["ref"]) == ("B", UTTERANCE_DOC)
    assert row["after"] == {"state": "破棄", "replaced_by": new}
    assert row["before"] == {"state": "有効"}
    assert journal.read_all(sample.store)[-2]["uid"] == new


def test_A4_9_答え直しは一次回答でも行え旧い回答の下位には破棄を理由にした失効が立つ(sample):
    u = sample.uids
    new = sample.ledger("answer", "--origin", "一次回答", "--text", "答え直し", "--source", UTTERANCE_DOC, "--replaces", u["first"])
    marks, _ = sample.check()
    assert marks[u["fr1"]]["reasons"][0]["parent"] == u["first"]
    assert marks[u["fr1"]]["reasons"][0]["cause"] == "破棄"
    assert new not in marks
    assert u["first"] not in marks


def test_A4_9_replacesを使えない場合はエラーで何も保存しない(sample):
    u = sample.uids
    done = sample.ledger(
        "answer", "--origin", "承認", "--to", u["q5"], "--text", "B", "--source", UTTERANCE_DOC, "--replaces", u["a5"]
    )
    gone = sample.ledger("answer", "--origin", "承認", "--to", u["q5"], "--text", "破棄する回答")
    sample.ledger("discard", gone, "--text", "破棄", "--source", UTTERANCE_DOC)
    before = snapshot(sample.store)

    def attempt(target, *extra):
        return sample.ledger_error(
            "answer", "--origin", "承認", "--to", u["q5"], "--text", "C", "--source", UTTERANCE_DOC, "--replaces", target, *extra
        )

    assert "破棄" in attempt(u["a5"])
    assert "破棄" in attempt(gone)
    assert "一次回答か承認" in attempt(u["q5"])
    assert "一次回答か承認" in attempt(u["br1_1"])
    assert "見つかりません" in attempt("QA-zzzzzzzz")
    assert "指定できません" in attempt(done, "--premise", done)
    assert "指定できません" in sample.ledger_error(
        "answer", "--origin", "承認", "--to", done, "--text", "C", "--source", UTTERANCE_DOC, "--replaces", done
    )
    assert snapshot(sample.store) == before


def test_A4_9_旧い回答の子孫を親にする答え直しはエラーで何も保存しない(sample):
    u = sample.uids
    before = snapshot(sample.store)
    message = sample.ledger_error(
        "answer", "--origin", "承認", "--to", u["plan"], "--text", "C", "--source", UTTERANCE_DOC, "--replaces", u["a5"]
    )
    assert "子孫" in message
    assert snapshot(sample.store) == before


def test_A4_8_answerのreplacesは発言の番号も原文の文書も無いとき何も保存せずエラーにする(sample):
    u = sample.uids
    before = snapshot(sample.store)
    for extra in ([], ["--verbatim-ref", UTTERANCE_DOC]):
        message = sample.ledger_error(
            "answer", "--origin", "承認", "--to", u["q5"], "--text", "B", "--replaces", u["a5"], *extra
        )
        assert "--prompt" in message and "--source" in message
        assert snapshot(sample.store) == before
    message = sample.ledger_error(
        "answer", "--origin", "承認", "--to", u["q5"], "--text", "文書に無い文", "--source", UTTERANCE_DOC, "--replaces", u["a5"]
    )
    assert "そのまま現れません" in message
    assert snapshot(sample.store) == before
    assert sample.ledger("answer", "--origin", "承認", "--to", u["q5"], "--text", "B", "--verbatim-ref", UTTERANCE_DOC)
