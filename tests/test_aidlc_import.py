"""AI-DLC との接続（ledger aidlc import）の試験。見本の記録ディレクトリは、上流 awslabs/aidlc-workflows のタグ v2.11.5 の書式に合わせて、試験の中で作る。
見本の書式の出どころ:
- 記録ディレクトリの配置（aidlc/spaces/default/intents/<YYMMDD>-<label>/、audit/<host>-<clone>.md、<phase>/<stage>/<stage>-questions.md）: docs/guide/14-artifacts-reference.md の Directory Tree
- 質問ファイルの見出し `## Q<n>. [<trade>] <title>`、選択肢の `A. ...`、末尾の `X. Other (please specify)`、`[Answer]:`、複数選択の `[Answer]: A, C`: core/aidlc-common/protocols/stage-protocol.md の Question Flow
- 選択肢を `- A. ...` の箇条書きで書く形、本文の段落、`[Answer]: A. <選択肢の文>`: tests/fixtures/intent-grounding/kiro-overclaims/intent-capture-questions.md
- 回答を `[Answer]: X. <自由記述>` と書く形: tests/integration/t185-stage-artifact-guard.test.ts
- 監査ログのブロック（`## <見出し>`、`**Timestamp**:`、`**Event**:`、`---` 区切り、`QUESTION_ANSWERED` の `Details: Q<n>: <選択>` と `Person Reply`）: docs/guide/10-state-and-audit.md の How to read the audit log
- 監査ログの `GATE_APPROVED` の欄（`Stage`・`User Input`・`Person Reply`）: tests/unit/t-trace-audit.test.ts と core/knowledge/aidlc-shared/audit-format.md の Event Registry
- 監査ログのブロックを `\\n---\\n` で分ける読み方、`Person Reply` を持たない行がある点: core/knowledge/aidlc-shared/audit-format.md の Emitter-Owned Fields と Person Reply
- 監査ログの欄の値の改行が `\\n` の 2 文字になる点、1 つの行が複数の質問に答える `Details: Q1: A, Q2: B`、`GATE_APPROVED` の `User Input`・`Message Id`・`Brief Digest`、質問の見出しの末尾のタグ: AI-DLC 2.11.5 を入れた見本のプロジェクトの記録（design/20_確認の記録.md の 7 章）
"""

import json
from dataclasses import dataclass

import pytest

from conftest import commit_at, run_git
from ledger_flow import journal
from ledger_flow.provenance import open_provenance
from sample import APPROVE_TEXT, UTTERANCE_DOC, Sample, ledger, tag_statement

RECORD = "aidlc/spaces/default/intents/261013-search"
REQ = f"{RECORD}/inception/requirements-analysis/requirements.md"
REQ_Q = f"{RECORD}/inception/requirements-analysis/requirements-analysis-questions.md"
UNITS = f"{RECORD}/inception/units-generation/unit-of-work.md"
UNITS_Q = f"{RECORD}/inception/units-generation/units-generation-questions.md"
AUDIT = f"{RECORD}/audit/host-1.md"
STAGES = ".claude/aidlc-common/stages"
REQ_STAGE = f"{STAGES}/inception/requirements-analysis.md"
UNITS_STAGE = f"{STAGES}/inception/units-generation.md"

REQ_STAGE_TEXT = """---
slug: requirements-analysis
phase: inception
produces:
  - requirements
  - requirements-analysis-questions
---

# Requirements Analysis
"""
UNITS_STAGE_TEXT = """---
slug: units-generation
phase: inception
condition: Always executes — depth scales with project complexity
produces:
  - unit-of-work
outputs: unit-of-work.md, traceability.json (Step 10: an `ids` list with one entry per unit)
---

# Units Generation
"""

D1 = "2026-01-10T12:00:00+00:00"
REQ_ANSWERED = "2026-02-01T09:00:00Z"
REQ_GATE = "2026-02-01T10:00:00Z"
ANSWERED = "2026-02-10T12:00:00Z"
OTHER_ANSWERED = "2026-02-10T12:05:00Z"
GATE = "2026-02-10T12:30:00Z"

REQ_V1 = "# 要件\n\n## 機能要件\n\n- FR-1: 検索の単位はタスクとする。\n"
UNITS_BODY = "# 作業単位\n\n- 検索の結果は、タスクごとの単位に分ける。\n"

SEARCH_RULES = f"{RECORD}/construction/search/functional-design/business-rules.md"
EXPORT_RULES = f"{RECORD}/construction/export/functional-design/business-rules.md"
SEARCH_NFR = f"{RECORD}/construction/search/nfr-design/nfr-design.md"
SEARCH_RULES_BODY = "# 業務ルール\n\n- タスクごとに一意のキーを持つ。\n"
EXPORT_RULES_BODY = "# 業務ルール\n\n- エクスポートは 1 日に 1 回まで。\n"
CONSTRUCTION_STAGES = {
    f"{STAGES}/construction/functional-design.md": "---\nslug: functional-design\n---\n\n# Functional Design\n",
    f"{STAGES}/construction/nfr-design.md": "---\nslug: nfr-design\n---\n\n# NFR Design\n",
}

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


def gate_approved(timestamp, stage, reply=None, **extra):
    fields = {"Timestamp": timestamp, "Event": "GATE_APPROVED", "Stage": stage, "User Input": "Approve"}
    if reply is not None:
        fields["Person Reply"] = reply
    return block("Gate Approved", **{**fields, **extra})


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

    def documents(self):
        with open_provenance(self.sample.store, self.repo) as prov:
            return [entry["path"] for entry in prov.config()["documents"]]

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
        "path": node.path,
        "tag": node.tag,
        "links": dict(node.links),
        "roles": node.roles,
        "verbatim_ref": node.verbatim_ref,
        "derived": node.derived,
    }


def build(repo, audit=BASE_AUDIT, files=None):
    """見本の記録を作る。files は、既定のファイルを差し替えるパスと本文（本文が None のファイルは作らない）。"""
    repo.mkdir(parents=True)
    run_git(repo, "init", "-q")
    record = Record(Sample(repo, {}))
    contents = {
        REQ_STAGE: REQ_STAGE_TEXT,
        UNITS_STAGE: UNITS_STAGE_TEXT,
        REQ: REQ_V1,
        REQ_Q: REQ_QUESTIONS,
        UNITS: UNITS_BODY,
        UNITS_Q: UNITS_QUESTIONS,
        AUDIT: audit,
        UTTERANCE_DOC: f"# 発言の記録\n\n- {APPROVE_TEXT}\n- 答え直す\n",
        **(files or {}),
    }
    for path, text in contents.items():
        if text is not None:
            record.write(path, text)
    commit_at(repo, D1, "見本の記録")
    ledger("init", "--store", record.sample.store, "--repo", repo)
    return record


@pytest.fixture
def record(tmp_path):
    return build(tmp_path / "repo")


WORK_TEXT = "検索の結果は、タスクごとの単位に分ける。"
FR1 = "FR-1: 検索の単位はタスクとする。"
FR1_NEW = "FR-1: 検索の単位はタスクグループとする。"
REQ_ANSWER_ROW = question_answered(REQ_ANSWERED, "requirements-analysis", "Q1: A. 検索をタスクの単位で行う")
REQ_GATE_ROW = gate_approved(REQ_GATE, "requirements-analysis")
UNITS_ANSWER_ROW = question_answered(ANSWERED, "units-generation", "Q1: A", "A")


def gate_report(stage, stamp):
    return f"報告: 対象の記述の指定が要るゲートの承認です（ステージ {stage}）: {AUDIT}#{stamp}"


def saved(output):
    return [line for line in output.splitlines() if "保存しました" in line]


def test_A7_2_質問と選択肢が補完のノードになり本文は質問の文と選択肢で場所は質問ファイルとQ番号になる(record):
    output = record.run()
    question = record.question(UNITS_Q, "Q1")

    assert question["origin"] == "補完"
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
    assert answer["roles"] == {question["uid"]: "対象"}
    assert answer["path"] == UNITS_Q

    other = record.answer_to(UNITS_Q, "Q2")
    assert other["origin"] == "一次回答"
    assert other["text"] == Q2_REPLY
    assert other["text"] != "X. タスクの更新日時の順にしたい"
    assert other["verbatim_ref"] == f"{AUDIT}#{OTHER_ANSWERED}"
    assert other["roles"] == {record.question(UNITS_Q, "Q2")["uid"]: "対象"}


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
    assert {entry["role"] for entry in row["parents"]} == {"対象"}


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
    nodes, rows, documents = record.nodes(), record.rows(), record.documents()

    assert saved(first)
    assert saved(record.run()) == []
    assert record.nodes() == nodes
    assert record.rows() == rows
    assert record.documents() == documents


def test_A7_8_ユーザーが質問ファイルを自分で編集して答えた回答を次の取り込みが拾う(record):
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
    assert len(saved(output)) == 1
    assert record.question(UNITS_Q, "Q3")["uid"] == question["uid"]


def test_A7_4_ステージの成果物が対象の文書の一覧に登録されノードにはならない(tmp_path):
    stage = f"{RECORD}/inception/units-generation"
    record = build(
        tmp_path / "repo",
        files={
            f"{stage}/memory.md": "# Memory\n",
            f"{stage}/reviews/review-01.md": "## Review\n",
            f"{stage}/.aidlc-engine/sensors/result.md": "# result\n",
            f"{RECORD}/verification/report.md": "# Verification\n",
            f"{RECORD}/aidlc-state.md": "# State\n",
            **CONSTRUCTION_STAGES,
            SEARCH_RULES: SEARCH_RULES_BODY,
            EXPORT_RULES: EXPORT_RULES_BODY,
            SEARCH_NFR: "# 非機能の設計\n\n- 検索は 1 秒以内に返す。\n",
        },
    )
    output = record.run()

    assert set(record.documents()) == {REQ, UNITS, SEARCH_RULES, EXPORT_RULES, SEARCH_NFR}
    for path in record.documents():
        assert f"文書を登録しました: {path}" in output
    assert {node["path"] for node in record.nodes().values()} <= {REQ_Q, UNITS_Q}


def test_A7_2_ユニットの下の質問の回答は監査ログの行のユニットが同じものだけを使う(tmp_path):
    search_q = f"{RECORD}/construction/search/functional-design/functional-design-questions.md"
    export_q = f"{RECORD}/construction/export/functional-design/functional-design-questions.md"
    question = "## Q1. キーの決め方\n\nA. 連番\nB. ランダムな文字列\nX. Other (please specify)\n\n[Answer]: {}\n"
    audit = audit_text(
        block(
            "Question Answered",
            Timestamp="2026-01-22T01:00:00Z",
            Event="QUESTION_ANSWERED",
            Stage="functional-design",
            Unit="search",
            Details="Q1: A",
            **{"Person Reply": "連番でお願いします。"},
        ),
        question_answered("2026-01-22T02:00:00Z", "functional-design", "Q1: B", "ランダムな文字列にしてください。"),
    )
    record = build(
        tmp_path / "repo",
        audit=audit,
        files={
            **CONSTRUCTION_STAGES,
            SEARCH_RULES: SEARCH_RULES_BODY,
            EXPORT_RULES: EXPORT_RULES_BODY,
            search_q: question.format("A"),
            export_q: question.format("B"),
        },
    )
    record.run()

    in_search = record.answer_to(search_q, "Q1")
    assert (in_search["text"], in_search["verbatim_ref"]) == ("連番でお願いします。", f"{AUDIT}#2026-01-22T01:00:00Z")
    in_export = record.answer_to(export_q, "Q1")
    assert (in_export["text"], in_export["verbatim_ref"]) == ("B", f"{export_q}#Q1")


def test_A7_2_監査ログの人の発言は改行を戻して本文にしタブと引用符とバックスラッシュはそのまま残す(tmp_path):
    reply = "編集と削除は入れない。\\n画面も要らない。検索の結果は、新しいタスクから順に出してほしい。"
    mixed = 'Approve\tタブと "引用符" と \\ バックスラッシュ\\n2行目\\nやはり、検索の結果は10件までにしてください。'
    audit = audit_text(
        question_answered(ANSWERED, "units-generation", "Q2: X. 編集と削除は入れない。画面も要らない", reply),
        block(
            "Question Answered",
            Timestamp=OTHER_ANSWERED,
            Event="QUESTION_ANSWERED",
            Stage="units-generation",
            Details="Q6: X. 検索の結果は10件までにする",
            **{"Person Reply": mixed, "Message Id": "ca3cbc29", "Message Ids": "1348ae69,64e2d5d7,ca3cbc29"},
        ),
        gate_approved(GATE, "units-generation", "承認します。\\n次へ進めてください。", **{"Message Id": "f80d170a", "Brief Digest": "none"}),
    )
    record = build(tmp_path / "repo", audit=audit)
    output = record.run()

    assert record.answer_to(UNITS_Q, "Q2")["text"] == "編集と削除は入れない。\n画面も要らない。検索の結果は、新しいタスクから順に出してほしい。"
    assert record.answer_to(UNITS_Q, "Q6")["text"] == 'Approve\tタブと "引用符" と \\ バックスラッシュ\n2行目\nやはり、検索の結果は10件までにしてください。'
    assert gate_report("units-generation", GATE) in output
    assert "原文の変更" not in {report["kind"] for report in record.sample.check()[1]}


def test_A7_2_1つの行が複数の質問に答えていても回答の時刻と原文の出どころはその行から取得し本文は質問ファイルの回答の文にする(tmp_path):
    audit = audit_text(question_answered(ANSWERED, "units-generation", "Q1: A, Q4: B, Q5: A, C", "Q1: 1, Q4: 2, Q5: 1と3"))
    record = build(tmp_path / "repo", audit=audit)
    record.run()
    rows = {row["uid"]: row for row in record.rows()}

    for tag, text in (("Q1", "A. タスクごとに分ける"), ("Q4", "B. 3 年"), ("Q5", "A, C")):
        answer = record.answer_to(UNITS_Q, tag)
        assert answer["text"] == text, tag
        assert answer["verbatim_ref"] == f"{AUDIT}#{ANSWERED}", tag
        assert rows[answer["uid"]]["ref"]["answered_at"] == ANSWERED, tag
    assert record.answer_to(UNITS_Q, "Q6")["verbatim_ref"] == f"{UNITS_Q}#Q6"


def test_A7_5_ユーザーのゲートの承認はノードにせず対象の記述の指定が要る承認として報告に出し承認のノードが有効になるまで出し続ける(record):
    output = record.run()
    reports = {stage: gate_report(stage, stamp) for stage, stamp in (("requirements-analysis", REQ_GATE), ("units-generation", GATE))}

    assert all(report in output for report in reports.values())
    assert not [n for n in record.nodes().values() if n["verbatim_ref"] in (f"{AUDIT}#{REQ_GATE}", f"{AUDIT}#{GATE}")]
    assert all(report in record.run() for report in reports.values())

    answer = record.answer_to(UNITS_Q, "Q1")["uid"]
    statement = record.sample.ledger("register", "--doc", UNITS, "--origin", "整理", "--parent", answer, "--text", WORK_TEXT)
    approval = record.sample.ledger(
        "answer", "--origin", "承認", "--to", statement, "--text", GATE_REPLY, "--verbatim-ref", f"{AUDIT}#{GATE}",
    )
    assert reports["units-generation"] in record.run()

    record.sample.approve(approval)
    output = record.run()
    assert reports["units-generation"] not in output
    assert reports["requirements-analysis"] in output


def test_A7_5_AIDLCが自分で出したゲートの承認はノードにも報告にもしない(tmp_path):
    automatic = block("Gate Approved", Timestamp=REQ_GATE, Event="GATE_APPROVED", Stage="requirements-analysis")
    flagged = gate_approved(GATE, "units-generation", Autonomous="true")
    record = build(tmp_path / "repo", audit=audit_text(automatic, flagged))
    output = record.run()

    assert "報告:" not in output
    assert not [n for n in record.nodes().values() if n["verbatim_ref"] in (f"{AUDIT}#{REQ_GATE}", f"{AUDIT}#{GATE}")]


def test_A7_2_ledger_askで登録した質問のUIDのタグがあればそのノードを質問のノードにし宣言された前提を回答に結ぶ(record):
    record.run()
    premise = record.answer_to(REQ_Q, "Q1")["uid"]
    declared = record.sample.ledger("ask", "--text", "検索の結果に下書きを含めるか", "--premise", premise)
    plain = record.sample.ledger("ask", "--text", "既定の並び順を決める")
    assert record.nodes()[declared]["path"] == "" and record.nodes()[declared]["roles"] == {premise: "前提"}
    text = (record.repo / UNITS_Q).read_text(encoding="utf-8")
    record.write(
        UNITS_Q,
        text
        + f"\n## Q7. [Developer] 下書きの扱い [{declared}]\n\nA. 含める\nB. 含めない\nX. Other (please specify)\n\n[Answer]: B\n"
        + f"\n## Q8. [Developer] 既定の並び順\n\n既定の並び順を決める。 [{plain}]\n\nA. 新しい順\nX. Other (please specify)\n\n[Answer]: A\n",
    )
    before = record.nodes()
    output = record.run()

    assert set(record.nodes()) - set(before) == {record.answers_to(before[declared])[0]["uid"], record.answers_to(before[plain])[0]["uid"]}
    assert "補完を保存しました" not in output
    answer = record.answers_to(before[declared])[0]
    assert (answer["origin"], answer["text"], answer["path"]) == ("承認", "B", UNITS_Q)
    assert answer["roles"] == {declared: "対象", premise: "前提"}
    undeclared = record.answers_to(before[plain])[0]
    assert undeclared["roles"] == {plain: "対象"}
    assert saved(record.run()) == []


def units_question(number, uid, answer):
    return f"## Q{number}. [Developer] 検索の結果をどの単位で分けるか [{uid}]\n\nA. タスクごとに分ける\nB. タスクグループごとに分ける\nX. Other (please specify)\n\n[Answer]: {answer}\n"


@pytest.fixture
def revised(tmp_path):
    """要件のステージで FR1 を登録して承認し、後のステージで FR1 を前提にした質問に答えて承認し、その回答から作業単位の記述を作って承認したあとで、要件のステージへ戻って FR1 を書き直す。"""
    record = build(tmp_path / "repo", audit=audit_text(REQ_ANSWER_ROW), files={UNITS: None, UNITS_Q: None})
    record.run()
    u = record.sample.uids
    first = record.answer_to(REQ_Q, "Q1")["uid"]
    u["fr1"] = record.sample.ledger("register", "--doc", REQ, "--origin", "整理", "--parent", first, "--text", FR1)
    tag_statement(record.repo / REQ, FR1, u["fr1"])
    record.sample.ledger("import")
    record.sample.approve(u["fr1"])

    u["q"] = record.sample.ledger("ask", "--text", "検索の結果をどの単位で分けるか", "--premise", u["fr1"])
    record.write(UNITS_Q, "# Units Generation Questions\n\n" + units_question(1, u["q"], "A"))
    record.write(AUDIT, audit_text(REQ_ANSWER_ROW, REQ_GATE_ROW, UNITS_ANSWER_ROW))
    record.write(UNITS, UNITS_BODY)
    record.run()
    u["a"] = record.answers_to(record.nodes()[u["q"]])[0]["uid"]
    record.sample.approve(u["q"], u["a"])
    u["unit"] = record.sample.ledger("register", "--doc", UNITS, "--origin", "整理", "--parent", u["a"], "--text", WORK_TEXT)
    tag_statement(record.repo / UNITS, WORK_TEXT, u["unit"])
    record.sample.ledger("import")
    record.sample.approve(u["unit"])
    assert record.marks() == {}

    requirements = record.repo / REQ
    requirements.write_text(requirements.read_text(encoding="utf-8").replace(FR1, FR1_NEW), encoding="utf-8")
    record.sample.ledger("import")
    return record


def test_A7_7_前の段階へ戻ってFR1を書き直すと後の段階の質問ファイルに残っている回答に本文の改定の失効の印が立つ(revised):
    u = revised.sample.uids
    marks = revised.marks()
    answer = revised.nodes()[u["a"]]

    assert answer["text"] == "A"
    assert answer["roles"] == {u["q"]: "対象", u["fr1"]: "前提"}
    assert [(r["parent"], r["cause"]) for r in marks[u["a"]]["reasons"]] == [(u["fr1"], "本文の改定")]
    assert [(r["parent"], r["cause"]) for r in marks[u["q"]]["reasons"]] == [(u["fr1"], "本文の改定")]
    assert marks[u["unit"]]["reasons"] == []
    assert f"失効: {u['a']}" in revised.sample.ledger("check")


def test_A7_7_FR1と下位の回答を承認し直すと印が消え承認し直した回答の下位には承認し直しの失効が立つ(revised):
    u = revised.sample.uids
    revised.sample.approve(u["fr1"])
    revised.sample.approve(u["q"], u["a"])

    marks = revised.marks()
    assert set(marks) == {u["unit"]}
    assert [(r["parent"], r["cause"]) for r in marks[u["unit"]]["reasons"]] == [(u["a"], "親の指定の承認し直し")]
    revised.sample.approve(u["unit"])
    assert revised.marks() == {}


def test_A7_7_答え直すと直接の子に破棄の失効が移る(revised):
    u = revised.sample.uids
    asked = revised.sample.ledger("ask", "--text", "改定後のFR1の下で、検索の結果をどの単位で分けるか", "--premise", u["fr1"])
    text = (revised.repo / UNITS_Q).read_text(encoding="utf-8")
    revised.write(UNITS_Q, text + "\n" + units_question(2, asked, "B"))
    revised.run()
    new = revised.answers_to(revised.nodes()[asked])[0]
    assert new["origin"] == "承認" and u["a"] not in new["links"]

    revised.sample.ledger("discard", u["a"], "--text", "答え直す", "--source", UTTERANCE_DOC, "--replaced-by", new["uid"])
    marks = revised.marks()
    assert [(r["parent"], r["cause"]) for r in marks[u["unit"]]["reasons"]] == [(u["a"], "破棄")]
    assert new["uid"] not in marks


def test_記録ディレクトリが無ければエラーになる(record):
    assert "記録ディレクトリがありません" in record.sample.ledger_error("aidlc", "import", "--record", record.repo / "no-such-record")


def test_A7_2_取り込んだ回答のノードのうち親を持つものは親の指定の承認待ちになる(record):
    record.run()
    with open_provenance(record.sample.store, record.repo) as prov:
        answers = [node for node in prov.nodes().values() if node.origin in ("承認", "一次回答")]
        assert answers
        with_parents = [node.uid for node in answers if node.links]
        assert with_parents
        assert all(prov.is_pending(prov.node(uid)) for uid in with_parents)
        assert all(prov.node(uid).parents_approved == {} for uid in with_parents)
    _, reports = record.sample.check()
    pending = {report["uid"] for report in reports if report["kind"] == "親の指定の承認待ち"}
    assert set(with_parents) <= pending


def test_A7_7_FR1を親に指定していない回答はFR1を書き直しても失効が立たない(revised):
    u = revised.sample.uids
    independent_question = revised.sample.ledger("ask", "--text", "FR1と関係の無い、保存期間の方針")
    independent_answer = revised.sample.ledger("answer", "--origin", "承認", "--to", independent_question, "--text", "B")
    revised.sample.approve(independent_answer)
    node = revised.nodes()[independent_answer]
    assert node["roles"] == {independent_question: "対象"}
    assert u["fr1"] not in node["links"]
    assert independent_answer not in revised.marks()

    requirements = revised.repo / REQ
    requirements.write_text(requirements.read_text(encoding="utf-8").replace(FR1_NEW, "FR-1: 検索の単位はグループとする。"), encoding="utf-8")
    revised.sample.ledger("import")
    marks = revised.marks()

    assert marks[u["a"]]["reasons"][0]["cause"] == "本文の改定"
    assert independent_answer not in marks
    assert independent_question not in marks
