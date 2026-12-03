import pytest

from ledger_flow import journal
from ledger_flow.provenance import open_provenance
from sample import BR_TEXT, FR1_TEXT

NEW_FR1_TEXT = "検索の単位はタスクグループとする。"
NEW_BR_TEXT = "タスクグループごとに一意のキーを持つ。"
REVISED = "premise-revised"
ANCESTOR = "upstream-invalidated"


def rewrite(sample, path, old, new):
    document = sample.repo / path
    document.write_text(document.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    sample.ledger("import")


def snapshot(directory):
    return {str(path.relative_to(directory)): path.read_bytes() for path in sorted(directory.rglob("*")) if path.is_file()}


def kinds_of(marks):
    return {uid: mark["kind"] for uid, mark in marks.items()}


def node_of(sample, uid):
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(uid)
        return {
            "state": node.state,
            "links": dict(node.links),
            "roles": node.roles,
            "basis_for": node.basis_for,
            "replaced_by": node.replaced_by,
            "fingerprints": {parent: prov.fingerprint(prov.node(parent)) for parent, _ in node.links},
        }


def last_row(sample, uid):
    return [row for row in journal.read_all(sample.store) if row["uid"] == uid][-1]


def keep_q5(sample):
    sample.ledger("resolve", sample.uids["q5"], "--keep", "--ai-reason", "選択肢は改定後のFR1の下でも変わらない")


def test_A4_4_一次回答と承認のノードの維持はユーザーの承認のノードを根拠にしたときだけできる(sample):
    u = sample.uids
    sample.repo.joinpath("docs/requirements.md").write_text(
        sample.repo.joinpath("docs/requirements.md").read_text(encoding="utf-8").replace(FR1_TEXT, NEW_FR1_TEXT),
        encoding="utf-8",
    )
    sample.ledger("import")
    keep_q5(sample)
    before = snapshot(sample.store)

    message = sample.ledger_error("resolve", u["a5"], "--keep", "--ai-reason", "AIの判定")
    assert "承認" in message and "--keep --by" in message
    assert "承認" in sample.ledger_error("resolve", u["a5"], "--rewritten", "--ai-reason", "AIの判定")
    assert "一次回答" in sample.ledger_error("resolve", u["first"], "--keep", "--ai-reason", "AIの判定")
    assert "承認のノードではありません" in sample.ledger_error("resolve", u["a5"], "--keep", "--by", u["fr1"])
    assert "対象に持っていません" in sample.ledger_error("resolve", u["a5"], "--keep", "--by", u["approval"])
    assert snapshot(sample.store) == before

    approval = sample.ledger(
        "answer", "--origin", "承認", "--to", u["a5"], "--premise", u["fr1"], "--doc", "docs/rules.md", "--text", "維持してよい",
    )
    sample.ledger("resolve", u["a5"], "--keep", "--by", approval)
    marks, reports = sample.check()
    assert marks == {} and reports == []


def test_A4_4_ノードのファイルのリンクのフィンガープリントを直接変えると根拠の無い保存し直しとして報告される(sample):
    u = sample.uids
    _, reports = sample.check()
    assert reports == []

    path = sample.store / "QA" / f"{u['a5']}.yml"
    stored = node_of(sample, u["a5"])["links"][u["fr1"]]
    text = path.read_text(encoding="utf-8")
    assert stored in text
    path.write_text(text.replace(stored, "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="), encoding="utf-8")

    marks, reports = sample.check()
    assert [(r["kind"], r["uid"]) for r in reports] == [("根拠の無い保存し直し", u["a5"])]
    assert u["fr1"] in reports[0]["detail"]
    assert marks[u["a5"]]["kind"] == REVISED


def test_A4_4_正しい解消の後には根拠の無い保存し直しが報告されない(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    keep_q5(sample)
    approval = sample.ledger(
        "answer", "--origin", "承認", "--to", u["a5"], "--premise", u["fr1"], "--doc", "docs/rules.md", "--text", "維持",
    )
    sample.ledger("resolve", u["a5"], "--keep", "--by", approval)
    _, reports = sample.check()
    assert reports == []


def test_A4_5_上のノードを維持にすると下のノードの印が消える(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    marks, reports = sample.check()
    assert reports == []
    assert kinds_of(marks) == {
        u["q5"]: REVISED, u["a5"]: REVISED, u["br1_1"]: ANCESTOR, u["plan"]: ANCESTOR,
        u["approval"]: ANCESTOR, u["doc_rules"]: ANCESTOR, u["doc_plan"]: ANCESTOR,
    }

    keep_q5(sample)
    marks, _ = sample.check()
    assert kinds_of(marks) == {
        u["a5"]: REVISED, u["br1_1"]: ANCESTOR, u["plan"]: ANCESTOR,
        u["approval"]: ANCESTOR, u["doc_rules"]: ANCESTOR, u["doc_plan"]: ANCESTOR,
    }

    approval = sample.ledger(
        "answer", "--origin", "承認", "--to", u["a5"], "--premise", u["fr1"], "--doc", "docs/rules.md", "--text", "維持してよい",
    )
    marks, _ = sample.check()
    assert approval in marks and marks[approval]["kind"] == ANCESTOR

    sample.ledger("resolve", u["a5"], "--keep", "--by", approval)
    marks, reports = sample.check()
    assert marks == {}
    assert reports == []

    resolved = node_of(sample, u["a5"])
    assert resolved["links"] == resolved["fingerprints"]
    assert resolved["roles"] == {u["q5"]: "対象", u["fr1"]: "前提", u["doc_requirements"]: "前提"}
    assert node_of(sample, approval)["basis_for"] == [u["a5"]]


def test_A4_5_上のノードを答え直すと直接の子の印が前提が改定されたに変わる(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    keep_q5(sample)
    new_answer = sample.ledger(
        "answer", "--origin", "承認", "--to", u["q5"], "--premise", u["fr1"], "--doc", "docs/rules.md", "--text", "B",
    )
    marks, _ = sample.check()
    assert new_answer not in marks

    sample.ledger("resolve", u["a5"], "--replaced-by", new_answer)
    marks, reports = sample.check()
    assert reports == []
    assert kinds_of(marks) == {
        u["br1_1"]: REVISED, u["plan"]: ANCESTOR, u["approval"]: ANCESTOR, u["doc_rules"]: ANCESTOR, u["doc_plan"]: ANCESTOR,
    }
    assert [(r["parent"], r["role"]) for r in marks[u["br1_1"]]["reasons"] if r["kind"] == REVISED] == [(u["a5"], "前提")]
    assert node_of(sample, u["a5"])["state"] == "置き換え済み"
    assert node_of(sample, u["a5"])["replaced_by"] == new_answer

    rewrite(sample, "docs/rules.md", BR_TEXT, NEW_BR_TEXT)
    marks, _ = sample.check()
    assert kinds_of(marks) == {
        u["br1_1"]: REVISED, u["plan"]: REVISED, u["approval"]: REVISED, u["doc_rules"]: ANCESTOR, u["doc_plan"]: ANCESTOR,
    }
    sample.ledger(
        "resolve", u["br1_1"], "--rewritten", "--ai-reason", "新しい回答から書き直した", "--replace-parent", u["a5"], new_answer,
    )
    marks, reports = sample.check()
    assert reports == []
    assert kinds_of(marks) == {u["plan"]: REVISED, u["approval"]: REVISED, u["doc_plan"]: ANCESTOR}
    reason = next(r for r in marks[u["plan"]]["reasons"] if r["kind"] == REVISED)
    assert (reason["parent"], reason["recorded_text"], reason["current_text"]) == (u["br1_1"], BR_TEXT, NEW_BR_TEXT)
    assert marks[u["approval"]]["kind"] == REVISED
    assert {r["parent"] for r in marks[u["approval"]]["reasons"] if r["kind"] == REVISED} == {u["doc_rules"]}

    moved = node_of(sample, u["br1_1"])
    assert set(moved["links"]) == {new_answer}
    assert moved["roles"] == {new_answer: "前提"}
    assert moved["links"] == moved["fingerprints"]


def test_A4_6_整理と補完のノードの維持はAIの判定の文が経緯のログに残る(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    reason = "改定後のFR1から導き直しても選択肢は変わらない"
    sample.ledger("resolve", u["q5"], "--keep", "--ai-reason", reason)

    row = last_row(sample, u["q5"])
    assert (row["op"], row["basis"]) == ("resolve", reason)
    assert row["before"]["links"] != row["after"]["links"]
    assert row["before"]["state"] == row["after"]["state"] == "有効"
    assert {entry["uid"] for entry in row["parents"]} == {u["fr1"]}
    assert row["parents"][0]["text"] == NEW_FR1_TEXT


def test_A4_6_承認のノードを根拠にした維持は承認のノードのUIDが経緯のログに残る(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    keep_q5(sample)
    approval = sample.ledger(
        "answer", "--origin", "承認", "--to", u["a5"], "--premise", u["fr1"], "--doc", "docs/rules.md", "--text", "維持",
    )
    sample.ledger("resolve", u["a5"], "--keep", "--by", approval)
    assert last_row(sample, u["a5"])["basis"] == approval


def test_A4_6_親に印が残っているときの整理と補完の維持はエラーで何も保存しない(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    before = snapshot(sample.store)
    message = sample.ledger_error("resolve", u["br1_1"], "--keep", "--ai-reason", "変わらない")
    assert "親に印が残っています" in message and u["a5"] in message
    assert snapshot(sample.store) == before


def test_A4_6_書き直しは文書の記述の取り込みが済んでいないとエラーになる(sample):
    u = sample.uids
    rules = sample.repo / "docs/rules.md"
    rules.write_text(rules.read_text(encoding="utf-8").replace(BR_TEXT, NEW_BR_TEXT), encoding="utf-8")
    new_answer = sample.ledger("answer", "--origin", "承認", "--to", u["q5"], "--text", "B")
    sample.ledger("resolve", u["a5"], "--replaced-by", new_answer)
    assert "取り込みが済んでいません" in sample.ledger_error(
        "resolve", u["br1_1"], "--rewritten", "--ai-reason", "書き直した", "--replace-parent", u["a5"], new_answer
    )
    assert "対応する文書の記述が見つかりません" in sample.ledger_error(
        "resolve", u["q5"], "--rewritten", "--ai-reason", "書き直した"
    )


def test_A4_6_解消の根拠にした承認のノードは印の計算の対象から外れ元のノードに印が立ち直る(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    keep_q5(sample)
    approval = sample.ledger(
        "answer", "--origin", "承認", "--to", u["a5"], "--premise", u["fr1"], "--doc", "docs/rules.md", "--text", "維持",
    )
    sample.ledger("resolve", u["a5"], "--keep", "--by", approval)

    rewrite(sample, "docs/requirements.md", NEW_FR1_TEXT, "検索の単位は会話とする。")
    marks, _ = sample.check()
    assert approval not in marks
    assert marks[u["a5"]]["kind"] == REVISED
    assert marks[u["q5"]]["kind"] == REVISED


@pytest.mark.parametrize(
    "args, expected",
    [
        ((), "1 つにしてください"),
        (("--keep",), "--by か --ai-reason"),
        (("--keep", "--by", "{approval}", "--ai-reason", "x"), "--by か --ai-reason"),
        (("--by", "{approval}"), "1 つにしてください"),
        (("--rewritten", "--by", "{approval}"), "--ai-reason が要ります"),
        (("--rewritten",), "--ai-reason が要ります"),
        (("--withdraw",), "--by か --ai-reason"),
        (("--withdraw", "--by", "{approval}", "--ai-reason", "x"), "--by か --ai-reason"),
        (("--replaced-by", "{plan}", "--ai-reason", "x"), "--keep、--rewritten、--withdraw のどれか"),
        (("--withdraw", "--ai-reason", "x", "--replace-parent", "{fr1}", "{first}"), "--keep か --rewritten と一緒"),
        (("--keep", "--withdraw"), "1 つにしてください"),
        (("--replaced-by", "{q5}"), "自身"),
        (("--replaced-by", "ST-zzzzzzzz"), "見つかりません"),
        (("--keep", "--ai-reason", "x", "--replace-parent", "{first}", "{fr1}"), "親ではありません"),
    ],
)
def test_A4_6_条件に合わない指定はエラーで何も保存しない(sample, args, expected):
    u = sample.uids
    before = snapshot(sample.store)
    formatted = [part.format(**u) for part in args]
    message = sample.ledger_error("resolve", u["q5"], *formatted)
    assert expected in message
    assert snapshot(sample.store) == before


def test_A4_6_すでに親にしているノードへの付け替えはエラーで何も保存しない(sample):
    u = sample.uids
    before = snapshot(sample.store)
    message = sample.ledger_error(
        "resolve", u["a5"], "--keep", "--ai-reason", "x", "--replace-parent", u["fr1"], u["doc_requirements"]
    )
    assert "すでに" in message
    assert snapshot(sample.store) == before


def test_取り下げたノードは再び解消できない(sample):
    u = sample.uids
    sample.ledger("resolve", u["plan"], "--withdraw", "--ai-reason", "不要になった")
    row = last_row(sample, u["plan"])
    assert (row["op"], row["before"]["state"], row["after"]["state"], row["basis"]) == (
        "resolve", "有効", "取り下げ", "不要になった",
    )
    before = snapshot(sample.store)
    assert "取り下げ" in sample.ledger_error("resolve", u["plan"], "--withdraw", "--ai-reason", "もう一度")
    assert snapshot(sample.store) == before
