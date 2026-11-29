import json
import shutil

from conftest import run_git
from ledger_flow import journal
from sample import FR1_TEXT, Sample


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


def test_A4_7_一次回答と承認のノードの本文をファイルの上で変えると原文の変更として報告される(sample):
    u = sample.uids
    sample.edit_node(u["a5"], {"text": "B"})
    sample.edit_node(u["first"], {"text": "別の依頼文"})
    sample.edit_node(u["br1_1"], {"text": "整理のノードの本文は文書に合わせて変わる"})

    _, reports = sample.check()
    found = by_kind(reports)
    assert sorted(report["uid"] for report in found["原文の変更"]) == sorted([u["a5"], u["first"]])
    assert [report["uid"] for report in found["取り込みがまだの記述"]] == [u["br1_1"]]
    assert set(found) == {"原文の変更", "取り込みがまだの記述"}

    sample.ledger("import")
    _, reports = sample.check()
    assert set(by_kind(reports)) == {"原文の変更"}


def test_A4_7_経緯のログに作成の記録が無い一次回答は原文の変更として報告しない(sample):
    log_file(sample).write_text("", encoding="utf-8")
    run_git(sample.repo, "add", "-A")
    run_git(sample.repo, "commit", "-q", "-m", "ログを空にする")
    _, reports = sample.check()
    assert "原文の変更" not in by_kind(reports)


def test_A4_リンクの先が無い・フィンガープリントが空のリンクを報告する(sample):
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


def test_A4_承認されていない補完を報告し承認が付くと消える(sample):
    u = sample.uids
    question = sample.ledger("ask", "--doc", "docs/rules.md", "--text", "キーの形式を UUID にするか", "--premise", u["br1_1"])
    _, reports = sample.check()
    unapproved = by_kind(reports)["承認されていない補完"]
    assert [report["uid"] for report in unapproved] == [question]
    assert "UUID" in unapproved[0]["detail"]

    sample.ledger("answer", "--origin", "承認", "--to", question, "--text", "UUID にする")
    _, reports = sample.check()
    assert "承認されていない補完" not in by_kind(reports)


def test_A4_承認が取り下げられた補完は承認されていない補完に戻る(sample):
    u = sample.uids
    sample.withdraw(u["approval"])
    _, reports = sample.check()
    assert [report["uid"] for report in by_kind(reports)["承認されていない補完"]] == [u["plan"]]


def test_A4_8_すべての保存の操作が経緯のログに行を足す(sample):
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
    _, row = run_and_count("resolve", statement, "--keep", "--ai-reason", "変わらない")
    assert (row["op"], row["uid"], row["basis"]) == ("resolve", statement, "変わらない")
    replacement = sample.ledger("answer", "--origin", "一次回答", "--text", "答え直し")
    _, row = run_and_count("resolve", answer, "--replaced-by", replacement)
    assert row["after"]["replaced_by"] == replacement
    _, row = run_and_count("resolve", question, "--withdraw", "--ai-reason", "不要になった")
    assert row["after"]["state"] == "取り下げ"


def test_A4_8_ログの行の時刻は行の順に並び追記だけなら報告されない(sample):
    for index in range(5):
        sample.ledger("ask", "--doc", "docs/rules.md", "--text", f"質問{index}")
    for path in (sample.store / "log").glob("*.jsonl"):
        times = [json.loads(line)["ts"] for line in path.read_text(encoding="utf-8").splitlines()]
        assert times == sorted(times)
    _, reports = sample.check()
    assert "経緯のログの変更" not in by_kind(reports)


def test_A4_8_コミット済みのログの行を書き換えると経緯のログの変更として報告される(sample):
    path = log_file(sample)
    text = path.read_text(encoding="utf-8")
    assert FR1_TEXT in text
    path.write_text(text.replace(FR1_TEXT, "書き換えた文", 1), encoding="utf-8")

    _, reports = sample.check()
    changed = by_kind(reports)["経緯のログの変更"]
    assert len(changed) == 1
    assert path.name in changed[0]["detail"] and "書き換え" in changed[0]["detail"]


def test_A4_8_コミット済みのログの行を消すと経緯のログの変更として報告される(sample):
    path = log_file(sample)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(lines[1:]), encoding="utf-8")
    _, reports = sample.check()
    assert len(by_kind(reports)["経緯のログの変更"]) == 1


def test_A4_8_ログのファイルを消すと経緯のログの変更として報告される(sample):
    path = log_file(sample)
    name = path.name
    path.unlink()
    _, reports = sample.check()
    changed = by_kind(reports)["経緯のログの変更"]
    assert len(changed) == 1 and name in changed[0]["detail"] and "消えています" in changed[0]["detail"]


def test_A4_8_行の時刻が行の順に並んでいないと経緯のログの変更として報告される(sample):
    sample.ledger("ask", "--doc", "docs/rules.md", "--text", "質問1")
    sample.ledger("ask", "--doc", "docs/rules.md", "--text", "質問2")
    path = log_file(sample)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[-1], lines[-2] = lines[-2], lines[-1]
    path.write_text("".join(lines), encoding="utf-8")

    _, reports = sample.check()
    changed = by_kind(reports)["経緯のログの変更"]
    assert len(changed) == 1 and "並んでいません" in changed[0]["detail"]


def test_A4_8_gitのリポジトリでなければログのコミット済みの内容との比較は行わない(sample):
    shutil.rmtree(sample.repo / ".git")
    path = log_file(sample)
    path.write_text(path.read_text(encoding="utf-8").replace(FR1_TEXT, "書き換えた文", 1), encoding="utf-8")
    _, reports = sample.check()
    assert "経緯のログの変更" not in by_kind(reports)


def test_A4_検査は新しい報告があってもファイルを保存しない(sample, tmp_path):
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


def test_A4_検査はクローンの識別子を作らない(sample, tmp_path):
    clone = tmp_path / "fresh"
    run_git(tmp_path, "clone", "-q", str(sample.repo), str(clone))
    fresh = Sample(clone, sample.uids)
    assert not (fresh.store / ".clone-id").exists()
    _, reports = fresh.check()
    assert reports == []
    assert not (fresh.store / ".clone-id").exists()
    assert run_git(clone, "status", "--porcelain") == ""
