import json

import pytest

from conftest import run_git, run_ledger
from ledger_flow.provenance import open_provenance
from ledger_flow.records import set_node_state
from sample import FR1_TEXT
from test_marks import NEW_FR1_TEXT, rewrite_fr1, snapshot

MARK_LABEL = "覆される可能性あり"


def tree(sample, uid, *options):
    return json.loads(sample.ledger("tree", uid, *options, "--json"))["root"]


def descendants(entry):
    found = []
    for child in entry["children"]:
        found.append(child["uid"])
        found.extend(descendants(child))
    return found


def find(entry, uid):
    if entry["uid"] == uid:
        return entry
    for child in entry["children"]:
        hit = find(child, uid)
        if hit:
            return hit
    return None


def line_of(text, uid):
    return next(line for line in text.splitlines() if uid in line.split(" [")[0])


def test_A3_1_選んだノードから下のツリーが出る(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    root = tree(sample, u["fr1"])

    assert root["uid"] == u["fr1"]
    assert {child["uid"] for child in root["children"]} == {u["q5"], u["a5"]}
    q5 = find(root, u["q5"])
    assert [child["uid"] for child in q5["children"]] == [u["a5"]]
    assert set(descendants(root)) == {u["q5"], u["a5"], u["br1_1"], u["plan"], u["approval"]}
    assert descendants(root).count(u["a5"]) == 2
    chain = find(find(find(find(root, u["a5"]), u["br1_1"]), u["plan"]), u["approval"])
    assert chain["children"] == []

    text = sample.ledger("tree", u["fr1"])
    lines = text.splitlines()
    assert lines[0].startswith(f"{u['fr1']} [整理] {NEW_FR1_TEXT}")
    assert any(line.startswith("├─ ") for line in lines)
    assert any(line.startswith("└─ ") for line in lines)
    assert any(line.startswith("│  └─ ") for line in lines)


def test_A3_1_選んだノードから上のツリーが出る(sample):
    u = sample.uids
    root = tree(sample, u["approval"], "--up")

    assert root["uid"] == u["approval"]
    assert {child["uid"] for child in root["children"]} == {u["plan"], u["doc_rules"]}
    assert set(descendants(root)) == {
        u["plan"], u["doc_rules"], u["br1_1"], u["a5"], u["q5"], u["fr1"], u["doc_requirements"], u["first"],
    }
    assert [child["uid"] for child in find(root, u["fr1"])["children"]] == [u["first"]]
    assert find(root, u["first"])["children"] == []

    text = sample.ledger("tree", u["approval"], "--up")
    assert text.splitlines()[0].startswith(f"{u['approval']} [承認] この計画でよい。")


def test_A3_1_文書のノードを選ぶと下は文書を親に持つノードと属する記述になる(sample):
    u = sample.uids
    root = tree(sample, u["doc_requirements"])
    assert {child["uid"] for child in root["children"]} == {u["fr1"], u["a5"]}
    assert root["unit"] == "文書"
    assert root["text"] == "docs/requirements.md"

    line = sample.ledger("tree", u["doc_requirements"]).splitlines()[0]
    assert line == f"{u['doc_requirements']} [文書] docs/requirements.md"


def test_A3_1_同じ枝で同じノードに戻ったらそこで止める(sample):
    u = sample.uids
    a5_file = sample.store / "QA" / f"{u['a5']}.yml"
    a5_file.write_text(a5_file.read_text(encoding="utf-8").replace("links:\n", f"links:\n- {u['approval']}: ''\n", 1), encoding="utf-8")

    root = tree(sample, u["a5"])
    assert root["repeated"] is False
    approval = find(root, u["approval"])
    back = approval["children"][0]
    assert (back["uid"], back["repeated"], back["children"]) == (u["a5"], True, [])
    assert sum("（この枝で既出）" in line for line in sample.ledger("tree", u["a5"]).splitlines()) == 1


def test_A3_1_存在しないUIDは実行できないエラーになる(sample):
    result = run_ledger("tree", "ST-zzzzzzzz", "--store", str(sample.store), "--repo", str(sample.repo))
    assert result.returncode == 1
    assert "ノードが見つかりません" in result.stderr


def test_A3_2_ノードごとに出所と印の有無が出る(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    text = sample.ledger("tree", u["approval"], "--up")

    expected_origin = {
        "approval": "承認", "plan": "補完", "br1_1": "整理", "a5": "承認", "q5": "補完", "fr1": "整理", "first": "一次回答",
        "doc_rules": "文書", "doc_requirements": "文書",
    }
    for key, origin in expected_origin.items():
        assert f"{u[key]} [{origin}]" in text, key

    marked = {"approval", "plan", "br1_1", "a5", "q5", "doc_rules"}
    for key in expected_origin:
        assert (MARK_LABEL in line_of(text, u[key])) is (key in marked), key

    assert f"前提の{u['fr1']}が改定された" in line_of(text, u["q5"])
    ancestor_ids = "、".join(sorted([u["a5"], u["q5"]]))
    assert f"祖先の{ancestor_ids}の印が解消されていない" in line_of(text, u["br1_1"])

    by_uid = {}
    stack = [tree(sample, u["approval"], "--up")]
    while stack:
        entry = stack.pop()
        by_uid[entry["uid"]] = entry
        stack.extend(entry["children"])
    assert by_uid[u["a5"]]["origin"] == "承認"
    assert by_uid[u["a5"]]["mark"]["kind"] == "親が改定された"
    assert by_uid[u["fr1"]]["mark"] is None


def test_A3_2_置き換え済みのノードは出所の後ろに状態が出る(sample):
    u = sample.uids
    with open_provenance(sample.store, sample.repo) as prov:
        set_node_state(prov, u["a5"], "取り下げ")
    text = sample.ledger("tree", u["br1_1"], "--up")
    assert f"{u['a5']} [承認・取り下げ]" in text
    assert f"{u['br1_1']} [整理]" in text


def test_A3_2_長い本文は切り文書の記述は現在の文を出す(sample):
    u = sample.uids
    long_text = "とても長い質問の文。" * 20
    long_uid = sample.ledger("ask", "--doc", "docs/rules.md", "--text", long_text)
    line = sample.ledger("tree", long_uid)
    assert line.endswith("…")
    assert "\n" not in line
    assert len(line) < len(long_text)

    rewrite_fr1(sample.repo)
    assert f"{u['fr1']} [整理] {NEW_FR1_TEXT}" in sample.ledger("tree", u["fr1"])
    assert FR1_TEXT not in sample.ledger("tree", u["fr1"])


def test_A3_3_印の理由に記録した時点の文と現在の文が並ぶ(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    text = sample.ledger("show", u["a5"])

    block = text.split("  親:\n")[1].split("  印:")[0]
    assert f"{u['fr1']}（前提）\n      記録した時点: {FR1_TEXT}\n      現在: {NEW_FR1_TEXT}" in block
    reasons = text.split("  印:")[1]
    assert f"親が改定された: {u['fr1']}（前提）\n      記録した時点: {FR1_TEXT}\n      現在: {NEW_FR1_TEXT}" in reasons
    assert f"祖先の印が解消されていない: {u['q5']}" in reasons

    data = json.loads(sample.ledger("show", u["a5"], "--json"))
    reason = next(item for item in data["mark"]["reasons"] if item["kind"] == "親が改定された" and item["parent"] == u["fr1"])
    assert (reason["recorded_text"], reason["current_text"]) == (FR1_TEXT, NEW_FR1_TEXT)


def test_A3_3_祖先の印の理由は祖先のUIDが出る(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    text = sample.ledger("show", u["br1_1"])
    assert "印: 覆される可能性あり（祖先の印が解消されていない）" in text
    assert f"祖先の印が解消されていない: {u['a5']}" in text


def test_A3_3_親が文書のノードのときは文ではなく文書のパスと記録した時点のコミットが出る(sample):
    u = sample.uids
    head = run_git(sample.repo, "rev-parse", "HEAD").strip()
    after_commit = sample.ledger("answer", "--origin", "一次回答", "--text", "コミットの後の回答", "--doc", "docs/rules.md")
    rewrite_fr1(sample.repo)

    committed = sample.ledger("show", after_commit)
    assert f"{u['doc_requirements']}（前提） 文書 docs/requirements.md（記録した時点のコミット {head[:7]}）" in committed
    assert f"親が改定された: {u['doc_requirements']}（前提）文書 docs/requirements.md（記録した時点のコミット {head[:7]}）" in committed

    uncommitted = sample.ledger("show", u["a5"])
    assert f"{u['doc_requirements']}（前提） 文書 docs/requirements.md（記録した時点のコミットなし）" in uncommitted

    data = json.loads(sample.ledger("show", after_commit, "--json"))
    parent = next(item for item in data["parents"] if item["uid"] == u["doc_requirements"])
    assert parent["path"] == "docs/requirements.md"
    assert parent["recorded_commit"] == head
    assert "recorded_text" not in parent and "current_text" not in parent


def test_A3_3_ノードの詳細に出所から経緯までが出る(sample):
    u = sample.uids
    data = json.loads(sample.ledger("show", u["fr1"], "--json"))
    assert data["uid"] == u["fr1"]
    assert (data["origin"], data["unit"], data["state"]) == ("整理", "記述", "有効")
    assert data["location"] == {"path": "docs/requirements.md", "tag": f"[{u['fr1']}]"}
    assert data["text"] == FR1_TEXT
    assert data["recorded_at"]
    assert [parent["uid"] for parent in data["parents"]] == [u["first"]]
    assert data["mark"] is None
    assert data["children"] == sorted([u["q5"], u["a5"]])
    assert [row["op"] for row in data["journal"]] == ["register"]
    assert data["journal"][0]["ts"].endswith("Z")

    text = sample.ledger("show", u["fr1"])
    for label in ("出所: 整理", "単位: 記述", "状態: 有効", "場所: docs/requirements.md", "原文の出どころ:", "記録の時刻:", "本文:", "印: なし", "経緯:"):
        assert label in text, label
    assert f"子: {', '.join(sorted([u['q5'], u['a5']]))}" in text
    assert "register" in text

    verbatim = sample.ledger(
        "answer", "--origin", "一次回答", "--text", "原文", "--verbatim-ref", "audit/x.md 2026-11-30", "--doc", "docs/rules.md"
    )
    assert "原文の出どころ: audit/x.md 2026-11-30" in sample.ledger("show", verbatim)


def test_A3_4_文書ごとに印の有無と承認されていない補完が出る(sample):
    u = sample.uids
    unapproved = sample.ledger("ask", "--doc", "docs/rules.md", "--text", "キーの形式を UUID にするか", "--premise", u["fr1"])
    rewrite_fr1(sample.repo)

    data = json.loads(sample.ledger("docs", "--json"))
    by_path = {entry["path"]: entry for entry in data["documents"]}
    assert list(by_path) == ["docs/requirements.md", "docs/rules.md", "docs/plan.md"]

    assert by_path["docs/requirements.md"]["marked"] == []
    assert by_path["docs/rules.md"]["marked"] == sorted([u["q5"], u["a5"], u["br1_1"], unapproved])
    assert by_path["docs/plan.md"]["marked"] == sorted([u["plan"], u["approval"]])
    assert by_path["docs/rules.md"]["document"] == u["doc_rules"]
    assert by_path["docs/rules.md"]["upstream"] == ["docs/requirements.md"]

    assert [item["uid"] for item in by_path["docs/rules.md"]["unapproved_supplements"]] == [unapproved]
    assert by_path["docs/requirements.md"]["unapproved_supplements"] == []
    assert by_path["docs/plan.md"]["unapproved_supplements"] == []

    text = sample.ledger("docs")
    assert "文書 docs/requirements.md" in text
    assert "覆される可能性のあるノード: なし" in text
    assert f"覆される可能性のあるノード: あり（{', '.join(by_path['docs/plan.md']['marked'])}）" in text
    assert f"{unapproved} キーの形式を UUID にするか" in text


def test_A3_4_承認の対象でなくなった補完や取り下げた承認は承認されていない補完に出る(sample):
    u = sample.uids
    before = json.loads(sample.ledger("docs", "--json"))
    assert all(entry["unapproved_supplements"] == [] for entry in before["documents"])

    with open_provenance(sample.store, sample.repo) as prov:
        set_node_state(prov, u["approval"], "取り下げ")
        set_node_state(prov, u["a5"], "置き換え済み")
    after = {entry["path"]: entry for entry in json.loads(sample.ledger("docs", "--json"))["documents"]}
    assert [item["uid"] for item in after["docs/plan.md"]["unapproved_supplements"]] == [u["plan"]]
    assert [item["uid"] for item in after["docs/rules.md"]["unapproved_supplements"]] == [u["q5"]]

    with open_provenance(sample.store, sample.repo) as prov:
        set_node_state(prov, u["q5"], "取り下げ")
    later = {entry["path"]: entry for entry in json.loads(sample.ledger("docs", "--json"))["documents"]}
    assert later["docs/rules.md"]["unapproved_supplements"] == []


COMMANDS = [
    ("tree", "{fr1}"),
    ("tree", "{approval}", "--up"),
    ("show", "{a5}"),
    ("docs",),
]


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("edited", [False, True])
def test_表示のコマンドの前後でprovenanceのファイルとgitの状態が変わらない(sample, edited, as_json):
    if edited:
        rewrite_fr1(sample.repo)
    files_before = snapshot(sample.store)
    status_before = run_git(sample.repo, "status", "--porcelain")

    for command in COMMANDS:
        args = [part.format(**sample.uids) for part in command]
        sample.ledger(*args, *(["--json"] if as_json else []))

    assert snapshot(sample.store) == files_before
    assert run_git(sample.repo, "status", "--porcelain") == status_before


def test_表示のコマンドは出力が日本語で終了コードは0になる(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    for command in COMMANDS:
        args = [part.format(**u) for part in command]
        result = run_ledger(*args, "--store", str(sample.store), "--repo", str(sample.repo))
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip()
    result = run_ledger("tree", u["fr1"], "--store", str(sample.store), "--repo", str(sample.repo))
    assert MARK_LABEL in result.stdout
