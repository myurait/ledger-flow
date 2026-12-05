import json
import os
import shutil
import stat
import subprocess

from conftest import run_ledger
from sample import FR1_TEXT, UTTERANCE_DOC

MISSING = "ledgerが入っていないので、出所と因果の記録を行っていない"


def payload(cwd, event, **fields):
    return json.dumps({"session_id": "sess-1", "cwd": str(cwd), "hook_event_name": event, **fields})


def hook(name, cwd, event, **fields):
    return run_ledger("hook", name, cwd=cwd, input=payload(cwd, event, **fields))


def prompt(cwd, text, session="sess-1"):
    result = run_ledger(
        "hook", "user-prompt-submit", cwd=cwd,
        input=payload(cwd, "UserPromptSubmit", session_id=session, prompt=text),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


def init_with_hooks(git_repo):
    result = run_ledger("init", "--hooks", cwd=git_repo)
    assert result.returncode == 0, result.stderr
    return json.loads((git_repo / ".claude" / "settings.json").read_text(encoding="utf-8"))


def test_A5_1_初期化のコマンドがsettings_jsonにフックの行を足す(git_repo):
    settings = init_with_hooks(git_repo)
    hooks = settings["hooks"]
    assert set(hooks) == {"UserPromptSubmit", "PostToolUse", "Stop"}
    commands = {}
    for event, groups in hooks.items():
        assert len(groups) == 1
        assert [hook["type"] for hook in groups[0]["hooks"]] == ["command"]
        commands[event] = groups[0]["hooks"][0]["command"]
    assert hooks["PostToolUse"][0]["matcher"] == "Write|Edit|MultiEdit"
    assert "matcher" not in hooks["UserPromptSubmit"][0]
    assert "matcher" not in hooks["Stop"][0]
    assert "ledger hook user-prompt-submit" in commands["UserPromptSubmit"]
    assert "ledger hook post-tool-use" in commands["PostToolUse"]
    assert "ledger hook stop" in commands["Stop"]


def test_A5_1_既存の設定のほかの欄と既存のフックを変えない(git_repo):
    existing = {
        "permissions": {"allow": ["Bash(ls)"]},
        "env": {"A": "1"},
        "hooks": {
            "PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}],
            "SessionStart": [{"hooks": [{"type": "command", "command": "echo start"}]}],
        },
    }
    (git_repo / ".claude").mkdir()
    (git_repo / ".claude" / "settings.json").write_text(json.dumps(existing), encoding="utf-8")

    settings = init_with_hooks(git_repo)
    assert settings["permissions"] == existing["permissions"]
    assert settings["env"] == existing["env"]
    assert settings["hooks"]["SessionStart"] == existing["hooks"]["SessionStart"]
    post = settings["hooks"]["PostToolUse"]
    assert post[0] == existing["hooks"]["PostToolUse"][0]
    assert len(post) == 2


def test_A5_1_2回実行してもフックの行が増えない(git_repo):
    first = init_with_hooks(git_repo)
    text = (git_repo / ".claude" / "settings.json").read_text(encoding="utf-8")
    second = init_with_hooks(git_repo)
    assert first == second
    assert (git_repo / ".claude" / "settings.json").read_text(encoding="utf-8") == text


def test_初期化はgitignoreにinboxの行も足す(git_repo):
    run_ledger("init", cwd=git_repo)
    assert "provenance/.inbox/" in (git_repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert not (git_repo / ".claude").exists()


def test_A5_1_壊れたsettings_jsonはエラーにして変えない(git_repo):
    (git_repo / ".claude").mkdir()
    broken = git_repo / ".claude" / "settings.json"
    broken.write_text("{ broken", encoding="utf-8")
    result = run_ledger("init", "--hooks", cwd=git_repo)
    assert result.returncode == 1
    assert broken.read_text(encoding="utf-8") == "{ broken"


def test_A5_2_発言の原文がフックで保存される(sample):
    prompt(sample.repo, "検索はタスク単位にしたい。\n2行目")
    prompt(sample.repo, "もう1つの発言")
    lines = (sample.store / ".inbox" / "sess-1.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines]
    assert [row["id"] for row in rows] == [1, 2]
    assert rows[0]["text"] == "検索はタスク単位にしたい。\n2行目"
    assert rows[0]["session_id"] == "sess-1"
    assert rows[0]["ts"]


def test_A5_2_発言の原文が一次回答のノードの本文になる(sample):
    original = "検索はタスク単位にしたい。\n2行目"
    prompt(sample.repo, original)
    uid = sample.ledger("answer", "--origin", "一次回答", "--prompt", "1", "--doc", "docs/requirements.md")
    shown = json.loads(sample.ledger("show", uid, "--json"))
    assert shown["text"] == original
    assert "sess-1" in json.dumps(shown, ensure_ascii=False)
    assert sample.check()[1] == []


def test_A5_2_抜粋が回答や承認のノードの本文になる(sample):
    prompt(sample.repo, "この計画でよい。ただし来週にしたい。")
    uid = sample.ledger(
        "answer", "--origin", "承認", "--to", sample.uids["plan"], "--prompt", "1", "--text", "この計画でよい。",
    )
    assert json.loads(sample.ledger("show", uid, "--json"))["text"] == "この計画でよい。"


def test_A5_2_抜粋が原文に無いときはエラーで保存しない(sample):
    prompt(sample.repo, "この計画でよい。")
    before = sorted(p.name for p in (sample.store / "QA").iterdir())
    error = sample.ledger_error(
        "answer", "--origin", "承認", "--to", sample.uids["plan"], "--prompt", "1", "--text", "別の文",
    )
    assert "原文" in error
    assert sorted(p.name for p in (sample.store / "QA").iterdir()) == before


def test_A5_2_存在しない発言の番号はエラー(sample):
    prompt(sample.repo, "発言")
    assert "発言 5" in sample.ledger_error("answer", "--origin", "一次回答", "--prompt", "5")


def test_A5_2_sessionを指定しなければ最も新しいファイルを使う(sample):
    prompt(sample.repo, "古い発言", session="old")
    prompt(sample.repo, "新しい発言", session="new")
    new = sample.ledger("answer", "--origin", "一次回答", "--prompt", "1")
    assert json.loads(sample.ledger("show", new, "--json"))["text"] == "新しい発言"
    old = sample.ledger("answer", "--origin", "一次回答", "--prompt", "1", "--session", "old")
    assert json.loads(sample.ledger("show", old, "--json"))["text"] == "古い発言"


def test_A5_2_textだけの指定は従来どおり(sample):
    uid = sample.ledger("answer", "--origin", "一次回答", "--text", "そのまま")
    assert json.loads(sample.ledger("show", uid, "--json"))["text"] == "そのまま"
    assert "--text か --prompt" in sample.ledger_error("answer", "--origin", "一次回答")


def test_A5_3_対象の文書の保存後に取り込みと検査が動き結果が返る(sample):
    document = sample.repo / "docs" / "requirements.md"
    document.write_text(
        document.read_text(encoding="utf-8").replace(FR1_TEXT, "検索の単位はタスクとコメントにする。"),
        encoding="utf-8",
    )
    result = hook("post-tool-use", sample.repo, "PostToolUse", tool_name="Edit", tool_input={"file_path": str(document)})
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "PostToolUse"
    context = output["additionalContext"]
    assert sample.uids["fr1"] in context
    assert "本文を文書に合わせて保存しました" in context
    assert "失効" in context
    assert sample.uids["q5"] in context
    assert json.loads(sample.ledger("show", sample.uids["fr1"], "--json"))["text"] == "検索の単位はタスクとコメントにする。"


def test_A5_3_対象でないファイルでは何も出ない(sample):
    other = sample.repo / "README.md"
    other.write_text("# readme\n\n本文\n", encoding="utf-8")
    for path in (other, sample.repo.parent / "elsewhere.md"):
        result = hook("post-tool-use", sample.repo, "PostToolUse", tool_name="Write", tool_input={"file_path": str(path)})
        assert result.returncode == 0, result.stderr
        assert result.stdout == ""
    result = hook("post-tool-use", sample.repo, "PostToolUse", tool_name="Write", tool_input={})
    assert result.stdout == ""


def test_A5_3_タグの無い記述が報告に出る(sample):
    document = sample.repo / "docs" / "plan.md"
    document.write_text(document.read_text(encoding="utf-8") + "\n新しい段落。\n", encoding="utf-8")
    result = hook("post-tool-use", sample.repo, "PostToolUse", tool_name="Write", tool_input={"file_path": str(document)})
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "タグの無い記述" in context
    assert "新しい段落。" in context


def test_A5_5_ledgerが無いマシンではフックの行が表示して終了コード0(git_repo):
    hooks = init_with_hooks(git_repo)["hooks"]
    env = {"PATH": "/usr/bin:/bin"}
    assert shutil.which("ledger", path=env["PATH"]) is None
    for event, groups in hooks.items():
        command = groups[0]["hooks"][0]["command"]
        result = subprocess.run(["sh", "-c", command], env=env, input="{}", capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {"systemMessage": MISSING}


def test_A5_5_ledgerが入っているマシンではhookを起動する(git_repo, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "ledger"
    fake.write_text('#!/bin/sh\necho "ran $@"\n', encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    hooks = init_with_hooks(git_repo)["hooks"]
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin"}
    ran = []
    for groups in hooks.values():
        command = groups[0]["hooks"][0]["command"]
        result = subprocess.run(["sh", "-c", command], env=env, capture_output=True, text=True)
        assert result.returncode == 0
        ran.append(result.stdout.strip())
    assert sorted(ran) == ["ran hook post-tool-use", "ran hook stop", "ran hook user-prompt-submit"]


def test_フックはノードの保存場所が無ければ何も出さず終了コード0(tmp_path):
    for name in ("user-prompt-submit", "post-tool-use", "stop"):
        result = run_ledger("hook", name, cwd=tmp_path, input=payload(tmp_path, "X", prompt="x"))
        assert result.returncode == 0
        assert result.stdout == ""


def test_フックはcwdから上へたどって保存場所を探す(sample):
    nested = sample.repo / "docs"
    prompt(nested, "下のディレクトリから")
    assert (sample.store / ".inbox" / "sess-1.jsonl").is_file()


def test_フックの処理が失敗しても内容を表示して終了コード0(sample):
    (sample.store / "config.yml").write_text("documents: [", encoding="utf-8")
    document = sample.repo / "docs" / "plan.md"
    result = hook("post-tool-use", sample.repo, "PostToolUse", tool_name="Write", tool_input={"file_path": str(document)})
    assert result.returncode == 0
    assert "処理に失敗しました" in json.loads(result.stdout)["systemMessage"]
    broken_input = run_ledger("hook", "stop", cwd=sample.repo, input="not json")
    assert broken_input.returncode == 0
    assert "処理に失敗しました" in json.loads(broken_input.stdout)["systemMessage"]


def test_A5_4_stopは失効と承認待ちと提案が要る仕様のUIDを表示し終了コード0で終わる(sample):
    u = sample.uids
    document = sample.repo / "docs" / "requirements.md"
    document.write_text(
        document.read_text(encoding="utf-8").replace(FR1_TEXT, "検索の単位はタスクとコメントにする。"),
        encoding="utf-8",
    )
    plan = sample.repo / "docs" / "plan.md"
    plan.write_text(plan.read_text(encoding="utf-8") + "\n- 親を指定できない記述\n", encoding="utf-8")
    proposal = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "補完", "--text", "親を指定できない記述")
    pending = sample.ledger("register", "--doc", "docs/plan.md", "--origin", "整理", "--parent", u["plan"], "--text", "承認前")

    result = hook("stop", sample.repo, "Stop", stop_hook_active=False)
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)
    assert set(output) == {"systemMessage"}
    sections = output["systemMessage"].split("\n")
    marked, waiting, needs = (
        sections[sections.index(head) + 1 :]
        for head in ("失効したノードがあります。", "親の指定の承認待ちのノードがあります。", "ユーザーへの提案が要る仕様があります。")
    )
    assert f"  {u['q5']}" in marked[: marked.index("親の指定の承認待ちのノードがあります。")]
    assert f"  {u['fr1']}" in waiting and f"  {pending}" in waiting
    assert needs == [f"  {proposal}"]


def test_A5_4_stopは印が無ければ何も出さない(sample):
    result = hook("stop", sample.repo, "Stop", stop_hook_active=True)
    assert result.returncode == 0
    assert result.stdout == ""


def test_promptsは発言の一覧を番号と時刻と冒頭で出す(sample):
    prompt(sample.repo, "最初の発言\n2行目")
    prompt(sample.repo, "次の発言")
    out = sample.ledger("prompts")
    lines = out.splitlines()
    assert lines[0] == "セッション: sess-1"
    assert lines[1].startswith("1  ") and lines[1].endswith("最初の発言")
    assert lines[2].startswith("2  ") and lines[2].endswith("次の発言")
    assert "2行目" not in out
    assert json.loads(sample.ledger("prompts", "--json"))["prompts"][1]["text"] == "次の発言"
    assert "セッションがありません" in sample.ledger_error("prompts", "--session", "none")


def test_A5_6_schema_1の保存場所では保存の操作がエラーになりhookは文を表示して終了コード0で終わる(sample):
    config = sample.store / "config.yml"
    config.write_text(config.read_text(encoding="utf-8").replace("schema: 2", "schema: 1"), encoding="utf-8")
    u = sample.uids
    before = {str(p): p.read_bytes() for p in sorted(sample.store.rglob("*")) if p.is_file()}
    message = "保存場所のスキーマが古い。作り直しが要る"

    for args in (
        ["ask", "--text", "質問"],
        ["answer", "--origin", "一次回答", "--text", "答え"],
        ["register", "--doc", "docs/plan.md", "--origin", "補完", "--text", "記述"],
        ["doc", "add", "docs/plan.md"],
        ["approve", u["q5"], "--text", "破棄", "--source", UTTERANCE_DOC],
        ["discard", u["q5"], "--text", "破棄", "--source", UTTERANCE_DOC],
        ["adopt", "docs/plan.md"],
        ["import"],
        ["check"],
    ):
        assert message in sample.ledger_error(*args), args

    for name in ("user-prompt-submit", "post-tool-use", "stop"):
        result = hook(name, sample.repo, "X", prompt="x", tool_input={"file_path": str(sample.repo / "docs/plan.md")})
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {"systemMessage": message}
    assert {str(p): p.read_bytes() for p in sorted(sample.store.rglob("*")) if p.is_file()} == before


def test_リンクをたどって自分に戻る経路が検査に出る(sample):
    q5, a5 = sample.uids["q5"], sample.uids["a5"]
    sample.edit_node(q5, {"links": [{a5: "abc"}]})
    _, reports = sample.check()
    loops = [r for r in reports if r["kind"] == "リンク" and "自分に戻ります" in r["detail"]]
    assert {r["uid"] for r in loops} == {q5, a5}
    assert q5 in next(r for r in loops if r["uid"] == q5)["detail"]


def test_循環が無ければリンクの報告は増えない(sample):
    _, reports = sample.check()
    assert not [r for r in reports if "自分に戻ります" in r["detail"]]


def test_保存場所が無いとき通常のコマンドは終了コード1(tmp_path):
    result = run_ledger("prompts", cwd=tmp_path, env={**os.environ, "LEDGER_STORE": ""})
    assert result.returncode == 1
