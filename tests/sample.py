"""見本のデータ。最初の依頼から計画までの 7 つのノードを作り、親の指定を承認する。"""

import contextlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

from conftest import run_git
from ledger_flow.cli import main
from ledger_flow.statements import split_statements

APPROVE_TEXT = "親の指定でよい。"
UTTERANCE_DOC = "docs/utterances.md"
APPROVE_REF = UTTERANCE_DOC
FIRST_REQUEST ="検索は、タスクをまとめて扱えるようにしたい。"
FR1_TEXT = "検索の単位はタスクとする。"
Q5_TEXT = "Q5 選択肢A: 検索結果はタスクごとに出す。"
BR_TEXT = "タスクごとに一意のキーを持つ。"
PLAN_TEXT = "キーの列を足すマイグレーションを作る。"

DOCUMENTS = {
    "docs/requirements.md": f"# 要件\n\n## 機能要件\n\n- {FR1_TEXT}\n",
    "docs/rules.md": f"# 業務ルール\n\n- {BR_TEXT}\n",
    "docs/plan.md": f"# 計画\n\n- {PLAN_TEXT}\n",
    UTTERANCE_DOC: "# 発言の記録\n\n"
    + "".join(
        f"- {line}\n"
        for line in (
            APPROVE_TEXT,
            "この親でよい",
            "この計画でよい。",
            "破棄してよい",
            "破棄",
            "取り消す",
            "親でよい",
            "不要",
            "答え直す",
            "答え直しの発言",
            "B",
            "C",
            "答え直し",
        )
    ),
}


def ledger(*args):
    """コマンドを同じプロセスで実行し、標準出力を返す。失敗したら例外にする。"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(arg) for arg in args])
    assert code == 0, err.getvalue()
    return out.getvalue().strip()


def ledger_error(*args):
    """コマンドを同じプロセスで実行し、終了コード 1 で失敗することを確認して、標準エラー出力を返す。"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(arg) for arg in args])
    assert code == 1, out.getvalue()
    return err.getvalue()


@dataclass
class Sample:
    repo: Path
    uids: dict

    @property
    def store(self):
        return self.repo / "provenance"

    def ledger(self, *args):
        return ledger(*args, "--store", self.store, "--repo", self.repo)

    def ledger_error(self, *args):
        return ledger_error(*args, "--store", self.store, "--repo", self.repo)

    def check(self):
        """検査の結果を、印の UID ごとの辞書と、報告の一覧にして返す。"""
        result = json.loads(self.ledger("check", "--json"))
        return {mark["uid"]: mark for mark in result["marks"]}, result["reports"]

    def approve(self, *uids):
        """uids の親の指定を、1 つの発言で承認する。標準出力の UID の並びを返す。"""
        return self.ledger("approve", *uids, "--text", APPROVE_TEXT, "--source", APPROVE_REF).split()

    def edit_node(self, uid, attributes):
        """ノードのファイルの属性を、ツールを通さずに書き換える。"""
        from ledger_flow.provenance import open_provenance

        with open_provenance(self.store, self.repo) as prov:
            item = prov.node(uid).item
            item.load()
            item.set_attributes(attributes)

    def origin_of(self, uid):
        from ledger_flow.provenance import open_provenance

        with open_provenance(self.store, self.repo) as prov:
            return prov.node(uid).origin

    def moved_to(self, repo):
        return Sample(Path(repo), self.uids)


def tag_statement(document, body, uid):
    """文書の、本文が body の記述の末尾に、UID のタグを付けて保存する。"""
    text = document.read_text(encoding="utf-8")
    lines = text.split("\n")
    statement = next(item for item in split_statements(text) if item.body == body)
    line = lines[statement.end].rstrip()
    if statement.kind == "表の行":
        line = line[:-1].rstrip() + f" [{uid}] |"
    else:
        line += f" [{uid}]"
    lines[statement.end] = line
    document.write_text("\n".join(lines), encoding="utf-8")


def build_sample(repo):
    repo.mkdir(parents=True, exist_ok=True)
    run_git(repo, "init", "-q")
    for name, content in DOCUMENTS.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(content, encoding="utf-8")

    sample = Sample(repo, {})
    ledger("init", "--store", sample.store, "--repo", repo)
    sample.ledger("doc", "add", "docs/requirements.md")
    sample.ledger("doc", "add", "docs/rules.md")
    sample.ledger("doc", "add", "docs/plan.md")
    uids = sample.uids

    uids["first"] = sample.ledger(
        "answer", "--origin", "一次回答", "--text", FIRST_REQUEST, "--doc", "docs/requirements.md",
        "--verbatim-ref", "audit/test.md#1",
    )
    uids["fr1"] = sample.ledger(
        "register", "--doc", "docs/requirements.md", "--origin", "整理",
        "--parent", uids["first"], "--text", FR1_TEXT,
    )
    tag_statement(repo / "docs/requirements.md", FR1_TEXT, uids["fr1"])

    uids["q5"] = sample.ledger("ask", "--doc", "docs/rules.md", "--text", Q5_TEXT, "--premise", uids["fr1"])
    uids["a5"] = sample.ledger(
        "answer", "--origin", "承認", "--to", uids["q5"], "--premise", uids["fr1"],
        "--doc", "docs/rules.md", "--text", "A", "--verbatim-ref", "audit/test.md#2",
    )
    uids["br1_1"] = sample.ledger(
        "register", "--doc", "docs/rules.md", "--origin", "整理",
        "--parent", uids["a5"], "--text", BR_TEXT,
    )
    tag_statement(repo / "docs/rules.md", BR_TEXT, uids["br1_1"])

    uids["plan"] = sample.ledger(
        "register", "--doc", "docs/plan.md", "--origin", "補完",
        "--parent", uids["br1_1"], "--text", PLAN_TEXT,
    )
    tag_statement(repo / "docs/plan.md", PLAN_TEXT, uids["plan"])
    uids["approval"] = sample.ledger(
        "answer", "--origin", "承認", "--to", uids["plan"], "--doc", "docs/plan.md", "--text", "この計画でよい。",
        "--verbatim-ref", "audit/test.md#3",
    )
    sample.approve(*(uids[key] for key in ("approval", "plan", "br1_1", "a5", "q5", "fr1")))

    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "見本")
    return sample

