import re
from pathlib import Path, PurePosixPath

from ledger_flow import history, records
from ledger_flow.config import find_document_entry, normalize_document_path
from ledger_flow.errors import LedgerError
from ledger_flow.vocab import (
    APPROVAL,
    PREFIX_QA,
    PRIMARY,
    ROLE_TARGET,
    SUPPLEMENT,
    UNIT_STATEMENT,
)

_QUESTION_HEADING = re.compile(r"^##\s+Q(\d+)\.\s*(.*?)\s*$")
_SECTION_END = re.compile(r"^#{1,2}\s")
_OPTION = re.compile(r"^\s*(?:[-*]\s+)?([A-Z])\.\s+(.+?)\s*$")
_ANSWER_TAG = re.compile(r"^\[Answer\]:[ \t]*(.*)$")
_CHOICE = re.compile(r"([A-Z](?:\s*,\s*[A-Z])*)(?:\.(?=\s|$)|$)")
_RULE = re.compile(r"^\s*-{3,}\s*$")
_FIELD = re.compile(r"^\*\*([^*]+)\*\*:[ \t]*(.*)$")
_BLOCK_END = re.compile(r"\n---[ \t]*(?:\n|$)")
_QUESTION_TOKEN = re.compile(r"(?<![A-Za-z0-9])Q(\d+)\s*:")


def parse_questions(text):
    """質問ファイルを `## Q<n>.` の見出しごとに分ける。回答が空か下線だけなら answer は None。"""
    questions = []
    current = None
    for line in text.splitlines():
        heading = _QUESTION_HEADING.match(line)
        if heading:
            current = {
                "number": int(heading.group(1)),
                "title": heading.group(2),
                "body": [],
                "options": [],
                "answer_lines": None,
            }
            questions.append(current)
        elif _SECTION_END.match(line):
            current = None
        elif current is not None:
            _add_line(current, line)
    for question in questions:
        answer = "\n".join(question.pop("answer_lines") or []).strip()
        question["answer"] = None if re.fullmatch(r"_*", answer) else answer
    return questions


def _add_line(question, line):
    tag = _ANSWER_TAG.match(line)
    if tag:
        question["answer_lines"] = [tag.group(1)]
    elif question["answer_lines"] is not None:
        if not (line.strip().startswith("**Mode:**") or _RULE.match(line)):
            question["answer_lines"].append(line)
    elif _OPTION.match(line):
        question["options"].append(_OPTION.match(line).groups())
    elif line.strip():
        question["body"].append(line.strip())


def question_text(question):
    parts = [question["title"], *question["body"], *(f"{letter}. {label}" for letter, label in question["options"])]
    return "\n".join(parts)


def answer_origin(answer, options):
    """記号を選んだ回答は承認、`Other`（X）と自由記述は一次回答。"""
    match = _CHOICE.match(answer.strip())
    if not match:
        return PRIMARY
    letters = {item.strip() for item in match.group(1).split(",")}
    known = {letter for letter, _ in options}
    if "X" in letters or (known and not letters <= known):
        return PRIMARY
    return APPROVAL


def parse_audit(text, file):
    """監査ログのファイルを `---` で区切ったブロックに分け、Timestamp と Event を持つものを返す。同じ欄が複数あれば最初を使う。"""
    rows = []
    for block in _BLOCK_END.split(text.replace("\r\n", "\n")):
        fields = {}
        for line in block.splitlines():
            field = _FIELD.match(line)
            if field and field.group(1) not in fields:
                fields[field.group(1)] = field.group(2).strip()
        if "Timestamp" in fields and "Event" in fields:
            rows.append({"file": file, "timestamp": fields["Timestamp"], "event": fields["Event"], "fields": fields})
    return sorted(rows, key=lambda row: row["timestamp"])


def import_record(prov, record):
    """AI-DLC の 1 つの intent の記録ディレクトリから、質問・回答・ゲートの承認のノードを保存する。保存した内容と報告を日本語の行で返す。"""
    record_dir = Path(record).resolve()
    if not record_dir.is_dir():
        raise LedgerError(f"記録ディレクトリがありません: {record}")
    record_rel = normalize_document_path(str(record_dir), prov.repo)
    documents = [entry["path"] for entry in prov.config()["documents"]]

    rows = []
    for file in sorted((record_dir / "audit").glob("*.md")):
        file_rel = normalize_document_path(str(file.resolve()), prov.repo)
        rows += parse_audit(file.read_text(encoding="utf-8"), file_rel)
    answered_rows = _answer_rows(rows)

    lines = []
    for file in sorted(record_dir.rglob("*-questions.md")):
        if any(part.startswith(".") for part in file.relative_to(record_dir).parts):
            continue
        lines += _import_questions(prov, file, documents, answered_rows)
    for row in rows:
        if row["event"] == "GATE_APPROVED":
            lines += _import_gate(prov, row, record_rel, documents)
    return lines


def _answer_rows(rows):
    """(ステージ, 質問の番号) ごとの、最新の QUESTION_ANSWERED の行。Details に質問の番号が 1 つだけの行に限る。"""
    found = {}
    for row in rows:
        if row["event"] != "QUESTION_ANSWERED":
            continue
        numbers = _QUESTION_TOKEN.findall(row["fields"].get("Details", ""))
        if len(numbers) == 1:
            found[(row["fields"].get("Stage"), int(numbers[0]))] = row
    return found


def _import_questions(prov, file, documents, answered_rows):
    path = normalize_document_path(str(file.resolve()), prov.repo)
    stage = file.parent.name
    siblings = [doc for doc in documents if PurePosixPath(doc).parent == PurePosixPath(path).parent]
    lines = []
    for question in parse_questions(file.read_text(encoding="utf-8")):
        tag = f"Q{question['number']}"
        node = _find_question(prov, path, tag)
        if node is None:
            node = prov.create_node(
                PREFIX_QA,
                text=question_text(question),
                origin=SUPPLEMENT,
                unit=UNIT_STATEMENT,
                parents=[],
                op="import",
                path=path,
                tag=tag,
                ref={"file": path, "position": tag},
            )
            lines.append(f"補完を保存しました: {node.uid}（{path}#{tag}）")
        if question["answer"] is None or _is_answered(prov, node):
            continue
        lines += _import_answer(prov, node, question, path, tag, stage, siblings, answered_rows)
    return lines


def _import_answer(prov, question_node, question, path, tag, stage, siblings, answered_rows):
    row = answered_rows.get((stage, question["number"]))
    original = row["fields"].get("Person Reply") if row else None
    origin = answer_origin(question["answer"], question["options"])
    doc = siblings[0] if len(siblings) == 1 else None
    stamp = _normalized(row["timestamp"]) if row else None
    source = f"{row['file']}#{row['timestamp']}" if original else f"{path}#{tag}"
    uid = records.answer(
        prov,
        origin,
        original or question["answer"],
        to=[question_node.uid],
        doc=doc,
        verbatim_ref=source,
        answered_at=stamp,
        op="import",
        ref={"file": source.split("#")[0], "position": source.split("#", 1)[1], "question": f"{path}#{tag}", "answered_at": stamp},
    )
    lines = [f"{origin}を保存しました: {uid}（{path}#{tag}）"]
    if doc is None:
        reason = "ステージのディレクトリに対象の文書がありません" if not siblings else "ステージのディレクトリに対象の文書が複数あります"
        lines.append(f"報告: 回答が出た文書を決められないため、上位の文書への前提を結んでいません: {uid}（{reason}）")
    return lines


def _import_gate(prov, row, record_rel, documents):
    stage = row["fields"].get("Stage", "")
    unit = row["fields"].get("Unit")
    where = f"{row['file']}#{row['timestamp']}"
    targets = [doc for doc in documents if _in_stage(doc, record_rel, stage, unit)]
    if not targets:
        return [f"報告: ステージ {stage} の成果物が対象の文書の一覧に無いため、承認を保存していません: {where}"]
    target_uids = [prov.document_node(doc).uid for doc in targets]
    if _gate_imported(prov, where, target_uids):
        return []
    original = row["fields"].get("Person Reply")
    summary = "\n".join(f"{name}: {row['fields'][name]}" for name in ("Stage", "User Input") if name in row["fields"])
    config = prov.config()
    premises = []
    if len(targets) > 1:
        upstream = {up for doc in targets for up in find_document_entry(config, doc).get("upstream") or [] if up not in targets}
        premises = sorted(prov.document_node(up).uid for up in upstream)
    uid = records.answer(
        prov,
        APPROVAL,
        original or summary,
        to=target_uids,
        premises=premises,
        doc=targets[0] if len(targets) == 1 else None,
        verbatim_ref=where,
        answered_at=_normalized(row["timestamp"]),
        op="import",
        ref={"file": row["file"], "position": row["timestamp"], "answered_at": _normalized(row["timestamp"])},
    )
    return [f"承認を保存しました: {uid}（ゲート {where}）"]


def _in_stage(doc, record_rel, stage, unit):
    prefix = PurePosixPath(record_rel)
    path = PurePosixPath(doc)
    if not path.is_relative_to(prefix):
        return False
    folders = path.relative_to(prefix).parts[1:-1]
    return bool(stage) and stage in folders and (not unit or unit == "stage-level" or unit in folders)


def _find_question(prov, path, tag):
    for node in prov.nodes().values():
        if node.prefix == PREFIX_QA and node.origin == SUPPLEMENT and node.path == path and node.tag == tag:
            return node
    return None


def _is_answered(prov, question_node):
    return any(
        node.prefix == PREFIX_QA
        and node.origin in (PRIMARY, APPROVAL)
        and node.roles.get(question_node.uid) == ROLE_TARGET
        for node in prov.nodes().values()
    )


def _gate_imported(prov, where, target_uids):
    return any(
        node.prefix == PREFIX_QA
        and node.origin == APPROVAL
        and node.verbatim_ref == where
        and set(target_uids) & {uid for uid, _ in node.links if node.roles.get(uid) == ROLE_TARGET}
        for node in prov.nodes().values()
    )


def _normalized(timestamp):
    try:
        return history.parse_said_at(timestamp)
    except LedgerError:
        return None
