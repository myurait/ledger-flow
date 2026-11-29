"""13_コマンドとファイルの形.md の 7 章の解消の条件（改定後の親の前提・置き換え先・取り下げの根拠・basis_for）。"""

from sample import FR1_TEXT
from test_resolve import NEW_FR1_TEXT, REVISED, kinds_of, last_row, node_of, rewrite, snapshot

BAD_BASIS = "解消の根拠が不正"


def approval_for(sample, target, *extra):
    return sample.ledger("answer", "--origin", "承認", "--to", target, "--doc", "docs/rules.md", "--text", "維持してよい", *extra)


def revise_fr1(sample):
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    sample.ledger("resolve", sample.uids["q5"], "--keep", "--ai-reason", "選択肢は変わらない")


def test_条件1_改定後の親を前提にした承認で維持できる(sample):
    u = sample.uids
    revise_fr1(sample)
    approval = approval_for(sample, u["a5"], "--premise", u["fr1"])
    assert "解消しました" in sample.ledger("resolve", u["a5"], "--keep", "--by", approval)
    marks, reports = sample.check()
    assert marks == {} and reports == []
    assert node_of(sample, u["a5"])["links"] == node_of(sample, u["a5"])["fingerprints"]


def test_条件1_改定の前に記録した承認を根拠にするとエラーで何も保存しない(sample):
    u = sample.uids
    early = approval_for(sample, u["a5"], "--premise", u["fr1"])
    revise_fr1(sample)
    before = snapshot(sample.store)
    message = sample.ledger_error("resolve", u["a5"], "--keep", "--by", early)
    assert "改定後の内容で前提に持っていません" in message
    assert u["fr1"] in message and u["doc_requirements"] in message
    assert snapshot(sample.store) == before
    marks, _ = sample.check()
    assert marks[u["a5"]]["kind"] == REVISED


def test_条件1_改定された親の一部だけを前提にした承認はどの親が足りないかを示してエラーになる(sample):
    u = sample.uids
    revise_fr1(sample)
    approval = approval_for(sample, u["a5"])
    before = snapshot(sample.store)
    message = sample.ledger_error("resolve", u["a5"], "--keep", "--by", approval)
    assert u["fr1"] in message
    assert u["doc_requirements"] not in message
    assert snapshot(sample.store) == before


def test_条件1_前提の役割でなく対象として結んだ親は足りない親になる(sample):
    u = sample.uids
    revise_fr1(sample)
    approval = approval_for(sample, u["a5"], "--premise", u["fr1"])
    sample.edit_node(approval, {"roles": {u["a5"]: "対象", u["fr1"]: "対象", u["doc_requirements"]: "前提"}})
    assert u["fr1"] in sample.ledger_error("resolve", u["a5"], "--keep", "--by", approval)


def test_条件2_置き換え先は有効なノードに限る(sample):
    u = sample.uids
    new = sample.ledger("answer", "--origin", "一次回答", "--text", "答え直し")
    sample.withdraw(new)
    before = snapshot(sample.store)
    assert "取り下げ" in sample.ledger_error("resolve", u["a5"], "--replaced-by", new)
    assert snapshot(sample.store) == before


def test_条件2_置き換え先は解消するノードの子孫にできない(sample):
    u = sample.uids
    before = snapshot(sample.store)
    assert "子孫" in sample.ledger_error("resolve", u["q5"], "--replaced-by", u["a5"])
    assert "子孫" in sample.ledger_error("resolve", u["a5"], "--replaced-by", u["plan"])
    assert snapshot(sample.store) == before


def test_条件2_一次回答と承認の置き換え先は一次回答か承認に限る(sample):
    u = sample.uids
    before = snapshot(sample.store)
    message = sample.ledger_error("resolve", u["a5"], "--replaced-by", u["q5"])
    assert "一次回答か承認" in message
    assert "一次回答か承認" in sample.ledger_error("resolve", u["first"], "--replaced-by", u["doc_plan"])
    assert snapshot(sample.store) == before


def test_条件2_整理と補完の置き換え先は出所を問わず有効なノードにできる(sample):
    u = sample.uids
    sample.ledger("resolve", u["q5"], "--replaced-by", u["first"])
    assert node_of(sample, u["q5"])["replaced_by"] == u["first"]


def test_条件2_承認を一次回答か承認に置き換えられる(sample):
    u = sample.uids
    new = sample.replace(u["a5"])
    assert node_of(sample, u["a5"])["replaced_by"] == new


def test_条件3_一次回答と承認の取り下げは対象にした承認を根拠にする(sample):
    u = sample.uids
    before = snapshot(sample.store)
    assert "--withdraw --by" in sample.ledger_error("resolve", u["a5"], "--withdraw", "--ai-reason", "AIの判定")
    assert "承認のノードではありません" in sample.ledger_error("resolve", u["a5"], "--withdraw", "--by", u["fr1"])
    assert "対象に持っていません" in sample.ledger_error("resolve", u["a5"], "--withdraw", "--by", u["approval"])
    assert snapshot(sample.store) == before

    approval = sample.ledger("answer", "--origin", "承認", "--to", u["a5"], "--text", "取り下げてよい")
    sample.ledger("resolve", u["a5"], "--withdraw", "--by", approval)
    assert node_of(sample, u["a5"])["state"] == "取り下げ"
    assert last_row(sample, u["a5"])["basis"] == approval


def test_条件3_取り下げられた承認は根拠にできない(sample):
    u = sample.uids
    approval = sample.ledger("answer", "--origin", "承認", "--to", u["a5"], "--text", "取り下げてよい")
    sample.withdraw(approval)
    before = snapshot(sample.store)
    assert "根拠にできません" in sample.ledger_error("resolve", u["a5"], "--withdraw", "--by", approval)
    assert snapshot(sample.store) == before


def test_条件3_整理と補完の取り下げはAIの判定の文が要り経緯のログに残る(sample):
    u = sample.uids
    approval = sample.ledger("answer", "--origin", "承認", "--to", u["br1_1"], "--text", "取り下げてよい")
    before = snapshot(sample.store)
    assert "--ai-reason が要ります" in sample.ledger_error("resolve", u["br1_1"], "--withdraw", "--by", approval)
    assert snapshot(sample.store) == before

    sample.ledger("resolve", u["br1_1"], "--withdraw", "--ai-reason", "業務ルールの変更で不要")
    row = last_row(sample, u["br1_1"])
    assert (row["after"]["state"], row["basis"]) == ("取り下げ", "業務ルールの変更で不要")


def test_条件3_根拠にした承認は取り下げたノードのbasis_forを持ち印が立たない(sample):
    u = sample.uids
    approval = sample.withdraw(u["a5"])
    assert node_of(sample, approval)["basis_for"] == [u["a5"]]
    marks, reports = sample.check()
    assert approval not in marks
    assert BAD_BASIS not in {r["kind"] for r in reports}
    assert kinds_of(marks)[u["br1_1"]] == REVISED


def test_条件4_取り下げの根拠にした承認のbasis_forが取り下げたノードを指さなくなると報告される(sample):
    u = sample.uids
    approval = sample.withdraw(u["a5"])
    sample.edit_node(approval, {"basis_for": [u["q5"]]})
    _, reports = sample.check()
    assert [(r["kind"], r["uid"]) for r in reports if r["kind"] == BAD_BASIS] == [(BAD_BASIS, approval)]
    marks, _ = sample.check()
    assert approval in marks


def test_条件4_条件に合わないbasis_forは印の計算から外れず出所の形に報告される(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    sample.edit_node(u["approval"], {"basis_for": [u["q5"]]})
    marks, reports = sample.check()
    assert u["approval"] in marks
    assert [(r["kind"], r["uid"]) for r in reports] == [(BAD_BASIS, u["approval"])]
    assert u["q5"] in reports[0]["detail"]


def test_条件4_存在しないノードを指すbasis_forは報告される(sample):
    u = sample.uids
    sample.edit_node(u["approval"], {"basis_for": ["QA-zzzzzzzz"]})
    _, reports = sample.check()
    assert [(r["kind"], r["uid"]) for r in reports] == [(BAD_BASIS, u["approval"])]


def test_条件4_承認でないノードのbasis_forは印の計算から外れず報告される(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    sample.edit_node(u["q5"], {"basis_for": [u["a5"]]})
    marks, reports = sample.check()
    assert u["q5"] in marks
    assert (BAD_BASIS, u["q5"]) in [(r["kind"], r["uid"]) for r in reports]


def test_条件4_条件に合うbasis_forは印の計算から外れ報告されない(sample):
    u = sample.uids
    rewrite(sample, "docs/requirements.md", FR1_TEXT, NEW_FR1_TEXT)
    sample.edit_node(u["approval"], {"basis_for": [u["plan"]]})
    marks, reports = sample.check()
    assert u["approval"] not in marks
    assert BAD_BASIS not in {r["kind"] for r in reports}
