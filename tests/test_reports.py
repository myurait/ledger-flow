import json
import shutil

from conftest import run_git
from ledger_flow import journal
from sample import FR1_TEXT, UTTERANCE_DOC, Sample


def snapshot(directory):
    return {str(path.relative_to(directory)): path.read_bytes() for path in sorted(directory.rglob("*")) if path.is_file()}


def by_kind(reports):
    result = {}
    for report in reports:
        assert set(report) == {"kind", "uid", "detail"}
        result.setdefault(report["kind"], []).append(report)
    return result


def log_file(sample):
    return next((sample.store / "log").glob("*.jsonl"))


def test_A4_10_一次回答と承認のノードの本文をファイルの上で変えると原文の変更として報告される(sample):
    u = sample.uids
    sample.edit_node(u["a5"], {"text": "B"})
    sample.edit_node(u["first"], {"text": "別の依頼文"})
    sample.edit_node(u["br1_1"], {"text": "整理のノードの本文は文書に合わせて変わる"})

    _, reports = sample.check()
    found = by_kind(reports)
    assert sorted(report["uid"] for report in found["原文の変更"]) == sorted([u["a5"], u["first"]])
    assert [report["uid"] for report in found["取り込みがまだの記述"]] == [u["br1_1"]]
    assert {"原文の変更", "取り込みがまだの記述"} <= set(found)

    sample.ledger("import")
    _, reports = sample.check()
    assert "原文の変更" in by_kind(reports)
    assert "取り込みがまだの記述" not in by_kind(reports)


def test_A4_10_経緯のログに作成の記録が無い一次回答は原文の変更として報告しない(sample):
    log_file(sample).write_text("", encoding="utf-8")
    run_git(sample.repo, "add", "-A")
    run_git(sample.repo, "commit", "-q", "-m", "ログを空にする")
    _, reports = sample.check()
    assert "原文の変更" not in by_kind(reports)


def test_リンクの先が無い・フィンガープリントが空のリンクを報告する(sample):
    u = sample.uids
    sample.edit_node(u["plan"], {"links": [{"ST-zzzzzzzz": "abc"}]})
    sample.edit_node(u["approval"], {"links": [u["plan"]]})

    _, reports = sample.check()
    links = by_kind(reports)["リンク"]
    assert sorted((report["uid"], report["detail"].split(":")[0]) for report in links) == sorted(
        [
            (u["plan"], "リンクの先のノードがありません"),
            (u["approval"], "リンクのフィンガープリントが空です"),
        ]
    )


def kinds_of(sample, kind):
    return [report["uid"] for report in by_kind(sample.check()[1]).get(kind, [])]


def test_A4_3_承認されていない補完を報告し承認が付いて親の指定が承認されると消える(sample):
    u = sample.uids
    question = sample.ledger("ask", "--doc", "docs/rules.md", "--text", "キーの形式を UUID にするか", "--premise", u["br1_1"])
    sample.approve(question)
    _, reports = sample.check()
    unapproved = by_kind(reports)["承認されていない補完"]
    assert [report["uid"] for report in unapproved] == [question]
    assert "UUID" in unapproved[0]["detail"]

    approval = sample.ledger("answer", "--origin", "承認", "--to", question, "--text", "UUID にする")
    assert kinds_of(sample, "承認されていない補完") == [question]
    assert kinds_of(sample, "親の指定の承認待ち") == [approval]

    sample.approve(approval)
    assert kinds_of(sample, "承認されていない補完") == []


def test_A4_3_一次回答が付いた補完は承認されていない補完から消え一次回答を破棄すると戻る(sample):
    u = sample.uids
    question = sample.ledger("ask", "--doc", "docs/rules.md", "--text", "キーの形式を UUID にするか", "--premise", u["br1_1"])
    sample.approve(question)
    answer = sample.ledger("answer", "--origin", "一次回答", "--to", question, "--text", "UUID にする")
    sample.approve(answer)
    assert kinds_of(sample, "承認されていない補完") == []

    sample.ledger("discard", answer, "--text", "取り消す", "--source", UTTERANCE_DOC)
    assert kinds_of(sample, "承認されていない補完") == [question]


def test_A4_3_承認が破棄された補完は承認されていない補完に戻る(sample):
    u = sample.uids
    sample.ledger("discard", u["approval"], "--text", "取り消す", "--source", UTTERANCE_DOC)
    assert kinds_of(sample, "承認されていない補完") == [u["plan"]]


def test_A4_3_親を持たない補完の記述はユーザーへの提案が要る仕様に出て_承認を記録しただけでは消えず承認のノードのapproveの後に消える(sample):
    path = sample.repo / "docs/plan.md"
    path.write_text(path.read_text(encoding="utf-8") + "\n- 親を指定できない記述\n", encoding="utf-8")
    statement = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "補完", "--text", "親を指定できない記述")

    _, reports = sample.check()
    found = by_kind(reports)
    assert [(r["uid"], r["detail"]) for r in found["ユーザーへの提案が要る仕様"]] == [(statement, "親を指定できない記述")]
    assert "承認されていない補完" not in found

    approval = sample.ledger("answer", "--origin", "承認", "--to", statement, "--text", "この記述でよい")
    assert kinds_of(sample, "ユーザーへの提案が要る仕様") == [statement]
    assert kinds_of(sample, "親の指定の承認待ち") == [approval]

    sample.approve(approval)
    _, reports = sample.check()
    assert "ユーザーへの提案が要る仕様" not in by_kind(reports)
    assert "承認されていない補完" not in by_kind(reports)


def test_A4_3_親を持つ補完の記述は承認されていない補完に出て提案が要る仕様には出ない(sample):
    u = sample.uids
    uid = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "補完", "--parent", u["plan"], "--text", "親のある補完")
    sample.approve(uid)
    found = by_kind(sample.check()[1])
    assert [r["uid"] for r in found["承認されていない補完"]] == [uid]
    assert "ユーザーへの提案が要る仕様" not in found

    approval = sample.ledger("answer", "--origin", "承認", "--to", uid, "--text", "よい")
    assert kinds_of(sample, "承認されていない補完") == [uid]
    sample.approve(approval)
    assert kinds_of(sample, "承認されていない補完") == []


def test_A4_8_ノードのファイルのリンクのフィンガープリントを手で変えると根拠の無い保存し直しとして報告される(sample):
    u = sample.uids
    assert kinds_of(sample, "根拠の無い保存し直し") == []
    sample.edit_node(u["plan"], {"links": [{u["br1_1"]: "abc"}]})
    assert kinds_of(sample, "根拠の無い保存し直し") == [u["plan"]]


def test_A4_8_parents_approvedを手で変えると根拠の無い保存し直しとして報告される(sample):
    u = sample.uids
    approved = sample.edit_node  # noqa: F841
    from ledger_flow.provenance import open_provenance

    with open_provenance(sample.store, sample.repo) as prov:
        original = prov.node(u["plan"]).parents_approved
    sample.edit_node(u["plan"], {"parents_approved": {**original, "ref": "手で書いた出どころ"}})
    found = [r for r in by_kind(sample.check()[1])["根拠の無い保存し直し"]]
    assert [r["uid"] for r in found] == [u["plan"]]
    assert "parents_approved" in found[0]["detail"]

    sample.edit_node(u["plan"], {"parents_approved": original})
    assert kinds_of(sample, "根拠の無い保存し直し") == []


def test_A4_8_approveの行が無いのにparents_approvedがあるノードも報告される(sample):
    uid = sample.ledger("ask", "--text", "親の無い質問")
    sample.edit_node(uid, {"parents_approved": {"ref": "手", "at": "2026-01-01T00:00:00Z", "fingerprint": "x"}})
    assert kinds_of(sample, "根拠の無い保存し直し") == [uid]


def test_A4_11_すべての保存の操作が経緯のログに行を足す(sample):
    u = sample.uids
    requirements = sample.repo / "docs/requirements.md"

    def run_and_count(*args):
        before = len(journal.read_all(sample.store))
        output = sample.ledger(*args)
        assert len(journal.read_all(sample.store)) == before + 1, args
        return output, journal.read_all(sample.store)[-1]

    question, row = run_and_count("ask", "--doc", "docs/rules.md", "--text", "質問")
    assert (row["op"], row["uid"]) == ("ask", question)
    answer, row = run_and_count("answer", "--origin", "承認", "--to", question, "--text", "A")
    assert (row["op"], row["uid"]) == ("answer", answer)
    statement, row = run_and_count(
        "register", "--doc", "docs/requirements.md", "--origin", "整理", "--text", "追加の記述", "--parent", u["first"]
    )
    assert (row["op"], row["uid"]) == ("register", statement)
    requirements.write_text(requirements.read_text(encoding="utf-8") + f"\n- 追加の記述を書き直した [{statement}]\n", encoding="utf-8")
    _, row = run_and_count("import")
    assert (row["op"], row["uid"]) == ("import", statement)
    _, row = run_and_count("approve", statement, "--text", "親でよい", "--source", UTTERANCE_DOC)
    assert (row["op"], row["uid"], row["said"]) == ("approve", statement, "親でよい")
    _, row = run_and_count("discard", statement, "--text", "不要", "--source", UTTERANCE_DOC)
    assert (row["op"], row["uid"], row["said"]) == ("discard", statement, "不要")
    replacement = sample.ledger("answer", "--origin", "一次回答", "--text", "答え直し")
    before = len(journal.read_all(sample.store))
    sample.ledger("answer", "--origin", "承認", "--to", question, "--text", "B", "--source", UTTERANCE_DOC, "--replaces", answer)
    assert len(journal.read_all(sample.store)) == before + 2
    assert replacement


def test_A4_11_ログの行の時刻は行の順に並び追記だけなら報告されない(sample):
    for index in range(5):
        sample.ledger("ask", "--doc", "docs/rules.md", "--text", f"質問{index}")
    for path in (sample.store / "log").glob("*.jsonl"):
        times = [json.loads(line)["ts"] for line in path.read_text(encoding="utf-8").splitlines()]
        assert times == sorted(times)
    _, reports = sample.check()
    assert "経緯のログの変更" not in by_kind(reports)


def test_A4_11_コミット済みのログの行を書き換えると経緯のログの変更として報告される(sample):
    path = log_file(sample)
    text = path.read_text(encoding="utf-8")
    assert FR1_TEXT in text
    path.write_text(text.replace(FR1_TEXT, "書き換えた文", 1), encoding="utf-8")

    _, reports = sample.check()
    changed = by_kind(reports)["経緯のログの変更"]
    assert len(changed) == 1
    assert path.name in changed[0]["detail"] and "書き換え" in changed[0]["detail"]


def test_A4_11_コミット済みのログの行を消すと経緯のログの変更として報告される(sample):
    path = log_file(sample)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(lines[1:]), encoding="utf-8")
    _, reports = sample.check()
    assert len(by_kind(reports)["経緯のログの変更"]) == 1


def test_A4_11_ログのファイルを消すと経緯のログの変更として報告される(sample):
    path = log_file(sample)
    name = path.name
    path.unlink()
    _, reports = sample.check()
    changed = by_kind(reports)["経緯のログの変更"]
    assert len(changed) == 1 and name in changed[0]["detail"] and "消えています" in changed[0]["detail"]


def test_A4_11_行の時刻が行の順に並んでいないと経緯のログの変更として報告される(sample):
    sample.ledger("ask", "--doc", "docs/rules.md", "--text", "質問1")
    sample.ledger("ask", "--doc", "docs/rules.md", "--text", "質問2")
    path = log_file(sample)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[-1], lines[-2] = lines[-2], lines[-1]
    path.write_text("".join(lines), encoding="utf-8")

    _, reports = sample.check()
    changed = by_kind(reports)["経緯のログの変更"]
    assert len(changed) == 1 and "並んでいません" in changed[0]["detail"]


def test_A4_11_gitのリポジトリでなければログのコミット済みの内容との比較は行わない(sample):
    shutil.rmtree(sample.repo / ".git")
    path = log_file(sample)
    path.write_text(path.read_text(encoding="utf-8").replace(FR1_TEXT, "書き換えた文", 1), encoding="utf-8")
    _, reports = sample.check()
    assert "経緯のログの変更" not in by_kind(reports)


def test_A2_9_検査は新しい報告があってもファイルを保存しない(sample, tmp_path):
    u = sample.uids
    (sample.repo / "docs/requirements.md").write_text(
        (sample.repo / "docs/requirements.md").read_text(encoding="utf-8") + "\nタグの無い段落。\n- 登録の無い [ST-qwertyu1]\n",
        encoding="utf-8",
    )
    path = log_file(sample)
    path.write_text(path.read_text(encoding="utf-8").replace(FR1_TEXT, "書き換えた文", 1), encoding="utf-8")
    sample.edit_node(u["a5"], {"text": "B"})

    files_before = snapshot(sample.store)
    status_before = run_git(sample.repo, "status", "--porcelain")
    sample.ledger("check")
    sample.ledger("check", "--json")
    assert snapshot(sample.store) == files_before
    assert run_git(sample.repo, "status", "--porcelain") == status_before


def test_A2_9_検査はクローンの識別子を作らない(sample, tmp_path):
    clone = tmp_path / "fresh"
    run_git(tmp_path, "clone", "-q", str(sample.repo), str(clone))
    fresh = Sample(clone, sample.uids)
    assert not (fresh.store / ".clone-id").exists()
    _, reports = fresh.check()
    assert reports == []
    assert not (fresh.store / ".clone-id").exists()
    assert run_git(clone, "status", "--porcelain") == ""


STAMP = ".claude/tools/data/aidlc-stamp.json"
VERSION = "AI-DLCのバージョン"


def write_stamp(sample, text):
    path = sample.repo / STAMP
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_A7_10_試験済みのバージョンの範囲の中なら報告しない(sample):
    write_stamp(sample, json.dumps({"schemaVersion": 1, "frameworkVersion": "2.11.5", "distribution": "claude"}))
    _, reports = sample.check()
    assert VERSION not in by_kind(reports)


def test_A7_10_試験済みのバージョンの範囲の外なら導入先と試験済みのバージョンを報告する(sample):
    write_stamp(sample, json.dumps({"schemaVersion": 1, "frameworkVersion": "2.12.0"}))
    _, reports = sample.check()
    found = by_kind(reports)[VERSION]
    assert len(found) == 1
    assert found[0]["uid"] == ""
    assert "2.12.0" in found[0]["detail"] and "2.11.5" in found[0]["detail"]

    result = json.loads(sample.ledger("check", "--json"))
    assert [report for report in result["reports"] if report["kind"] == VERSION] == found


def test_A7_10_記録ファイルが無ければ報告しない(sample):
    assert not (sample.repo / STAMP).exists()
    _, reports = sample.check()
    assert VERSION not in by_kind(reports)


def test_A7_10_JSONとして取得できないか_frameworkVersionが無ければその旨を報告する(sample):
    write_stamp(sample, "{壊れた")
    _, reports = sample.check()
    found = by_kind(reports)[VERSION]
    assert len(found) == 1 and "JSON" in found[0]["detail"]

    write_stamp(sample, json.dumps({"schemaVersion": 1}))
    _, reports = sample.check()
    found = by_kind(reports)[VERSION]
    assert len(found) == 1 and "frameworkVersion" in found[0]["detail"]
