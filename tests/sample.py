"""10_設計.md の 5 章の例を、見本のデータとして作る。"""

import contextlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

from conftest import run_git
from ledger_flow.cli import main
from ledger_flow.statements import split_statements

UNCONFIRMED_ORGANIZE = "親との確認が無い整理の変更"
FIRST_REQUEST ="検索は、タスクをまとめて扱えるようにしたい。"
FR1_TEXT = "検索の単位はタスクとする。"
Q5_TEXT = "Q5 選択肢A: 検索結果はタスクごとに出す。"
BR_TEXT = "タスクごとに一意のキーを持つ。"
PLAN_TEXT = "キーの列を足すマイグレーションを作る。"

DOCUMENTS = {
    "docs/requirements.md": f"# 要件\n\n## 機能要件\n\n- {FR1_TEXT}\n",
    "docs/rules.md": f"# 業務ルール\n\n- {BR_TEXT}\n",
    "docs/plan.md": f"# 計画\n\n- {PLAN_TEXT}\n",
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

    def check(self, with_unconfirmed_organize=False):
        """検査の結果を、印の UID ごとの辞書と、報告の一覧にして返す。既定では「親との確認が無い整理の変更」を除く。"""
        result = json.loads(self.ledger("check", "--json"))
        reports = [
            report
            for report in result["reports"]
            if with_unconfirmed_organize or report["kind"] != UNCONFIRMED_ORGANIZE
        ]
        return {mark["uid"]: mark for mark in result["marks"]}, reports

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

    def withdraw(self, uid):
        """uid を取り下げる。一次回答・承認は、対象にした承認を記録して根拠にする。根拠にした承認の UID を返す（AI の判定のときは None）。"""
        if self.origin_of(uid) in ("一次回答", "承認"):
            approval = self.ledger("answer", "--origin", "承認", "--to", uid, "--text", "取り下げてよい")
            self.ledger("resolve", uid, "--withdraw", "--by", approval)
            return approval
        self.ledger("resolve", uid, "--withdraw", "--ai-reason", "不要になった")
        return None

    def replace(self, uid):
        """文書にも親にも結ばない一次回答を作り、uid をその置き換え済みにする。作った UID を返す。"""
        new = self.ledger("answer", "--origin", "一次回答", "--text", "答え直し")
        self.ledger("resolve", uid, "--replaced-by", new)
        return new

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
    sample.ledger("doc", "add", "docs/rules.md", "--upstream", "docs/requirements.md")
    sample.ledger("doc", "add", "docs/plan.md", "--upstream", "docs/rules.md")
    uids = sample.uids

    uids["first"] = sample.ledger(
        "answer", "--origin", "一次回答", "--text", FIRST_REQUEST, "--doc", "docs/requirements.md"
    )
    uids["fr1"] = sample.ledger(
        "register", "--doc", "docs/requirements.md", "--origin", "整理",
        "--parent", uids["first"], "--text", FR1_TEXT,
    )
    tag_statement(repo / "docs/requirements.md", FR1_TEXT, uids["fr1"])

    uids["q5"] = sample.ledger("ask", "--doc", "docs/rules.md", "--text", Q5_TEXT, "--premise", uids["fr1"])
    uids["a5"] = sample.ledger(
        "answer", "--origin", "承認", "--to", uids["q5"], "--premise", uids["fr1"],
        "--doc", "docs/rules.md", "--text", "A",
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
    )
    uids["doc_requirements"] = _document_uid(sample, "docs/requirements.md")
    uids["doc_rules"] = _document_uid(sample, "docs/rules.md")
    uids["doc_plan"] = _document_uid(sample, "docs/plan.md")

    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "見本")
    return sample


def _document_uid(sample, path):
    from ledger_flow.provenance import open_provenance

    with open_provenance(sample.store, sample.repo) as prov:
        return prov.document_node(path).uid
