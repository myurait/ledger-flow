import argparse
import os
import sys
from pathlib import Path

from ledger_flow import __version__
from ledger_flow.errors import LedgerError
from ledger_flow.init_store import init_store
from ledger_flow.store import target_store


def build_parser():
    parser = argparse.ArgumentParser(prog="ledger", description="文書の出所と因果を記録するツール")
    commands = parser.add_subparsers(dest="command", required=True, metavar="コマンド")

    commands.add_parser("version", help="バージョンを表示する")

    init = commands.add_parser("init", help="ノードの保存場所を作る")
    init.add_argument("--store", help="ノードの保存場所のパス（既定は ./provenance）")
    init.add_argument("--repo", help="対象のリポジトリの根（既定は保存場所の親）")
    return parser


def run(args):
    if args.command == "version":
        print(f"ledger-flow {__version__}")
    elif args.command == "init":
        store = target_store(args.store, os.environ)
        repo = Path(args.repo) if args.repo else None
        created = init_store(store, repo)
        if created:
            print(f"ノードの保存場所を作りました: {store}")
            for name in created:
                print(f"  作成: {name}")
        else:
            print(f"ノードの保存場所はすでにあります: {store}")


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        run(args)
    except LedgerError as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 1
    return 0
