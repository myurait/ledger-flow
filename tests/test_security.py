import json

import pytest

from conftest import run_ledger
from ledger_flow.provenance import open_provenance

SECRET = "外のファイルの秘密SECRETXYZ"


@pytest.fixture
def outside(sample, tmp_path):
    """リポジトリの外にあるファイル。plan の記述のタグを付けた行に、秘密の文字列を置く。"""
    path = tmp_path / "outside.md"
    path.write_text(f"- {SECRET} [{sample.uids['plan']}]\n", encoding="utf-8")
    return path


def logs(sample):
    return "".join(path.read_text(encoding="utf-8") for path in (sample.store / "log").glob("*.jsonl"))


def test_文書の取得はリポジトリの外を指すパスを無い文書として扱う(sample, outside):
    (sample.repo / "docs/link.md").symlink_to(outside)
    with open_provenance(sample.store, sample.repo) as prov:
        assert prov.document_text("docs/rules.md") is not None
        assert prov.document_text("../outside.md") is None
        assert prov.document_text(str(outside)) is None
        assert prov.document_text("docs/../../outside.md") is None
        assert prov.document_text("docs/link.md") is None
        assert prov.document_text("") is None
        assert prov.document_text("docs/missing.md") is None
        assert prov.inside_repo("docs/rules.md")
        assert not prov.inside_repo("../outside.md")
        assert not prov.inside_repo(str(outside))


@pytest.mark.parametrize("style", ["relative", "absolute", "symlink"])
def test_ノードのファイルに指定された外のパスの内容は出力にもログにも出ずリンクの報告に出る(sample, outside, style):
    u = sample.uids
    if style == "symlink":
        (sample.repo / "docs/link.md").symlink_to(outside)
        target = "docs/link.md"
    else:
        target = "../outside.md" if style == "relative" else str(outside)
    sample.edit_node(u["plan"], {"location": {"path": target, "tag": f"[{u['plan']}]"}})
    sample.edit_node(u["doc_plan"], {"text": target, "location": {"path": target, "tag": ""}})

    outputs = [
        sample.ledger("check"),
        sample.ledger("check", "--json"),
        sample.ledger("show", u["plan"]),
        sample.ledger("show", u["doc_plan"]),
        sample.ledger("tree", u["br1_1"]),
        sample.ledger("tree", u["approval"], "--up"),
        sample.ledger("ask", "--doc", "docs/rules.md", "--text", "取得したあとの保存", "--premise", u["plan"]),
        sample.ledger("answer", "--origin", "承認", "--to", u["plan"], "--text", "x"),
    ]
    for command in (("docs",), ("import",)):
        result = run_ledger(*command, "--store", str(sample.store), "--repo", str(sample.repo))
        outputs.append(result.stdout + result.stderr)
    for output in outputs:
        assert SECRET not in output
    assert SECRET not in logs(sample)

    _, reports = sample.check()
    links = [report for report in reports if report["kind"] == "リンク"]
    assert {report["uid"] for report in links} == {u["plan"], u["doc_plan"]}
    assert all("リポジトリの外" in report["detail"] for report in links)


def test_設定ファイルの対象の文書が外を指すときは取り込みがエラーになり内容は出ない(sample, outside):
    config = sample.store / "config.yml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("documents:", f"documents:\n- path: {outside}\n  upstream: []"),
        encoding="utf-8",
    )
    result = run_ledger("import", "--store", str(sample.store), "--repo", str(sample.repo))
    assert result.returncode == 1
    assert SECRET not in result.stdout + result.stderr

    checked = run_ledger("check", "--json", "--store", str(sample.store), "--repo", str(sample.repo))
    assert checked.returncode == 0
    assert SECRET not in checked.stdout
    assert json.loads(checked.stdout)["reports"] is not None
