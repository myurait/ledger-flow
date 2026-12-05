import contextlib
import io
import json
import sys
from pathlib import Path

from ledger_flow import inbox
from ledger_flow.config import check_schema, normalize_document_path
from ledger_flow.errors import LedgerError
from ledger_flow.importer import import_documents
from ledger_flow.marks import run_check
from ledger_flow.provenance import open_provenance
from ledger_flow.reports import REPORT_NEEDS_PROPOSAL, REPORT_PENDING
from ledger_flow.store import find_store
from ledger_flow.views import _children_map

MISSING_MESSAGE = "ledgerが入っていないので、出所と因果の記録を行っていない"
WRITE_MATCHER = "Write|Edit|MultiEdit"
EVENTS = {
    "user-prompt-submit": ("UserPromptSubmit", None),
    "post-tool-use": ("PostToolUse", WRITE_MATCHER),
    "stop": ("Stop", None),
}


def hook_command(name):
    """ledger が PATH に無いマシンでは、ユーザーに見える出力で知らせて終了コード 0 で終わる。"""
    missing = json.dumps({"systemMessage": MISSING_MESSAGE}, ensure_ascii=False)
    return (
        f"if command -v ledger >/dev/null 2>&1; then ledger hook {name}; "
        f"else echo '{missing}'; fi"
    )


def install_hooks(repo):
    """repo/.claude/settings.json にフックの行を足す。足した行の数を返す。"""
    path = Path(repo) / ".claude" / "settings.json"
    settings = {}
    if path.is_file():
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise LedgerError(f"{path} が JSON として取得できません: {error}") from None
        if not isinstance(settings, dict):
            raise LedgerError(f"{path} の内容が JSON のオブジェクトではありません")
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise LedgerError(f"{path} の hooks がオブジェクトではありません")
    added = 0
    for name, (event, matcher) in EVENTS.items():
        command = hook_command(name)
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise LedgerError(f"{path} の hooks.{event} が配列ではありません")
        if _has_command(groups, command):
            continue
        group = {"hooks": [{"type": "command", "command": command}]}
        if matcher:
            group = {"matcher": matcher, **group}
        groups.append(group)
        added += 1
    if added:
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return added


def _has_command(groups, command):
    return any(
        isinstance(group, dict)
        and any(isinstance(hook, dict) and hook.get("command") == command for hook in group.get("hooks") or [])
        for group in groups
    )


def run_hook(name, stdin_text):
    """フックの標準出力に出す文字列（無ければ空）を返す。呼び出し側は、常に終了コード 0 で終わる。"""
    try:
        data = json.loads(stdin_text) if stdin_text.strip() else {}
        if not isinstance(data, dict):
            raise LedgerError("標準入力が JSON のオブジェクトではありません")
        cwd = data.get("cwd") or Path.cwd()
        try:
            store = find_store(None, {}, cwd)
        except LedgerError:
            return ""
        try:
            check_schema(store)
        except LedgerError as error:
            return json.dumps({"systemMessage": str(error)}, ensure_ascii=False)
        with contextlib.redirect_stdout(io.StringIO()):
            return _HANDLERS[name](store, data)
    except Exception as error:
        message = f"ledger hook {name} の処理に失敗しました: {error}"
        return json.dumps({"systemMessage": message})


def _user_prompt_submit(store, data):
    inbox.add_prompt(store, data.get("session_id") or "unknown", data.get("prompt") or "")
    return ""


def _post_tool_use(store, data):
    file_path = (data.get("tool_input") or {}).get("file_path")
    if not file_path:
        return ""
    repo = store.parent
    try:
        path = normalize_document_path(file_path, repo)
    except LedgerError:
        return ""
    with open_provenance(store, repo) as prov:
        if not any(entry.get("path") == path for entry in prov.config()["documents"]):
            return ""
        saved = import_documents(prov, [path])
        result = run_check(prov)
        nodes = prov.nodes()
        own = {node.uid for node in nodes.values() if node.path == path}
        children = _children_map(nodes)
    lines = [f"ledger: {path} の取り込みと検査を行いました。"]
    lines += [f"保存: {line}" for line in saved] or ["保存したものはありません。"]
    marks = _related_marks(result.marks, own, children)
    reports = [r for r in result.reports if r["uid"] in own or r["detail"].startswith(f"{path}:")]
    if not marks and not reports:
        lines.append("この文書に関わる印も報告もありません。")
    for mark in marks:
        lines.append(f"失効: {mark['uid']} [{mark['origin'] or '出所なし'}]")
    for report in reports:
        subject = f"{report['uid']} " if report["uid"] else ""
        lines.append(f"報告（{report['kind']}）: {subject}{report['detail']}")
    output = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(lines)}}
    return json.dumps(output)


def _related_marks(marks, own, children):
    """この文書に場所があるノードの印と、それらの下位のノードの印。"""
    related = set(own)
    pending = list(own)
    while pending:
        for child in children.get(pending.pop(), ()):
            if child not in related:
                related.add(child)
                pending.append(child)
    return [mark for mark in marks if mark["uid"] in related]


def _stop(store, data):
    with open_provenance(store, store.parent) as prov:
        result = run_check(prov)
    groups = [
        ("失効したノードがあります。", [mark["uid"] for mark in result.marks]),
        ("親の指定の承認待ちのノードがあります。", [r["uid"] for r in result.reports if r["kind"] == REPORT_PENDING]),
        (
            "ユーザーへの提案が要る仕様があります。",
            [r["uid"] for r in result.reports if r["kind"] == REPORT_NEEDS_PROPOSAL],
        ),
    ]
    lines = []
    for heading, uids in groups:
        if uids:
            lines.append(heading)
            lines += [f"  {uid}" for uid in uids]
    return json.dumps({"systemMessage": "\n".join(lines)}, ensure_ascii=False) if lines else ""


_HANDLERS = {"user-prompt-submit": _user_prompt_submit, "post-tool-use": _post_tool_use, "stop": _stop}


def hook_main(name):
    output = run_hook(name, sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    if output:
        print(output)
    return 0
