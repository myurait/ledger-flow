import argparse
import json
import os
import sys
from pathlib import Path

from ledger_flow import __version__, inbox, records, views
from ledger_flow.aidlc import import_record
from ledger_flow.errors import LedgerError
from ledger_flow.hooks import EVENTS, hook_main, install_hooks
from ledger_flow.importer import import_documents
from ledger_flow.init_store import init_store
from ledger_flow.marks import run_check
from ledger_flow.provenance import open_provenance
from ledger_flow.store import find_store, target_store
from ledger_flow.vocab import APPROVAL, ORGANIZED, PRIMARY, SUPPLEMENT

STORE_HELP = "ノードの保存場所のパス（既定は、上へたどって最初に見つかる provenance/）"
REPO_HELP = "対象のリポジトリの根（既定は保存場所の親）"


def _add_location(parser):
    parser.add_argument("--store", help=STORE_HELP)
    parser.add_argument("--repo", help=REPO_HELP)


def _add_list(parser, name, help_text):
    parser.add_argument(name, nargs="+", action="extend", default=[], metavar="UID", help=help_text)


def _add_utterance(parser, what):
    parser.add_argument("--text", help=f"{what}の原文。--prompt と合わせると、原文の中の抜粋")
    parser.add_argument("--prompt", type=int, help="発言の置き場所の発言の番号。本文は発言の原文になる")
    parser.add_argument("--session", help="発言のセッションの識別子（既定は最も新しいセッション）")
    parser.add_argument("--source", help="発言の原文が残っている文書のパス（リポジトリの中のファイル）。--text と合わせて指定する")
    _add_location(parser)


def _utterance(args, prov):
    text, ref = args.text, None
    if args.prompt is not None:
        text, ref = inbox.verbatim_text(prov.store, args.prompt, args.session, args.text)
    elif text is None or not args.source:
        raise LedgerError("--prompt か、--text と --source の両方が要ります")
    if not text.strip():
        raise LedgerError("ユーザーの発言の原文が空です。保存しません")
    if args.source:
        ref = records._verbatim_source(prov, args.source, text)
    return text, ref


def build_parser():
    parser = argparse.ArgumentParser(prog="ledger", description="文書の出所と因果を記録するツール")
    commands = parser.add_subparsers(dest="command", required=True, metavar="コマンド")

    commands.add_parser("version", help="バージョンを表示する")

    init = commands.add_parser("init", help="ノードの保存場所を作る")
    init.add_argument("--store", help="ノードの保存場所のパス（既定は ./provenance）")
    init.add_argument("--repo", help=REPO_HELP)
    init.add_argument("--hooks", action="store_true", help="対象のリポジトリの .claude/settings.json にフックの行を足す")

    doc = commands.add_parser("doc", help="対象の文書を扱う")
    doc_commands = doc.add_subparsers(dest="doc_command", required=True, metavar="操作")
    doc_add = doc_commands.add_parser("add", help="対象の文書の一覧に文書を足す")
    doc_add.add_argument("path", help="文書のパス（リポジトリの根からの相対パス）")
    _add_location(doc_add)

    ask = commands.add_parser("ask", help="質問・提案（補完のノード）を登録する")
    ask.add_argument("--doc", help="質問が属する文書のパス（AI-DLC の質問ファイルの質問には付けない）")
    ask.add_argument("--text", required=True, help="質問・提案の文")
    _add_list(ask, "--premise", "前提にしたノードのUID")
    _add_location(ask)

    answer = commands.add_parser("answer", help="回答・承認のノードを保存する")
    answer.add_argument("--origin", required=True, choices=[PRIMARY, APPROVAL], help="一次回答か承認")
    answer.add_argument("--text", help="回答・承認の文（発言の原文）。--prompt と合わせると、原文の中の抜粋")
    answer.add_argument("--prompt", type=int, help="発言の置き場所の発言の番号。本文は発言の原文になる")
    answer.add_argument("--session", help="発言のセッションの識別子（既定は最も新しいセッション）")
    _add_list(answer, "--to", "答えた対象のUID")
    _add_list(answer, "--premise", "前提にしたノードのUID")
    answer.add_argument("--doc", help="回答が出た文書のパス")
    answer.add_argument("--verbatim-ref", help="原文の出どころ")
    answer.add_argument("--said-at", help="導入前の回答・承認の、発言の時点（ISO 8601 の日付か日時）")
    answer.add_argument("--source", help="発言の原文が残っている文書のパス（リポジトリの中のファイル）")
    answer.add_argument("--replaces", metavar="UID", help="答え直しの、置き換える旧い回答のUID")
    _add_location(answer)

    hook = commands.add_parser("hook", help="Claude Code のフックから起動される")
    hook.add_argument("event", choices=sorted(EVENTS), metavar="イベント")

    prompts = commands.add_parser("prompts", help="発言の置き場所の発言の一覧を表示する")
    prompts.add_argument("--session", help="セッションの識別子（既定は最も新しいセッション）")
    prompts.add_argument("--json", action="store_true", help="JSON で出す")
    _add_location(prompts)

    baseline = commands.add_parser("baseline", help="導入の時点を扱う")
    baseline_commands = baseline.add_subparsers(dest="baseline_command", required=True, metavar="操作")
    baseline_set = baseline_commands.add_parser("set", help="導入の時点のコミットを設定ファイルに保存する")
    baseline_set.add_argument("commit", nargs="?", help="導入の時点のコミット（既定は現在のコミット）")
    _add_location(baseline_set)

    register = commands.add_parser("register", help="記述のノードを登録して UID を返す")
    register.add_argument("--doc", required=True, help="記述を書く文書のパス")
    register.add_argument("--origin", required=True, choices=[ORGANIZED, SUPPLEMENT], help="整理か補完")
    register.add_argument("--text", required=True, help="記述の文")
    _add_list(register, "--parent", "親にするノードのUID")
    _add_location(register)

    import_ = commands.add_parser("import", help="文書の記述を取り込み、ノードの本文を文書に合わせる")
    import_.add_argument("paths", nargs="*", metavar="文書のパス", help="取り込む文書（既定は対象の文書のすべて）")
    _add_location(import_)

    aidlc = commands.add_parser("aidlc", help="AI-DLC の記録を扱う")
    aidlc_commands = aidlc.add_subparsers(dest="aidlc_command", required=True, metavar="操作")
    aidlc_import = aidlc_commands.add_parser("import", help="AI-DLC の記録から、質問・回答・ゲートの承認のノードを保存する")
    aidlc_import.add_argument("--record", required=True, help="AI-DLC の 1 つの intent の記録ディレクトリ")
    _add_location(aidlc_import)

    adopt = commands.add_parser("adopt", help="導入前の記述をノードにして、文書の記述にタグを付ける")
    adopt.add_argument("path", help="文書のパス")
    adopt.add_argument("--text", help="ノードにする導入前の記述の本文（既定は、その文書の導入前の記述のすべて）")
    _add_location(adopt)

    approve = commands.add_parser("approve", help="ノードの親の指定を承認する（失効したノードは再有効化する）")
    _add_utterance(approve, "承認したユーザーの発言")
    approve.add_argument("uids", nargs="+", metavar="UID", help="承認するノードのUID")

    discard = commands.add_parser("discard", help="ノードを破棄する")
    _add_utterance(discard, "破棄を求めたユーザーの発言")
    discard.add_argument("uids", nargs="+", metavar="UID", help="破棄するノードのUID")
    discard.add_argument("--replaced-by", metavar="UID", help="置き換え先のノードのUID（破棄するノードが 1 つのときだけ）")

    check = commands.add_parser("check", help="印を計算し、出所の形を検査する")
    check.add_argument("--json", action="store_true", help="JSON で出す")
    _add_location(check)

    tree = commands.add_parser("tree", help="選んだノードから下（--up なら上）のツリーを表示する")
    tree.add_argument("uid", metavar="UID", help="ツリーの根にするノードのUID")
    tree.add_argument("--up", action="store_true", help="親をたどる上のツリーを出す")
    tree.add_argument("--json", action="store_true", help="JSON で出す")
    _add_location(tree)

    show = commands.add_parser("show", help="ノードの詳細を表示する")
    show.add_argument("uid", metavar="UID", help="ノードのUID")
    show.add_argument("--json", action="store_true", help="JSON で出す")
    _add_location(show)

    docs = commands.add_parser("docs", help="文書ごとの、印・承認待ち・提案が要る仕様・承認されていない補完の数を表示する")
    docs.add_argument("--json", action="store_true", help="JSON で出す")
    _add_location(docs)
    return parser


def run(args):
    if args.command == "version":
        print(f"ledger-flow {__version__}")
    elif args.command == "init":
        _run_init(args)
    elif args.command == "hook":
        return hook_main(args.event)
    elif args.command == "prompts":
        _run_prompts(args)
    else:
        store = find_store(args.store, os.environ)
        repo = Path(args.repo) if args.repo else None
        with open_provenance(store, repo) as prov:
            _run_with_provenance(args, prov)


def _run_init(args):
    store = target_store(args.store, os.environ)
    repo = Path(args.repo) if args.repo else None
    created = init_store(store, repo)
    if created:
        print(f"ノードの保存場所を作りました: {store}")
        for name in created:
            print(f"  作成: {name}")
    else:
        print(f"ノードの保存場所はすでにあります: {store}")
    if args.hooks:
        added = install_hooks(repo or store.parent)
        print("フックの行を足しました。" if added else "フックの行はすでにあります。")


def _run_prompts(args):
    store = find_store(args.store, os.environ)
    session, rows = inbox.list_prompts(store, args.session)
    if args.json:
        print(json.dumps({"session": session, "prompts": rows}, ensure_ascii=False, indent=2))
        return
    print(f"セッション: {session}")
    for row in rows:
        first = (row["text"].strip().splitlines() or [""])[0]
        head = first if len(first) <= 60 else first[:60] + "…"
        print(f"{row['id']}  {row['ts']}  {head}")


def _run_with_provenance(args, prov):
    if args.command == "doc":
        print(f"文書を登録しました: {records.doc_add(prov, args.path)}")
    elif args.command == "ask":
        print(records.ask(prov, args.text, args.premise, args.doc))
    elif args.command == "answer":
        text, ref = args.text, args.verbatim_ref
        if args.prompt is not None:
            text, source = inbox.verbatim_text(prov.store, args.prompt, args.session, args.text)
            ref = ref or source
        elif args.text is None:
            raise LedgerError("--text か --prompt のどちらかが要ります")
        if args.replaces and args.prompt is None and not args.source:
            raise LedgerError("--replaces には、--prompt か --source が要ります")
        if not text.strip():
            raise LedgerError("回答・承認の本文が空です。保存しません")
        print(
            records.answer(
                prov, args.origin, text, args.to, args.premise, args.doc, ref,
                said_at=args.said_at, source=args.source, replaces=args.replaces,
            )
        )
    elif args.command == "baseline":
        print(f"導入の時点のコミットを保存しました: {records.baseline_set(prov, args.commit)}")
    elif args.command == "register":
        print(records.register(prov, args.doc, args.origin, args.text, args.parent))
    elif args.command == "import":
        lines = import_documents(prov, args.paths)
        print("\n".join(lines) if lines else "保存したものはありません。")
    elif args.command == "aidlc":
        lines = import_record(prov, args.record)
        print("\n".join(lines) if lines else "保存したものはありません。")
    elif args.command == "adopt":
        print("\n".join(records.adopt(prov, args.path, args.text)) or "ノードにしたものはありません。")
    elif args.command == "approve":
        text, ref = _utterance(args, prov)
        print("\n".join(records.approve(prov, args.uids, text, ref)))
    elif args.command == "discard":
        text, ref = _utterance(args, prov)
        print("\n".join(records.discard(prov, args.uids, text, ref, args.replaced_by)))
    elif args.command == "check":
        result = run_check(prov)
        print(result.to_json() if args.json else result.format_text())
    elif args.command == "tree":
        data = views.tree(prov, args.uid, up=args.up)
        print(views.to_json(data) if args.json else views.format_tree(data))
    elif args.command == "show":
        data = views.show(prov, args.uid)
        print(views.to_json(data) if args.json else views.format_show(data))
    elif args.command == "docs":
        data = views.documents(prov)
        print(views.to_json(data) if args.json else views.format_documents(data))


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return run(args) or 0
    except LedgerError as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 1
