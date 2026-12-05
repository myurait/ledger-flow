import re

import pytest
import yaml

from conftest import run_ledger
from ledger_flow.cli import main
from ledger_flow.errors import LedgerError
from ledger_flow.provenance import open_provenance
from sample import FIRST_REQUEST, FR1_TEXT, Q5_TEXT, Sample, ledger

UID_PATTERN = re.compile(r"^(QA|ST)-[a-z][a-z0-9]{7}$")


def parent_map(node):
    return {uid: role for uid, role in node.roles.items()}


def test_A2_1_回答のノードは指定した対象と前提だけを親に持ち記録の時点のフィンガープリントが入る(sample):
    u = sample.uids
    uid = sample.ledger(
        "answer", "--origin", "承認", "--to", u["q5"], "--premise", u["fr1"], "--doc", "docs/rules.md", "--text", "B"
    )
    with open_provenance(sample.store, sample.repo) as prov:
        answer = prov.node(uid)
        assert answer.origin == "承認"
        assert answer.state == "有効"
        assert answer.path == "docs/rules.md"
        assert answer.text == "B"
        assert answer.derived is False
        assert answer.parents_approved == {}
        assert parent_map(answer) == {u["q5"]: "対象", u["fr1"]: "前提"}

        expected = {
            u["q5"]: prov.fingerprint(prov.node(u["q5"])),
            u["fr1"]: prov.fingerprint(prov.node(u["fr1"])),
        }
        assert dict(answer.links) == expected
        assert all(expected.values())

        data = yaml.safe_load(open(answer.item.path, encoding="utf-8"))
        assert {key: value for link in data["links"] for key, value in link.items()} == expected
        assert "unit" not in data and "basis_for" not in data


def test_A2_1_質問は前提を結び前提が無ければ親を持たない補完になる(sample):
    u = sample.uids
    with open_provenance(sample.store, sample.repo) as prov:
        asked = prov.node(u["q5"])
        assert (asked.origin, asked.path, asked.text) == ("補完", "docs/rules.md", Q5_TEXT)
        assert parent_map(asked) == {u["fr1"]: "前提"}
        assert asked.derived is False

    alone = sample.ledger("ask", "--doc", "docs/rules.md", "--text", "前提のない提案")
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(alone)
        assert node.links == []
        assert node.derived is True


def test_A4_2_記述の登録は整理の親を前提で結びタグを返したUIDにする(sample):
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


def test_UIDは接頭辞と8文字の名前で払い出される(sample):
    for key, uid in sample.uids.items():
        assert UID_PATTERN.match(uid), (key, uid)
    assert len(set(sample.uids.values())) == len(sample.uids)


def test_A4_4_文書の登録は対象の文書の一覧に足すだけでノードも経緯のログの行も作らない(git_repo):
    from ledger_flow import journal

    store = git_repo / "provenance"
    sample = Sample(git_repo, {})
    ledger("init", "--store", store, "--repo", git_repo)
    (git_repo / "doc.md").write_text("- 記述\n", encoding="utf-8")
    assert sample.ledger("doc", "add", "doc.md") == "文書を登録しました: doc.md"

    config = yaml.safe_load((store / "config.yml").read_text(encoding="utf-8"))
    assert config["schema"] == 2
    assert config["documents"] == [{"path": "doc.md"}]
    assert journal.read_all(store) == []
    with open_provenance(store, git_repo) as prov:
        assert prov.nodes() == {}


def test_A2_2_親は指定したノードだけで同じ文書の回答や承認を自動では結ばない(sample):
    first = sample.ledger("answer", "--origin", "一次回答", "--text", "補足の指示", "--doc", "docs/rules.md")
    second = sample.ledger("answer", "--origin", "一次回答", "--text", "さらに補足", "--doc", "docs/rules.md")
    with open_provenance(sample.store, sample.repo) as prov:
        for uid in (first, second):
            node = prov.node(uid)
            assert node.links == []
            assert node.derived is True
            assert node.path == "docs/rules.md"


def test_A2_2_文書を指定しない回答も親を持たず場所も持たない(sample):
    uid = sample.ledger("answer", "--origin", "一次回答", "--text", "文書の外の指示")
    with open_provenance(sample.store, sample.repo) as prov:
        node = prov.node(uid)
        assert node.links == []
        assert node.derived is True
        assert node.path == ""


def test_A2_3_記録の直後の親を持つノードは親の指定が承認されていない(sample):
    u = sample.uids
    uid = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--text", "新しい計画", "--parent", u["plan"])
    with open_provenance(sample.store, sample.repo) as prov:
        assert prov.node(uid).parents_approved == {}
        assert prov.is_pending(prov.node(uid))
        assert not prov.is_pending(prov.node(u["plan"]))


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


def test_A4_2_registerは標準出力にUIDだけを返す(sample):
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


def test_存在しないUIDはLedgerErrorになる(sample):
    with open_provenance(sample.store, sample.repo) as prov:
        with pytest.raises(LedgerError):
            prov.node("ST-zzzzzzzz")


def test_A2_2_同じ文書に登録した2つめの記述の親は指定したノードだけで1つめの記述を結ばない(sample):
    u = sample.uids
    rules = sample.repo / "docs/rules.md"
    rules.write_text(rules.read_text(encoding="utf-8") + "\n- 1つめの記述\n- 2つめの記述\n", encoding="utf-8")
    first = sample.ledger("register", "--doc", "docs/rules.md", "--origin", "整理", "--parent", u["fr1"], "--text", "1つめの記述")
    second = sample.ledger("register", "--doc", "docs/rules.md", "--origin", "整理", "--parent", u["a5"], "--text", "2つめの記述")
    with open_provenance(sample.store, sample.repo) as prov:
        assert prov.node(first).path == prov.node(second).path == "docs/rules.md"
        assert parent_map(prov.node(first)) == {u["fr1"]: "前提"}
        assert parent_map(prov.node(second)) == {u["a5"]: "前提"}
        assert first not in parent_map(prov.node(second))
        assert [uid for uid, _ in prov.node(second).links] == [u["a5"]]
