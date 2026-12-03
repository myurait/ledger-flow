"""12_実装の計画.md の A7（AI-DLC との接続）の試験 2・5 と、ledger aidlc import の取り込みの試験。見本の記録ディレクトリは、上流 awslabs/aidlc-workflows のタグ v2.11.5 の書式に合わせて、試験の中で作る。
見本の書式の出どころ:
- 記録ディレクトリの配置（aidlc/spaces/default/intents/<YYMMDD>-<label>/、audit/<host>-<clone>.md、<phase>/<stage>/<stage>-questions.md）: docs/guide/14-artifacts-reference.md の Directory Tree
- 質問ファイルの見出し `## Q<n>. [<trade>] <title>`、選択肢の `A. ...`、末尾の `X. Other (please specify)`、`[Answer]:`、複数選択の `[Answer]: A, C`: core/aidlc-common/protocols/stage-protocol.md の Question Flow
- 選択肢を `- A. ...` の箇条書きで書く形、本文の段落、`[Answer]: A. <選択肢の文>`: tests/fixtures/intent-grounding/kiro-overclaims/intent-capture-questions.md
- 回答を `[Answer]: X. <自由記述>` と書く形: tests/integration/t185-stage-artifact-guard.test.ts
- 監査ログのブロック（`## <見出し>`、`**Timestamp**:`、`**Event**:`、`---` 区切り、`QUESTION_ANSWERED` の `Details: Q<n>: <選択>` と `Person Reply`）: docs/guide/10-state-and-audit.md の How to read the audit log
- 監査ログの `GATE_APPROVED` の欄（`Stage`・`User Input`・`Person Reply`）: tests/unit/t-trace-audit.test.ts と core/knowledge/aidlc-shared/audit-format.md の Event Registry
- 監査ログのブロックを `\\n---\\n` で分ける読み方、`Person Reply` を持たない行がある点: core/knowledge/aidlc-shared/audit-format.md の Emitter-Owned Fields と Person Reply
"""

import json
from dataclasses import dataclass

import pytest
from doorstop.core.types import UID, Stamp

from conftest import commit_at, run_git
from ledger_flow import journal
from ledger_flow.provenance import open_provenance
from ledger_flow.statements import document_body
from sample import Sample, ledger

RECORD = "aidlc/spaces/default/intents/261013-search"
REQ = f"{RECORD}/inception/requirements-analysis/requirements.md"
REQ_Q = f"{RECORD}/inception/requirements-analysis/requirements-analysis-questions.md"
UNITS = f"{RECORD}/inception/units-generation/unit-of-work.md"
UNITS_Q = f"{RECORD}/inception/units-generation/units-generation-questions.md"
AUDIT = f"{RECORD}/audit/host-1.md"

D1 = "2026-01-10T12:00:00+00:00"
D3 = "2026-03-10T12:00:00+00:00"
REQ_ANSWERED = "2026-02-01T09:00:00Z"
REQ_GATE = "2026-02-01T10:00:00Z"
ANSWERED = "2026-02-10T12:00:00Z"
OTHER_ANSWERED = "2026-02-10T12:05:00Z"
GATE = "2026-02-10T12:30:00Z"

REQ_V1 = "# 要件\n\n## 機能要件\n\n- FR-1: 検索の単位はタスクとする。\n"
REQ_V2 = "# 要件\n\n## 機能要件\n\n- FR-1: 検索の単位はタスクグループとする。\n"
UNITS_BODY = "# 作業単位\n\n- 検索の結果は、タスクごとの単位に分ける。\n"

Q1_REPLY = "A: タスクごとに分けてください"
Q2_REPLY = "タスクの更新日時の順にしたい。編集が多いため。"
GATE_REPLY = "この分け方で承認します"

REQ_QUESTIONS = """# Requirements Analysis Questions

## Q1. [Product Owner] 検索の対象は何か

検索で探す対象を選んでください。

A. 検索をタスクの単位で行う
B. 検索をコメントの単位で行う
X. Other (please specify)

[Answer]: A. 検索をタスクの単位で行う
"""

UNITS_QUESTIONS = """# Units Generation Questions

## Q1. [Developer] 検索の結果をどの単位で分けるか

分ける単位を選んでください。

A. タスクごとに分ける
B. グループごとに分ける
X. Other (please specify)

[Answer]: A. タスクごとに分ける

## Q2. [Developer] 並び順

- A. 新しい順
- B. 関連度順
- X. Other (please specify)

[Answer]: X. タスクの更新日時の順にしたい

## Q3. [Developer] 1 ページの件数

A. 20 件
B. 50 件
X. Other (please specify)

[Answer]:

## Q4. [Operations] 保存期間

A. 1 年
B. 3 年
X. Other (please specify)

[Answer]: B. 3 年

## Q5. [Operations] 通知の手段（select all that apply）

A. メール
B. 画面
C. チャット
X. Other (please specify)

[Answer]: A, C

## Q6. [Operations] 障害時の方針

A. 自動で再試行する
X. Other (please specify)

[Answer]: I think A is fine, but retry only twice.
"""


def block(heading, **fields):
    lines = [f"## {heading}"] + [f"**{name}**: {value}" for name, value in fields.items()]
    return "\n".join(lines) + "\n"


def audit_text(*blocks):
    return "# AI-DLC Audit Log\n\n" + "\n---\n\n".join(blocks) + "\n---\n"


def question_answered(timestamp, stage, details, reply=None):
    fields = {"Timestamp": timestamp, "Event": "QUESTION_ANSWERED", "Stage": stage, "Details": details}
    if reply is not None:
        fields["Person Reply"] = reply
    return block("Question Answered", **fields)


def gate_approved(timestamp, stage, reply=None):
    fields = {"Timestamp": timestamp, "Event": "GATE_APPROVED", "Stage": stage, "User Input": "Approve"}
    if reply is not None:
        fields["Person Reply"] = reply
    return block("Gate Approved", **fields)


BASE_AUDIT = audit_text(
    block("Stage Start", Timestamp="2026-01-20T09:00:00Z", Event="STAGE_STARTED", Stage="requirements-analysis"),
    question_answered(REQ_ANSWERED, "requirements-analysis", "Q1: A. 検索をタスクの単位で行う"),
    gate_approved(REQ_GATE, "requirements-analysis"),
    question_answered(ANSWERED, "units-generation", "Q1: A. タスクごとに分ける", Q1_REPLY),
    question_answered(OTHER_ANSWERED, "units-generation", "Q2: X. タスクの更新日時の順にしたい", Q2_REPLY),
    gate_approved(GATE, "units-generation", GATE_REPLY),
)


@dataclass
class Record:
    sample: Sample

    @property
    def repo(self):
        return self.sample.repo

    def run(self):
        return self.sample.ledger("aidlc", "import", "--record", self.repo / RECORD)

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def nodes(self):
        with open_provenance(self.sample.store, self.repo) as prov:
            return {uid: describe(node) for uid, node in prov.nodes().items()}

    def question(self, path, tag):
        found = [n for n in self.nodes().values() if n["origin"] == "補完" and n["path"] == path and n["tag"] == tag]
        assert len(found) == 1, (path, tag, found)
        return found[0]

    def answers_to(self, question):
        return [n for n in self.nodes().values() if n["roles"].get(question["uid"]) == "対象"]

    def answer_to(self, path, tag):
        found = self.answers_to(self.question(path, tag))
        assert len(found) == 1, (path, tag, found)
        return found[0]

    def document_uid(self, path):
        with open_provenance(self.sample.store, self.repo) as prov:
            return prov.document_node(path).uid

    def rows(self):
        return journal.read_all(self.sample.store)

    def marks(self):
        result = json.loads(self.sample.ledger("check", "--json"))
        return {mark["uid"]: mark for mark in result["marks"]}


def describe(node):
    return {
        "uid": node.uid,
        "text": node.text,
        "origin": node.origin,
        "unit": node.unit,
        "path": node.path,
        "tag": node.tag,
        "links": dict(node.links),
        "roles": node.roles,
        "verbatim_ref": node.verbatim_ref,
        "baseline": node.baseline,
        "derived": node.derived,
    }


def build(repo, audit=BASE_AUDIT):
    repo.mkdir(parents=True)
    run_git(repo, "init", "-q")
    record = Record(Sample(repo, {}))
    record.write(REQ, REQ_V1)
    record.write(REQ_Q, REQ_QUESTIONS)
    record.write(UNITS, UNITS_BODY)
    record.write(UNITS_Q, UNITS_QUESTIONS)
    record.write(AUDIT, audit)
    commit_at(repo, D1, "見本の記録")
    ledger("init", "--store", record.sample.store, "--repo", repo)
    record.sample.ledger("doc", "add", REQ)
    record.sample.ledger("doc", "add", UNITS, "--upstream", REQ)
    return record


@pytest.fixture
def record(tmp_path):
    return build(tmp_path / "repo")


def test_A7_2_質問と選択肢が補完のノードになり本文は質問の文と選択肢で場所は質問ファイルとQ番号になる(record):
    output = record.run()
    question = record.question(UNITS_Q, "Q1")

    assert question["origin"] == "補完"
    assert question["unit"] == "記述"
    assert question["derived"] is True and question["links"] == {}
    for expected in ("[Developer] 検索の結果をどの単位で分けるか", "分ける単位を選んでください。", "A. タスクごとに分ける", "B. グループごとに分ける"):
        assert expected in question["text"]
    assert f"{UNITS_Q}#Q1" in output
    bullets = record.question(UNITS_Q, "Q2")
    assert "A. 新しい順" in bullets["text"] and "B. 関連度順" in bullets["text"]
    assert record.question(UNITS_Q, "Q3")["uid"] != question["uid"]


def test_A7_2_記入済みの回答が回答のノードになり本文は監査ログの回答の原文と一致する(record):
    record.run()
    question = record.question(UNITS_Q, "Q1")
    answer = record.answer_to(UNITS_Q, "Q1")

    assert answer["origin"] == "承認"
    assert answer["text"] == Q1_REPLY
    assert answer["verbatim_ref"] == f"{AUDIT}#{ANSWERED}"
    assert answer["roles"][question["uid"]] == "対象"
    assert answer["roles"][record.document_uid(REQ)] == "前提"
    assert answer["path"] == UNITS

    other = record.answer_to(UNITS_Q, "Q2")
    assert other["origin"] == "一次回答"
    assert other["text"] == Q2_REPLY
    assert other["text"] != "X. タスクの更新日時の順にしたい"
    assert other["verbatim_ref"] == f"{AUDIT}#{OTHER_ANSWERED}"
    assert other["roles"][answer["uid"]] == "前提"


def test_A7_2_ゲートの承認が文書を対象にした承認のノードになり本文は監査ログの人の発言の原文になる(record):
    record.run()
    units = record.document_uid(UNITS)
    approvals = [n for n in record.nodes().values() if n["verbatim_ref"] == f"{AUDIT}#{GATE}"]

    assert len(approvals) == 1
    approval = approvals[0]
    assert (approval["origin"], approval["unit"]) == ("承認", "記述")
    assert approval["text"] == GATE_REPLY
    assert approval["roles"][units] == "対象"
    assert approval["roles"][record.document_uid(REQ)] == "前提"


def test_A7_2_ゲートの行に人の発言の原文が無ければ行の内容を本文にする(record):
    record.run()
    approvals = [n for n in record.nodes().values() if n["verbatim_ref"] == f"{AUDIT}#{REQ_GATE}"]

    assert len(approvals) == 1
    assert approvals[0]["text"] == "Stage: requirements-analysis\nUser Input: Approve"
    assert approvals[0]["roles"][record.document_uid(REQ)] == "対象"


def test_A7_2_取り込みは経緯のログにimportの行を足し原文の出どころと回答の時刻を残す(record):
    record.run()
    answer = record.answer_to(UNITS_Q, "Q1")
    question = record.question(UNITS_Q, "Q1")
    rows = {row["uid"]: row for row in record.rows()}

    assert rows[question["uid"]]["op"] == "import"
    assert rows[question["uid"]]["ref"] == {"file": UNITS_Q, "position": "Q1"}
    row = rows[answer["uid"]]
    assert row["op"] == "import"
    assert row["ref"]["file"] == AUDIT and row["ref"]["position"] == ANSWERED
    assert row["ref"]["answered_at"] == ANSWERED
    assert row["ref"]["question"] == f"{UNITS_Q}#Q1"
    assert {entry["role"] for entry in row["parents"]} == {"対象", "前提"}


def test_A7_2_選択肢の記号を選んだ回答は承認で自由記述は一次回答になる(record):
    record.run()
    origins = {tag: record.answer_to(UNITS_Q, tag)["origin"] for tag in ("Q1", "Q2", "Q4", "Q5", "Q6")}

    assert origins == {"Q1": "承認", "Q2": "一次回答", "Q4": "承認", "Q5": "承認", "Q6": "一次回答"}
    assert record.answer_to(UNITS_Q, "Q5")["text"] == "A, C"
    assert record.answer_to(UNITS_Q, "Q6")["text"] == "I think A is fine, but retry only twice."
    assert record.answers_to(record.question(UNITS_Q, "Q3")) == []


def test_A7_2_回答の原文が監査ログに無ければ質問ファイルの回答の文を本文にし原文の出どころを質問ファイルにする(record):
    record.run()
    no_reply = record.answer_to(REQ_Q, "Q1")
    no_row = record.answer_to(UNITS_Q, "Q4")
    rows = {row["uid"]: row for row in record.rows()}

    assert no_reply["text"] == "A. 検索をタスクの単位で行う"
    assert no_reply["verbatim_ref"] == f"{REQ_Q}#Q1"
    assert rows[no_reply["uid"]]["ref"]["answered_at"] == REQ_ANSWERED
    assert no_row["text"] == "B. 3 年"
    assert no_row["verbatim_ref"] == f"{UNITS_Q}#Q4"
    assert rows[no_row["uid"]]["ref"]["answered_at"] is None


def test_A7_2_同じ記録を2回取り込んでもノードも経緯のログの行も増えない(record):
    first = record.run()
    nodes, rows = record.nodes(), record.rows()

    assert "保存しました" in first
    assert record.run() == "保存したものはありません。"
    assert record.nodes() == nodes
    assert record.rows() == rows


def test_A7_5_ユーザーが質問ファイルを自分で編集して答えた回答を次の取り込みが拾う(record):
    record.run()
    question = record.question(UNITS_Q, "Q3")
    assert record.answers_to(question) == []
    before = record.nodes()

    text = (record.repo / UNITS_Q).read_text(encoding="utf-8")
    record.write(UNITS_Q, text.replace("[Answer]:\n\n## Q4", "[Answer]: B. 50 件\n\n## Q4"))
    output = record.run()

    added = set(record.nodes()) - set(before)
    assert len(added) == 1
    answer = record.answer_to(UNITS_Q, "Q3")
    assert answer["uid"] in added
    assert (answer["origin"], answer["text"]) == ("承認", "B. 50 件")
    assert answer["verbatim_ref"] == f"{UNITS_Q}#Q3"
    assert answer["roles"][question["uid"]] == "対象"
    assert output.count("保存しました") == 1
    assert record.question(UNITS_Q, "Q3")["uid"] == question["uid"]


def test_ゲートのステージの成果物が対象の文書の一覧に無ければ承認を保存せず報告に出す(record):
    record.write(f"{RECORD}/audit/host-2.md", audit_text(gate_approved("2026-02-12T08:00:00Z", "feasibility", "進めてください")))
    before = {n["uid"] for n in record.nodes().values()}
    output = record.run()

    assert "報告: ステージ feasibility の成果物が対象の文書の一覧に無いため、承認を保存していません" in output
    assert f"{RECORD}/audit/host-2.md#2026-02-12T08:00:00Z" in output
    assert not [n for n in record.nodes().values() if n["text"] == "進めてください"]
    assert before <= {n["uid"] for n in record.nodes().values()}


def test_回答が出た文書を決められないときは上位の文書への前提を結ばず報告に出す(record):
    for name in ("intent-statement.md", "stakeholder-map.md"):
        record.write(f"{RECORD}/ideation/intent-capture/{name}", f"# {name}\n\n- 本文。\n")
        record.sample.ledger("doc", "add", f"{RECORD}/ideation/intent-capture/{name}")
    record.write(f"{RECORD}/ideation/intent-capture/intent-capture-questions.md", "## Q1. 誰のためか\n\nA. 依頼者\nX. Other (please specify)\n\n[Answer]: A. 依頼者\n")
    record.write(f"{RECORD}/ideation/scope-definition/scope-definition-questions.md", "## Q1. 範囲\n\nA. 小さく\nX. Other (please specify)\n\n[Answer]: A. 小さく\n")
    output = record.run()

    assert output.count("回答が出た文書を決められないため、上位の文書への前提を結んでいません") == 2
    assert "ステージのディレクトリに対象の文書が複数あります" in output
    assert "ステージのディレクトリに対象の文書がありません" in output
    for stage, name in (("intent-capture", "intent-capture"), ("scope-definition", "scope-definition")):
        path = f"{RECORD}/ideation/{stage}/{name}-questions.md"
        answer = record.answer_to(path, "Q1")
        assert answer["path"] == ""
        assert set(answer["links"]) == {record.question(path, "Q1")["uid"]}


def test_回答の時点の上位の文書の内容から計算したフィンガープリントが前提に入り回答の後に書き直された上位の文書で印が立つ(record):
    (record.repo / REQ).write_text(REQ_V2, encoding="utf-8")
    d3 = commit_at(record.repo, D3, "要件を書き直す")
    d1 = run_git(record.repo, "rev-list", "--max-parents=0", "HEAD").strip()
    record.run()
    req = record.document_uid(REQ)

    answer = record.answer_to(UNITS_Q, "Q1")
    assert answer["links"][req] == str(Stamp(UID(req), document_body(REQ_V1), "有効"))
    assert answer["links"][req] != str(Stamp(UID(req), document_body(REQ_V2), "有効"))
    row = next(row for row in record.rows() if row["uid"] == answer["uid"])
    entry = next(entry for entry in row["parents"] if entry["uid"] == req)
    assert entry["commit"] == d1 != d3
    assert "fallback" not in entry
    assert answer["baseline"] is False

    marks = record.marks()
    assert marks[answer["uid"]]["kind"] == "premise-revised"
    assert req in {reason["parent"] for reason in marks[answer["uid"]]["reasons"] if reason["kind"] == "premise-revised"}

    no_row = record.answer_to(UNITS_Q, "Q4")
    assert no_row["links"][req] == str(Stamp(UID(req), document_body(REQ_V2), "有効"))
    assert req not in {reason.get("parent") for reason in marks[no_row["uid"]]["reasons"]}


def test_取り込んだ後に上位の文書を書き直すと取り込んだ回答に覆ったの印が立つ(record):
    record.run()
    assert record.marks() == {}

    (record.repo / REQ).write_text(REQ_V2, encoding="utf-8")
    marks = record.marks()
    req = record.document_uid(REQ)
    for tag in ("Q1", "Q2", "Q4", "Q5", "Q6"):
        answer = record.answer_to(UNITS_Q, tag)
        assert marks[answer["uid"]]["kind"] == "premise-revised", tag
        assert req in {r["parent"] for r in marks[answer["uid"]]["reasons"] if r["kind"] == "premise-revised"}, tag
    approval = next(n for n in record.nodes().values() if n["verbatim_ref"] == f"{AUDIT}#{GATE}")
    assert marks[approval["uid"]]["kind"] == "premise-revised"
    assert "覆った（前提が改定された）" in record.sample.ledger("check")


def test_記録ディレクトリが無ければエラーになる(record):
    assert "記録ディレクトリがありません" in record.sample.ledger_error("aidlc", "import", "--record", record.repo / "no-such-record")
