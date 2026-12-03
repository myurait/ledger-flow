"""答え直し（ledger answer --replaces）と、付け替えを伴う承認での維持（13_コマンドとファイルの形.md の 7 章）。"""

from sample import BR_TEXT, FR1_TEXT
from test_resolve import DOWNSTREAM, NEW_BR_TEXT, NEW_FR1_TEXT, REVISED, kinds_of, last_row, node_of, rewrite, snapshot
from test_resolve import keep_q5


def swapped_approval(sample):
    """first を対象に、a5 を前提にした承認を作る。a5 を置き換えると、この承認の親が置き換えられる。"""
    u = sample.uids
    return sample.ledger("answer", "--origin", "承認", "--to", u["first"], "--premise", u["a5"], "--text", "確認した")


def test_付け替えた後の親を前提にした新しい承認で維持できる(sample):
    u = sample.uids
    child = swapped_approval(sample)
    new = sample.replace(u["a5"])
    marks, _ = sample.check()
    assert kinds_of(marks)[child] == REVISED

    approval = sample.ledger("answer", "--origin", "承認", "--to", child, "--premise", new, "--text", "置き換え先で維持してよい")
    message = sample.ledger("resolve", child, "--keep", "--by", approval, "--replace-parent", u["a5"], new)
    assert "解消しました" in message

    marks, reports = sample.check()
    assert child not in marks and approval not in marks
    assert [r for r in reports if r["uid"] != u["q5"]] == []
    moved = node_of(sample, child)
    assert moved["roles"] == {u["first"]: "対象", new: "前提"}
    assert moved["links"] == moved["fingerprints"]
    assert node_of(sample, approval)["basis_for"] == [child]
    assert last_row(sample, child)["basis"] == approval


def test_付け替えた後の親を前提に持たない承認ではエラーで何も保存しない(sample):
    u = sample.uids
    child = swapped_approval(sample)
    new = sample.replace(u["a5"])
    no_premise = sample.ledger("answer", "--origin", "承認", "--to", child, "--text", "前提なし")
    old_premise = sample.ledger("answer", "--origin", "承認", "--to", child, "--premise", u["a5"], "--text", "旧い親が前提")
    before = snapshot(sample.store)
    for approval in (no_premise, old_premise):
        message = sample.ledger_error("resolve", child, "--keep", "--by", approval, "--replace-parent", u["a5"], new)
        assert "前提に持っていません" in message and new in message
    assert snapshot(sample.store) == before


def test_付け替えなしでは置き換え済みの旧い親を前提にした承認が要る(sample):
    u = sample.uids
    child = swapped_approval(sample)
    new = sample.replace(u["a5"])
    approval = sample.ledger("answer", "--origin", "承認", "--to", child, "--premise", new, "--text", "維持")
    before = snapshot(sample.store)
    message = sample.ledger_error("resolve", child, "--keep", "--by", approval)
    assert u["a5"] in message
    assert snapshot(sample.store) == before


def test_答え直しは新しい回答の記録と旧い回答の置き換えを1つの操作で行う(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    keep_q5(sample)

    new = sample.ledger(
        "answer", "--origin", "承認", "--to", u["q5"], "--doc", "docs/rules.md", "--replaces", u["a5"], "--text", "B",
    )
    old = node_of(sample, u["a5"])
    assert (old["state"], old["replaced_by"]) == ("置き換え済み", new)
    created = node_of(sample, new)
    assert created["state"] == "有効"
    assert created["roles"] == {u["q5"]: "対象", u["doc_requirements"]: "前提"}
    assert u["a5"] not in created["links"]

    rows = [row for row in last_rows(sample, new, u["a5"])]
    answer_row, resolve_row = rows
    assert (answer_row["op"], answer_row["uid"]) == ("answer", new)
    assert resolve_row["op"] == "resolve" and resolve_row["uid"] == u["a5"]
    assert resolve_row["basis"] == new
    assert (resolve_row["before"]["state"], resolve_row["after"]["state"]) == ("有効", "置き換え済み")
    assert resolve_row["after"]["replaced_by"] == new
    _, reports = sample.check()
    assert reports == []


def last_rows(sample, new, old):
    from ledger_flow import journal

    rows = journal.read_all(sample.store)
    return [next(r for r in reversed(rows) if r["uid"] == new), next(r for r in reversed(rows) if r["uid"] == old)]


def test_答え直しは一次回答でも行え同じ文書のそれまでの回答を前提に結ぶ(sample):
    u = sample.uids
    older = sample.ledger("answer", "--origin", "一次回答", "--doc", "docs/requirements.md", "--text", "後の回答")
    new = sample.ledger(
        "answer", "--origin", "一次回答", "--doc", "docs/requirements.md", "--replaces", older, "--text", "答え直し",
    )
    created = node_of(sample, new)
    assert created["roles"] == {u["first"]: "前提"}
    assert older not in created["links"]
    assert node_of(sample, older)["replaced_by"] == new
    assert node_of(sample, older)["state"] == "置き換え済み"


def test_答え直しは旧い回答の子孫を既定の前提に結ばない(sample):
    u = sample.uids
    later = sample.ledger("answer", "--origin", "一次回答", "--doc", "docs/rules.md", "--text", "後の回答")
    assert u["a5"] in node_of(sample, later)["links"]
    new = sample.ledger(
        "answer", "--origin", "承認", "--to", u["q5"], "--doc", "docs/rules.md", "--replaces", u["a5"], "--text", "B",
    )
    created = node_of(sample, new)
    assert set(created["links"]) == {u["q5"], u["doc_requirements"]}
    assert node_of(sample, u["a5"])["replaced_by"] == new


def test_答え直しの流れを通す_設計5章の5(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    marks, reports = sample.check()
    assert reports == []
    assert kinds_of(marks) == {
        u["q5"]: REVISED, u["a5"]: REVISED, u["br1_1"]: DOWNSTREAM, u["plan"]: DOWNSTREAM,
        u["approval"]: DOWNSTREAM, u["doc_rules"]: DOWNSTREAM, u["doc_plan"]: DOWNSTREAM,
    }

    keep_q5(sample)
    marks, _ = sample.check()
    assert kinds_of(marks) == {
        u["a5"]: REVISED, u["br1_1"]: DOWNSTREAM, u["plan"]: DOWNSTREAM,
        u["approval"]: DOWNSTREAM, u["doc_rules"]: DOWNSTREAM, u["doc_plan"]: DOWNSTREAM,
    }

    new = sample.ledger(
        "answer", "--origin", "承認", "--to", u["q5"], "--doc", "docs/rules.md", "--replaces", u["a5"], "--text", "B",
    )
    assert node_of(sample, u["a5"])["state"] == "置き換え済み"
    assert u["a5"] not in node_of(sample, new)["links"]
    marks, reports = sample.check()
    assert reports == []
    assert new not in marks
    assert kinds_of(marks) == {
        u["br1_1"]: REVISED, u["plan"]: DOWNSTREAM, u["approval"]: DOWNSTREAM, u["doc_rules"]: DOWNSTREAM, u["doc_plan"]: DOWNSTREAM,
    }
    assert [(r["parent"], r["role"]) for r in marks[u["br1_1"]]["reasons"]] == [(u["a5"], "前提")]

    rewrite(sample, "docs/rules.md", BR_TEXT, NEW_BR_TEXT)
    marks, _ = sample.check()
    assert kinds_of(marks) == {
        u["br1_1"]: REVISED, u["plan"]: REVISED, u["approval"]: REVISED, u["doc_rules"]: DOWNSTREAM, u["doc_plan"]: DOWNSTREAM,
    }

    sample.ledger(
        "resolve", u["br1_1"], "--rewritten", "--ai-reason", "新しい回答から書き直した", "--replace-parent", u["a5"], new,
    )
    marks, reports = sample.check()
    assert reports == []
    assert u["br1_1"] not in marks
    assert kinds_of(marks) == {u["plan"]: REVISED, u["approval"]: REVISED, u["doc_plan"]: DOWNSTREAM}
    moved = node_of(sample, u["br1_1"])
    assert set(moved["links"]) == {new}
    assert moved["links"] == moved["fingerprints"]


def test_replacesを使えない場合はエラーで何も保存しない(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    keep_q5(sample)
    done = sample.ledger("answer", "--origin", "承認", "--to", u["q5"], "--text", "B", "--replaces", u["a5"])
    gone = sample.ledger("answer", "--origin", "承認", "--to", u["q5"], "--text", "取り下げる回答")
    sample.withdraw(gone)
    before = snapshot(sample.store)

    def attempt(target, *extra):
        return sample.ledger_error("answer", "--origin", "承認", "--to", u["q5"], "--text", "C", "--replaces", target, *extra)

    assert "置き換え済み" in attempt(u["a5"])
    assert "取り下げ" in attempt(gone)
    assert "一次回答か承認" in attempt(u["q5"])
    assert "一次回答か承認" in attempt(u["br1_1"])
    assert "一次回答か承認" in attempt(u["doc_rules"])
    assert "見つかりません" in attempt("QA-zzzzzzzz")
    assert "指定できません" in attempt(done, "--premise", done)
    assert "指定できません" in sample.ledger_error(
        "answer", "--origin", "承認", "--to", done, "--text", "C", "--replaces", done
    )
    assert snapshot(sample.store) == before


def test_子孫を親にする答え直しはエラーで何も保存しない(sample):
    u = sample.uids
    before = snapshot(sample.store)
    message = sample.ledger_error(
        "answer", "--origin", "承認", "--to", u["plan"], "--text", "C", "--replaces", u["a5"]
    )
    assert "子孫" in message
    assert snapshot(sample.store) == before
