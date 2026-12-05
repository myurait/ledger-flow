import pytest

from ledger_flow import journal
from ledger_flow.provenance import open_provenance
from sample import UTTERANCE_DOC
from test_marks import snapshot

REF = UTTERANCE_DOC


def discard(sample, *uids, replaced_by=None):
    args = ["discard", *uids, "--text", "破棄してよい", "--source", UTTERANCE_DOC]
    if replaced_by:
        args += ["--replaced-by", replaced_by]
    return sample.ledger(*args)


def test_A4_5_discardはstateを破棄にして経緯のログにユーザーの発言の原文を足しノードのファイルを残す(sample):
    u = sample.uids
    assert discard(sample, u["q5"]) == u["q5"]

    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(u["q5"])
        assert node.state == "破棄"
        assert node.item.path
    assert (sample.store / "QA" / f"{u['q5']}.yml").is_file()
    row = [r for r in journal.read_all(sample.store) if r["op"] == "discard"][-1]
    assert (row["uid"], row["said"], row["ref"]) == (u["q5"], "破棄してよい", REF)
    assert (row["before"], row["after"]) == ({"state": "有効"}, {"state": "破棄"})


def test_A4_6_破棄したノードの下位は破棄を理由にした失効になり破棄したノード自身には印が立たない(sample):
    u = sample.uids
    discard(sample, u["q5"])
    marks, _ = sample.check()
    assert u["q5"] not in marks
    assert marks[u["a5"]]["reasons"] == [
        {
            "parent": u["q5"],
            "role": "対象",
            "cause": "破棄",
            "recorded_text": marks[u["a5"]]["reasons"][0]["recorded_text"],
            "current_text": marks[u["a5"]]["reasons"][0]["current_text"],
        }
    ]
    assert {u["a5"], u["br1_1"], u["plan"], u["approval"]} <= set(marks)
    assert marks[u["br1_1"]]["reasons"] == []


def test_A4_5_replaced_byは置き換え先を保存する(sample):
    u = sample.uids
    new = sample.ledger("answer", "--origin", "一次回答", "--text", "新しい回答")
    discard(sample, u["first"], replaced_by=new)
    with open_provenance(sample.store, sample.repo) as prov:
        assert prov.node(u["first"]).replaced_by == new
    row = [r for r in journal.read_all(sample.store) if r["op"] == "discard"][-1]
    assert row["after"] == {"state": "破棄", "replaced_by": new}


def test_A4_5_replaced_byの条件に合わない指定はどのノードも保存せずエラーになる(sample):
    u = sample.uids
    other = sample.ledger("answer", "--origin", "一次回答", "--text", "別の回答")
    gone = sample.ledger("answer", "--origin", "一次回答", "--text", "捨てる回答")
    discard(sample, gone)

    cases = {
        "置き換え先が破棄": ([u["q5"]], gone),
        "置き換え先が自身": ([u["q5"]], u["q5"]),
        "置き換え先が子孫": ([u["q5"]], u["a5"]),
        "破棄するノードが複数": ([u["q5"], other], u["plan"]),
        "置き換え先が存在しない": ([u["q5"]], "QA-zzzzzzzz"),
    }
    for name, (uids, target) in cases.items():
        before = snapshot(sample.store)
        error = sample.ledger_error(
            "discard", *uids, "--text", "破棄", "--source", UTTERANCE_DOC, "--replaced-by", target
        )
        assert error, name
        assert snapshot(sample.store) == before, name


def test_すでに破棄したノードと存在しないUIDの破棄はエラーになる(sample):
    u = sample.uids
    discard(sample, u["approval"])
    before = snapshot(sample.store)
    assert sample.ledger_error("discard", u["approval"], "--text", "破棄", "--source", UTTERANCE_DOC)
    assert sample.ledger_error("discard", u["plan"], "QA-zzzzzzzz", "--text", "破棄", "--source", UTTERANCE_DOC)
    assert snapshot(sample.store) == before


def test_A4_8_discardは発言の指定が足りないときエラーにする(sample):
    assert "--prompt" in sample.ledger_error("discard", sample.uids["q5"], "--text", "原文だけ")
