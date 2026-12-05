import json

import pytest

from conftest import run_git, run_ledger
from sample import FR1_TEXT, UTTERANCE_DOC
from test_marks import NEW_FR1_TEXT, rewrite_fr1, snapshot

MARK_LABEL = "失効"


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
    assert [child["uid"] for child in root["children"]] == [u["plan"]]
    assert set(descendants(root)) == {u["plan"], u["br1_1"], u["a5"], u["q5"], u["fr1"], u["first"]}
    assert [child["uid"] for child in find(root, u["fr1"])["children"]] == [u["first"]]
    assert find(root, u["first"])["children"] == []

    text = sample.ledger("tree", u["approval"], "--up")
    assert text.splitlines()[0].startswith(f"{u['approval']} [承認] この計画でよい。")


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


def test_存在しないUIDは実行できないエラーになる(sample):
    result = run_ledger("tree", "ST-zzzzzzzz", "--store", str(sample.store), "--repo", str(sample.repo))
    assert result.returncode == 1
    assert "ノードが見つかりません" in result.stderr


def test_A3_2_ノードごとに出所と印の有無と承認待ちが出る(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    text = sample.ledger("tree", u["approval"], "--up")

    expected_origin = {
        "approval": "承認", "plan": "補完", "br1_1": "整理", "a5": "承認", "q5": "補完", "fr1": "整理", "first": "一次回答",
    }
    for key, origin in expected_origin.items():
        assert f"{u[key]} [{origin}]" in text, key

    marked = {"approval", "plan", "br1_1", "a5", "q5"}
    for key in expected_origin:
        assert (MARK_LABEL in line_of(text, u[key])) is (key in marked), key
        assert ("承認待ち" in line_of(text, u[key])) is (key == "fr1"), key

    assert line_of(text, u["q5"]).endswith("⚠ 失効")
    assert line_of(text, u["fr1"]).endswith("承認待ち")

    by_uid = {}
    stack = [tree(sample, u["approval"], "--up")]
    while stack:
        entry = stack.pop()
        by_uid[entry["uid"]] = entry
        stack.extend(entry["children"])
    assert by_uid[u["a5"]]["origin"] == "承認"
    assert by_uid[u["a5"]]["mark"]["reasons"]
    assert by_uid[u["fr1"]]["mark"] is None
    assert by_uid[u["fr1"]]["pending"] is True and by_uid[u["a5"]]["pending"] is False
    assert "unit" not in by_uid[u["a5"]]


def test_A3_2_破棄したノードは出所の後ろに破棄が出る(sample):
    u = sample.uids
    sample.ledger("discard", u["a5"], "--text", "破棄", "--source", UTTERANCE_DOC)
    text = sample.ledger("tree", u["br1_1"], "--up")
    assert f"{u['a5']} [承認・破棄]" in text
    assert f"{u['br1_1']} [整理]" in text


def test_長い本文は切り文書の記述は現在の文を出す(sample):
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


def test_A3_3_印の理由に原因と記録した時点の文と現在の文が並ぶ(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    text = sample.ledger("show", u["a5"])

    block = text.split("  親:\n")[1].split("  印:")[0]
    assert f"{u['fr1']}（前提）\n      記録した時点: {FR1_TEXT}\n      現在: {NEW_FR1_TEXT}" in block
    reasons = text.split("  印:")[1]
    assert f"改定された上位: {u['fr1']}（前提）理由: 本文の改定\n      記録した時点: {FR1_TEXT}\n      現在: {NEW_FR1_TEXT}" in reasons
    assert u["q5"] not in reasons

    data = json.loads(sample.ledger("show", u["a5"], "--json"))
    reason = next(item for item in data["mark"]["reasons"] if item["parent"] == u["fr1"])
    assert (reason["cause"], reason["recorded_text"], reason["current_text"]) == ("本文の改定", FR1_TEXT, NEW_FR1_TEXT)


def test_A3_3_下位として失効したノードの印には理由が付かない(sample):
    u = sample.uids
    rewrite_fr1(sample.repo)
    text = sample.ledger("show", u["br1_1"])
    assert "印: 失効\n" in text
    assert "改定された上位" not in text
    assert json.loads(sample.ledger("show", u["br1_1"], "--json"))["mark"]["reasons"] == []


def test_A3_5_親の指定の承認の出どころと時刻と承認待ちが出る(sample):
    u = sample.uids
    data = json.loads(sample.ledger("show", u["a5"], "--json"))
    assert set(data["parents_approved"]) == {"ref", "at"}
    assert data["parents_approved"]["ref"] == UTTERANCE_DOC
    assert data["pending"] is False
    text = sample.ledger("show", u["a5"])
    assert f"親の指定の承認: {data['parents_approved']['at']}（{UTTERANCE_DOC}）" in text
    assert "承認待ち" not in text

    fresh = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", u["plan"], "--text", "次の計画")
    data = json.loads(sample.ledger("show", fresh, "--json"))
    assert (data["parents_approved"], data["pending"]) == (None, True)
    text = sample.ledger("show", fresh)
    assert "親の指定の承認: なし" in text and "  承認待ち" in text

    assert json.loads(sample.ledger("show", u["first"], "--json"))["pending"] is False
    assert "親の指定の承認" not in sample.ledger("show", u["first"])


def test_ノードの詳細に出所から経緯までが出る(sample):
    u = sample.uids
    data = json.loads(sample.ledger("show", u["fr1"], "--json"))
    assert data["uid"] == u["fr1"]
    assert (data["origin"], data["state"]) == ("整理", "有効")
    assert "unit" not in data
    assert data["location"] == {"path": "docs/requirements.md", "tag": f"[{u['fr1']}]"}
    assert data["text"] == FR1_TEXT
    assert data["recorded_at"]
    assert [parent["uid"] for parent in data["parents"]] == [u["first"]]
    assert data["mark"] is None
    assert data["children"] == sorted([u["q5"], u["a5"]])
    assert [row["op"] for row in data["journal"]] == ["register", "approve"]
    assert data["journal"][0]["ts"].endswith("Z")

    text = sample.ledger("show", u["fr1"])
    for label in ("出所: 整理", "状態: 有効", "場所: docs/requirements.md", "原文の出どころ:", "記録の時刻:", "本文:", "印: なし", "経緯:"):
        assert label in text, label
    assert f"子: {', '.join(sorted([u['q5'], u['a5']]))}" in text
    assert "register" in text

    verbatim = sample.ledger(
        "answer", "--origin", "一次回答", "--text", "原文", "--verbatim-ref", "audit/x.md 2026-11-30", "--doc", "docs/rules.md"
    )
    assert "原文の出どころ: audit/x.md 2026-11-30" in sample.ledger("show", verbatim)


def test_A3_4_文書ごとに失効と承認待ちと提案が要る仕様と承認されていない補完と導入前の記述の数が出る(sample):
    u = sample.uids
    sample.ledger("ask", "--doc", "docs/rules.md", "--text", "キーの形式を UUID にするか", "--premise", u["fr1"])
    plan = sample.repo / "docs/plan.md"
    plan.write_text(plan.read_text(encoding="utf-8") + "\n- 親を指定できない記述\n", encoding="utf-8")
    sample.ledger("register", "--doc", "docs/plan.md", "--origin", "補完", "--text", "親を指定できない記述")
    rewrite_fr1(sample.repo)

    data = json.loads(sample.ledger("docs", "--json"))
    by_path = {entry["path"]: entry for entry in data["documents"]}
    assert list(by_path) == ["docs/requirements.md", "docs/rules.md", "docs/plan.md"]
    counts = lambda entry: {key: value for key, value in entry.items() if key != "path"}  # noqa: E731
    assert counts(by_path["docs/requirements.md"]) == {
        "marked": 0, "pending_approval": 1, "needs_proposal": 0, "unapproved_supplements": 0, "baseline_statements": 0,
    }
    assert counts(by_path["docs/rules.md"]) == {
        "marked": 3, "pending_approval": 1, "needs_proposal": 0, "unapproved_supplements": 1, "baseline_statements": 0,
    }
    assert counts(by_path["docs/plan.md"]) == {
        "marked": 2, "pending_approval": 0, "needs_proposal": 1, "unapproved_supplements": 0, "baseline_statements": 0,
    }

    text = sample.ledger("docs")
    assert "文書 docs/rules.md" in text
    assert "  失効したノード: 3" in text
    assert "  親の指定の承認待ちのノード: 1" in text
    assert "  ユーザーへの提案が要る仕様: 1" in text
    assert "  承認されていない補完: 1" in text
    assert "  出所の記録なし（導入前）の記述: 0" in text
    assert "失効したノード: あり" not in text and "失効したノード: なし" not in text


def test_A3_4_承認を破棄した補完は承認されていない補完に数えられる(sample):
    u = sample.uids
    sample.ledger("discard", u["approval"], "--text", "破棄", "--source", UTTERANCE_DOC)
    by_path = {entry["path"]: entry for entry in json.loads(sample.ledger("docs", "--json"))["documents"]}
    assert by_path["docs/plan.md"]["unapproved_supplements"] == 1
    assert by_path["docs/rules.md"]["unapproved_supplements"] == 0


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


def test_A3_3_親が2つとも変わったノードの印の理由に親ごとの原因が両方出る(sample):
    from test_marks import add_statement

    u = sample.uids
    revised = add_statement(sample, u["fr1"], "改定される親")
    dropped = add_statement(sample, u["fr1"], "破棄される親")
    child = sample.ledger(
        "answer", "--origin", "承認", "--to", revised, "--premise", dropped, "--doc", "docs/rules.md", "--text", "子の承認",
        "--verbatim-ref", "audit/test.md#1",
    )
    sample.approve(revised, dropped, child)
    assert sample.check() == ({}, [])

    rules = sample.repo / "docs/rules.md"
    rules.write_text(rules.read_text(encoding="utf-8").replace("改定される親", "改定された親"), encoding="utf-8")
    sample.ledger("import")
    sample.ledger("discard", dropped, "--text", "破棄", "--source", UTTERANCE_DOC)

    text = sample.ledger("show", child)
    reasons = text.split("  印:")[1]
    assert f"改定された上位: {revised}（対象）理由: 本文の改定\n      記録した時点: 改定される親\n      現在: 改定された親" in reasons
    assert f"改定された上位: {dropped}（前提）理由: 破棄" in reasons

    data = json.loads(sample.ledger("show", child, "--json"))
    assert {(item["parent"], item["role"], item["cause"]) for item in data["mark"]["reasons"]} == {
        (revised, "対象", "本文の改定"),
        (dropped, "前提", "破棄"),
    }
    check_text = sample.ledger("check")
    assert "理由: 本文の改定" in check_text and "理由: 破棄" in check_text
