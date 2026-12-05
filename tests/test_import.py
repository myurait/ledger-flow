import pytest

from conftest import run_ledger
from ledger_flow import journal
from ledger_flow.provenance import open_provenance
from sample import BR_TEXT, FR1_TEXT

NEW_FR1_TEXT = "検索の単位はタスクグループとする。"


def kinds(reports):
    return sorted(report["kind"] for report in reports)


def rows_of(sample, uid, op):
    return [row for row in journal.read_all(sample.store) if row["uid"] == uid and row["op"] == op]


def node_text(sample, uid):
    with open_provenance(sample.store, sample.repo) as prov:
        return prov.node(uid).text


def append_line(path, line):
    path.write_text(path.read_text(encoding="utf-8") + line + "\n", encoding="utf-8")


def test_A4_2_記述を登録して文書にタグを付けて取り込むとノードの本文が文書の記述に合う(sample):
    rules = sample.repo / "docs/rules.md"
    uid = sample.ledger(
        "register", "--doc", "docs/rules.md", "--origin", "補完", "--text", "登録のときの文", "--parent", sample.uids["a5"]
    )
    assert uid.startswith("ST-")
    append_line(rules, f"\n- 文書に書いた文 [{uid}]")

    _, reports = sample.check()
    assert [(r["kind"], r["uid"]) for r in reports if r["kind"] in ("取り込みがまだの記述",)] == [
        ("取り込みがまだの記述", uid)
    ]

    output = sample.ledger("import")
    assert uid in output
    assert node_text(sample, uid) == "文書に書いた文"
    rows = rows_of(sample, uid, "import")
    assert len(rows) == 1
    assert (rows[0]["before"]["text"], rows[0]["after"]["text"]) == ("登録のときの文", "文書に書いた文")

    _, reports = sample.check()
    assert "取り込みがまだの記述" not in kinds(reports)
    assert sample.ledger("import") == "保存したものはありません。"
    assert len(rows_of(sample, uid, "import")) == 1


def test_A4_2_文書の記述を書き直して取り込むとノードの本文が変わりログに行が足される(sample):
    u = sample.uids
    requirements = sample.repo / "docs/requirements.md"
    requirements.write_text(requirements.read_text(encoding="utf-8").replace(FR1_TEXT, NEW_FR1_TEXT), encoding="utf-8")
    rows_before = len(journal.read_all(sample.store))

    assert node_text(sample, u["fr1"]) == FR1_TEXT
    sample.ledger("import")

    assert node_text(sample, u["fr1"]) == NEW_FR1_TEXT
    rows = journal.read_all(sample.store)
    assert len(rows) == rows_before + 1
    assert (rows[-1]["op"], rows[-1]["uid"]) == ("import", u["fr1"])
    assert (rows[-1]["before"]["text"], rows[-1]["after"]["text"]) == (FR1_TEXT, NEW_FR1_TEXT)
    assert rows[-1]["after"]["links"] == rows[-1]["before"]["links"]


def test_A4_2_取り込みは文書を指定するとその文書だけを対象にする(sample):
    u = sample.uids
    new_rule = "キーは文書ごとに一意とする。"
    for name, old, new in (("requirements", FR1_TEXT, NEW_FR1_TEXT), ("rules", BR_TEXT, new_rule)):
        path = sample.repo / f"docs/{name}.md"
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")

    sample.ledger("import", "docs/rules.md")
    assert node_text(sample, u["fr1"]) == FR1_TEXT
    assert node_text(sample, u["br1_1"]) == new_rule
    sample.ledger("import")
    assert node_text(sample, u["fr1"]) == NEW_FR1_TEXT


def test_A4_2_対象の文書の一覧に無い文書の取り込みはエラーで何も保存しない(sample):
    (sample.repo / "docs/other.md").write_text("- 別の文書\n", encoding="utf-8")
    rows_before = len(journal.read_all(sample.store))
    result = run_ledger("import", "docs/other.md", "--store", str(sample.store), "--repo", str(sample.repo))
    assert result.returncode == 1
    assert "エラー" in result.stderr
    assert len(journal.read_all(sample.store)) == rows_before


def test_A4_2_一次回答のノードの本文は取り込みで変わらない(sample):
    with open_provenance(sample.store, sample.repo) as prov:
        uid = prov.create_node(
            "ST", text="原文", origin="一次回答", parents=[], op="answer",
            path="docs/requirements.md", tag_from_uid=True,
        ).uid
    append_line(sample.repo / "docs/requirements.md", f"\n- 書き換えた文 [{uid}]")

    assert sample.ledger("import") == "保存したものはありません。"
    assert node_text(sample, uid) == "原文"
    _, reports = sample.check()
    assert "取り込みがまだの記述" not in kinds(reports)


def test_A4_3_タグの無い記述と登録の無い記述を検査が報告する(sample):
    requirements = sample.repo / "docs/requirements.md"
    append_line(requirements, "\nタグの無い段落。")
    append_line(requirements, "\n- 登録の無い項目 [ST-qwertyu1]")

    _, reports = sample.check()
    by_kind = {report["kind"]: report for report in reports}
    assert by_kind["タグの無い記述"]["uid"] == ""
    assert "docs/requirements.md:" in by_kind["タグの無い記述"]["detail"]
    assert "タグの無い段落。" in by_kind["タグの無い記述"]["detail"]
    assert by_kind["登録の無い記述"]["uid"] == "ST-qwertyu1"
    assert set(by_kind["登録の無い記述"]) == {"kind", "uid", "detail"}


def test_A4_3_登録の無い記述は取り込みで親を持たない補完になりユーザーへの提案が要る仕様に出る(sample):
    requirements = sample.repo / "docs/requirements.md"
    append_line(requirements, "\n- 登録の無い項目 [ST-qwertyu1]")
    append_line(requirements, "\nタグの無い段落。")

    output = sample.ledger("import")
    assert "ST-qwertyu1" in output

    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node("ST-qwertyu1")
        assert (node.origin, node.state, node.path, node.tag) == (
            "補完", "有効", "docs/requirements.md", "[ST-qwertyu1]",
        )
        assert node.text == "登録の無い項目"
        assert node.links == []
        assert node.derived
    rows = rows_of(sample, "ST-qwertyu1", "import")
    assert len(rows) == 1 and rows[0]["before"] is None and rows[0]["after"]["text"] == "登録の無い項目"

    _, reports = sample.check()
    by_kind = {}
    for report in reports:
        by_kind.setdefault(report["kind"], []).append(report)
    assert "登録の無い記述" not in by_kind
    assert "承認されていない補完" not in by_kind
    assert [r["uid"] for r in by_kind["ユーザーへの提案が要る仕様"]] == ["ST-qwertyu1"]
    assert len(by_kind["タグの無い記述"]) == 1


@pytest.mark.parametrize("path, key", [("docs/requirements.md", "fr1"), ("docs/plan.md", "plan")])
def test_A4_9_要件の文書と作業の定義の文書の記述を同じ操作で登録し取り込み検査できる(sample, path, key):
    u = sample.uids
    document = sample.repo / path
    uid = sample.ledger("register", "--doc", path, "--origin", "整理", "--text", "追加の記述", "--parent", u[key])
    append_line(document, f"\n- 追加の記述 [{uid}]")
    append_line(document, "\n- タグの無い記述")

    sample.ledger("import", path)
    marks, reports = sample.check()
    assert [(r["kind"], r["detail"].split(":")[0]) for r in reports if r["kind"] == "タグの無い記述"] == [
        ("タグの無い記述", path)
    ]
    assert uid not in marks
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(uid)
        assert (node.path, node.origin, node.text) == (path, "整理", "追加の記述")
