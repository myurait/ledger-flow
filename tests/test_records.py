import re

import pytest
import yaml
from doorstop.core.types import UID, Stamp

from conftest import run_ledger
from ledger_flow.cli import main
from ledger_flow.errors import LedgerError
from ledger_flow.provenance import open_provenance
from ledger_flow.records import set_node_state
from sample import DOCUMENTS, FIRST_REQUEST, FR1_TEXT, Q5_TEXT

UID_PATTERN = re.compile(r"^(DOC|QA|ST)-[a-z][a-z0-9]{7}$")


def parent_map(node):
    return {uid: role for uid, role in node.roles.items()}


def test_A2_1_回答のノードが対象と前提と上位の文書を親に持ち記録の時点のフィンガープリントが入る(sample):
    u = sample.uids
    with open_provenance(sample.store, sample.repo) as prov:
        answer = prov.node(u["a5"])
        assert answer.origin == "承認"
        assert answer.unit == "記述"
        assert answer.state == "有効"
        assert answer.path == "docs/rules.md"
        assert answer.text == "A"
        assert answer.derived is False
        assert parent_map(answer) == {
            u["q5"]: "対象",
            u["fr1"]: "前提",
            u["doc_requirements"]: "前提",
        }

        expected_requirements = DOCUMENTS["docs/requirements.md"].rstrip("\n")
        expected = {
            u["q5"]: str(prov.node(u["q5"]).item.stamp()),
            u["fr1"]: str(prov.node(u["fr1"]).item.stamp()),
            u["doc_requirements"]: str(Stamp(UID(u["doc_requirements"]), expected_requirements, "有効")),
        }
        assert dict(answer.links) == expected
        assert all(expected.values())

        yaml_text = answer.item.path
        data = yaml.safe_load(open(yaml_text, encoding="utf-8"))
        assert {key: value for link in data["links"] for key, value in link.items()} == expected


def test_A2_1_質問は前提を結び前提が無ければ親を持たない補完になる(sample):
    u = sample.uids
    with open_provenance(sample.store, sample.repo) as prov:
        asked = prov.node(u["q5"])
        assert (asked.origin, asked.unit, asked.path, asked.text) == ("補完", "記述", "docs/rules.md", Q5_TEXT)
        assert parent_map(asked) == {u["fr1"]: "前提"}
        assert asked.derived is False

    alone = sample.ledger("ask", "--doc", "docs/rules.md", "--text", "前提のない提案")
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(alone)
        assert node.links == []
        assert node.derived is True


def test_A2_1_記述の登録は整理の親を前提で結びタグを返したUIDにする(sample):
    u = sample.uids
    with open_provenance(sample.store, sample.repo) as prov:
        fr1 = prov.node(u["fr1"])
        assert fr1.origin == "整理"
        assert fr1.text == FR1_TEXT
        assert fr1.path == "docs/requirements.md"
        assert fr1.tag == f"[{u['fr1']}]"
        assert parent_map(fr1) == {u["first"]: "前提"}

        first = prov.node(u["first"])
        assert first.origin == "一次回答"
        assert first.text == FIRST_REQUEST
        assert first.derived is True

        plan = prov.node(u["plan"])
        assert plan.origin == "補完"
        assert parent_map(plan) == {u["br1_1"]: "前提"}


def test_A2_1_UIDは接頭辞と8文字の名前で払い出される(sample):
    for key, uid in sample.uids.items():
        assert UID_PATTERN.match(uid), (key, uid)
    assert len(set(sample.uids.values())) == len(sample.uids)


def test_A2_1_文書の登録は文書のノードと設定を作る(sample):
    u = sample.uids
    config = yaml.safe_load((sample.store / "config.yml").read_text(encoding="utf-8"))
    assert config["documents"] == [
        {"path": "docs/requirements.md", "upstream": []},
        {"path": "docs/rules.md", "upstream": ["docs/requirements.md"]},
        {"path": "docs/plan.md", "upstream": ["docs/rules.md"]},
    ]
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(u["doc_rules"])
        assert (node.unit, node.origin, node.text, node.state) == ("文書", "", "docs/rules.md", "有効")


def test_A2_2_前提の宣言が無い回答は同じ文書でそれまでに記録された回答と承認のすべてを親に持つ(sample):
    u = sample.uids
    first = sample.ledger("answer", "--origin", "一次回答", "--text", "補足の指示", "--doc", "docs/rules.md")
    second = sample.ledger("answer", "--origin", "一次回答", "--text", "さらに補足", "--doc", "docs/rules.md")
    with open_provenance(sample.store, sample.repo) as prov:
        assert parent_map(prov.node(first)) == {u["doc_requirements"]: "前提", u["a5"]: "前提"}
        assert parent_map(prov.node(second)) == {
            u["doc_requirements"]: "前提",
            u["a5"]: "前提",
            first: "前提",
        }
        assert dict(prov.node(second).links)[first] == prov.fingerprint(prov.node(first))


def test_A2_2_既定2は有効な一次回答と承認だけを結び質問や別の文書の回答は結ばない(sample):
    u = sample.uids
    with open_provenance(sample.store, sample.repo) as prov:
        set_node_state(prov, u["a5"], "置き換え済み")
    latest = sample.ledger("answer", "--origin", "一次回答", "--text", "答え直し", "--doc", "docs/rules.md")
    with open_provenance(sample.store, sample.repo) as prov:
        assert parent_map(prov.node(latest)) == {u["doc_requirements"]: "前提"}


def test_A2_2_前提を宣言した回答には既定2を結ばない(sample):
    u = sample.uids
    declared = sample.ledger(
        "answer", "--origin", "一次回答", "--text", "宣言あり", "--premise", u["fr1"], "--doc", "docs/rules.md"
    )
    with open_provenance(sample.store, sample.repo) as prov:
        assert parent_map(prov.node(declared)) == {u["fr1"]: "前提", u["doc_requirements"]: "前提"}


def test_上位の文書が無い文書では既定1を結ばない(sample):
    u = sample.uids
    uid = sample.ledger("answer", "--origin", "一次回答", "--text", "補足", "--doc", "docs/requirements.md")
    with open_provenance(sample.store, sample.repo) as prov:
        assert parent_map(prov.node(uid)) == {u["first"]: "前提"}


def test_文書を指定しない回答は既定の前提を結ばない(sample):
    uid = sample.ledger("answer", "--origin", "一次回答", "--text", "文書の外の指示")
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(uid)
        assert node.links == []
        assert node.derived is True
        assert node.path == ""


def test_原文の出どころは回答のノードと経緯のログに残る(sample):
    uid = sample.ledger(
        "answer", "--origin", "一次回答", "--text", "原文", "--doc", "docs/rules.md",
        "--verbatim-ref", "audit/host.md 2026-11-30T00:00:00Z",
    )
    with open_provenance(sample.store, sample.repo) as prov:
        assert prov.node(uid).verbatim_ref == "audit/host.md 2026-11-30T00:00:00Z"


@pytest.mark.parametrize(
    "args, message",
    [
        (["register", "--doc", "docs/rules.md", "--origin", "整理", "--text", "親なし"], "親"),
        (["answer", "--origin", "承認", "--text", "対象なし", "--doc", "docs/rules.md"], "対象"),
        (["ask", "--doc", "docs/unknown.md", "--text", "未登録の文書"], "登録されていません"),
        (["answer", "--origin", "一次回答", "--text", "x", "--premise", "QA-zzzzzzzz"], "見つかりません"),
        (["doc", "add", "docs/rules.md"], "すでに登録"),
        (["doc", "add", "docs/missing.md"], "ファイルがありません"),
    ],
)
def test_記録できない指定はエラーになりファイルを保存しない(sample, args, message, capsys):
    before = sorted(path.name for path in sample.store.rglob("*") if path.is_file())
    code = main([*args, "--store", str(sample.store), "--repo", str(sample.repo)])
    assert code == 1
    assert message in capsys.readouterr().err
    assert sorted(path.name for path in sample.store.rglob("*") if path.is_file()) == before


def test_保存場所が無いとコマンドは終了コード1で止まる(tmp_path):
    result = run_ledger("check", cwd=tmp_path)
    assert result.returncode == 1
    assert "provenance" in result.stderr


def test_registerは標準出力にUIDだけを返す(sample):
    result = run_ledger(
        "register", "--doc", "docs/plan.md", "--origin", "補完", "--text", "別の計画",
        "--store", str(sample.store), "--repo", str(sample.repo),
    )
    assert result.returncode == 0, result.stderr
    assert UID_PATTERN.match(result.stdout.strip())
    assert result.stdout.strip().startswith("ST-")


def test_登録した記述の本文は文書にタグが付くまでノードの本文でフィンガープリントを作る(sample):
    uid = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "補完", "--text", "タグ前の文")
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(uid)
        assert prov.body_of(node) == "タグ前の文"
        before = prov.fingerprint(node)

    plan = sample.repo / "docs/plan.md"
    plan.write_text(plan.read_text(encoding="utf-8") + f"\n- タグ前の文 [{uid}]\n", encoding="utf-8")
    with open_provenance(sample.store, sample.repo) as prov:
        assert prov.fingerprint(prov.node(uid)) == before

    plan.write_text(plan.read_text(encoding="utf-8").replace("タグ前の文 [", "書き直した文 ["), encoding="utf-8")
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(uid)
        assert prov.body_of(node) == "書き直した文"
        assert prov.fingerprint(node) != before
        assert node.text == "タグ前の文"


def test_上位の文書が登録されていなければエラーになる(sample, capsys):
    (sample.repo / "docs/extra.md").write_text("- 追加の文書\n", encoding="utf-8")
    code = main(
        ["doc", "add", "docs/extra.md", "--upstream", "docs/other.md",
         "--store", str(sample.store), "--repo", str(sample.repo)]
    )
    assert code == 1
    assert "docs/other.md" in capsys.readouterr().err


def test_存在しないUIDはLedgerErrorになる(sample):
    with open_provenance(sample.store, sample.repo) as prov:
        with pytest.raises(LedgerError):
            prov.node("ST-zzzzzzzz")
