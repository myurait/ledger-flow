import re
from collections import defaultdict
from pathlib import Path, PurePosixPath

import yaml

from ledger_flow import history, records
from ledger_flow.config import find_document_entry, normalize_document_path
from ledger_flow.errors import LedgerError
from ledger_flow.vocab import (
    APPROVAL,
    PREFIX_QA,
    PRIMARY,
    ROLE_PREMISE,
    ROLE_TARGET,
    STATE_VALID,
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
_QUESTION_TOKEN = re.compile(r"(?:^|,)\s*Q(\d+)\s*:")
_QUESTION_UID = re.compile(r"\[(" + PREFIX_QA + r"-[a-z][a-z0-9]{7})\]")
_FRONT_MATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)

_HARNESS_DIRS = (".claude", ".codex", ".kiro", ".cursor")
_NOT_PHASES = ("audit", "verification")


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


def person_reply(row):
    """監査ログの行の Person Reply。AI-DLC は欄の値の改行を `\\n` の 2 文字にして 1 行に入れるので、改行に戻す。"""
    value = row["fields"].get("Person Reply") if row else None
    return value.replace("\\n", "\n") if value else None


def stage_consumes(repo, phase, stage):
    """ステージの定義の consumes の成果物の名前。ステージの定義が見つからなければ None。"""
    for harness in _HARNESS_DIRS:
        file = Path(repo) / harness / "aidlc-common" / "stages" / phase / f"{stage}.md"
        if not file.is_file():
            continue
        front = _FRONT_MATTER.match(file.read_text(encoding="utf-8").replace("\r\n", "\n"))
        try:
            data = yaml.safe_load(front.group(1)) if front else None
        except yaml.YAMLError:
            return None
        if not isinstance(data, dict):
            return None
        items = data.get("consumes") or []
        names = [item.get("artifact") if isinstance(item, dict) else item for item in items if item]
        return [name for name in names if isinstance(name, str) and name]
    return None


class _Record:
    """1 つの intent の記録ディレクトリの、ステージ・成果物・ステージの定義。"""

    def __init__(self, prov, record_dir):
        self.prov = prov
        self.dir = record_dir
        self.rel = normalize_document_path(str(record_dir), prov.repo)
        self.artifacts = {}
        self.by_name = defaultdict(list)
        self._consumes = {}
        for phase in sorted(item for item in record_dir.iterdir() if item.is_dir()):
            if phase.name in _NOT_PHASES or phase.name.startswith("."):
                continue
            for stage in sorted(item for item in phase.iterdir() if item.is_dir() and not item.name.startswith(".")):
                for file in _stage_artifacts(stage):
                    path = normalize_document_path(str(file), prov.repo)
                    self.artifacts[path] = (phase.name, stage.name)
                    self.by_name[file.stem].append(path)

    def consumes(self, phase, stage):
        if (phase, stage) not in self._consumes:
            self._consumes[(phase, stage)] = stage_consumes(self.prov.repo, phase, stage)
        return self._consumes[(phase, stage)]

    def consumed_artifacts(self, phase, stage):
        """ステージの consumes の成果物のうち、この記録ディレクトリにあるファイル。"""
        names = self.consumes(phase, stage) or []
        return [path for name in names for path in self.by_name.get(name, [])]

    def stage_of(self, path):
        """記録ディレクトリの下のパスの、(フェーズ, ステージ)。ステージの記録のディレクトリの下でなければ None。"""
        parts = PurePosixPath(path).relative_to(self.rel).parts
        return (parts[0], parts[1]) if len(parts) >= 3 else None

    def listed(self):
        return [entry["path"] for entry in self.prov.config()["documents"]]


def _stage_artifacts(stage_dir):
    files = []
    for file in sorted(stage_dir.rglob("*.md")):
        folders = file.relative_to(stage_dir).parts[:-1]
        if "reviews" in folders or any(part.startswith(".") for part in folders):
            continue
        if file.name == "memory.md" or file.name.endswith("-questions.md"):
            continue
        files.append(file.resolve())
    return files


def import_record(prov, record):
    """AI-DLC の 1 つの intent の記録ディレクトリから、対象の文書の登録と、質問・回答・ゲートの承認のノードを保存する。保存した内容と報告を日本語の行で返す。"""
    record_dir = Path(record).resolve()
    if not record_dir.is_dir():
        raise LedgerError(f"記録ディレクトリがありません: {record}")
    rec = _Record(prov, record_dir)

    rows = []
    for file in sorted((record_dir / "audit").glob("*.md")):
        file_rel = normalize_document_path(str(file.resolve()), prov.repo)
        rows += parse_audit(file.read_text(encoding="utf-8"), file_rel)
    answered_rows = _answer_rows(rows)

    lines = _register_documents(rec)
    for file in sorted(record_dir.rglob("*-questions.md")):
        if any(part.startswith(".") for part in file.relative_to(record_dir).parts):
            continue
        lines += _import_questions(rec, file, answered_rows)
    for row in rows:
        if row["event"] == "GATE_APPROVED":
            lines += _import_gate(rec, row)
    return lines


def _register_documents(rec):
    """ステージの成果物を、対象の文書の一覧に登録する。上位の文書が先に登録されるように、consumes の順に登録する。"""
    prov = rec.prov
    listed = set(rec.listed())
    pending = [path for path in rec.artifacts if path not in listed]
    lines = []
    while pending:
        waiting = set(pending)
        ready = [path for path in pending if not waiting & (set(rec.consumed_artifacts(*rec.artifacts[path])) - {path})]
        for path in ready or pending[:1]:
            phase, stage = rec.artifacts[path]
            upstream = [up for up in rec.consumed_artifacts(phase, stage) if up in listed and up != path]
            uid = records.doc_add(prov, path, upstream)
            listed.add(path)
            pending.remove(path)
            lines.append(f"文書を登録しました: {path}（{uid}）")
            if rec.consumes(phase, stage) is None:
                lines.append(f"報告: ステージ {stage} の定義が見つからないため、上位の文書なしで登録しました: {path}")
    return lines


def _answer_rows(rows):
    """(ステージ, 質問の番号) ごとの、最新の QUESTION_ANSWERED の行と、その行がその質問だけに答えているか。"""
    found = {}
    for row in rows:
        if row["event"] != "QUESTION_ANSWERED":
            continue
        numbers = {int(number) for number in _QUESTION_TOKEN.findall(row["fields"].get("Details", ""))}
        for number in numbers:
            found[(row["fields"].get("Stage"), number)] = (row, len(numbers) == 1)
    return found


def _import_questions(rec, file, answered_rows):
    prov = rec.prov
    path = normalize_document_path(str(file.resolve()), prov.repo)
    where = rec.stage_of(path)
    lines = []
    for question in parse_questions(file.read_text(encoding="utf-8")):
        tag = f"Q{question['number']}"
        node = _question_node(prov, question, path, tag)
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
        lines += _import_answer(rec, node, question, path, tag, where, answered_rows)
    return lines


def _question_node(prov, question, path, tag):
    """質問のノード。質問の見出しか本文に、ledger ask で登録した補完のノードの UID のタグがあれば、そのノード。無ければ、質問ファイルのパスと Q<n> で保存済みのノード。"""
    nodes = prov.nodes()
    for uid in _QUESTION_UID.findall("\n".join([question["title"], *question["body"]])):
        node = nodes.get(uid)
        if node is not None and node.origin == SUPPLEMENT:
            return node
    for node in nodes.values():
        if node.prefix == PREFIX_QA and node.origin == SUPPLEMENT and node.path == path and node.tag == tag:
            return node
    return None


def _import_answer(rec, question_node, question, path, tag, where, answered_rows):
    prov = rec.prov
    stage = where[1] if where else None
    row, alone = answered_rows.get((stage, question["number"]), (None, False))
    reply = person_reply(row)
    origin = answer_origin(question["answer"], question["options"])
    stamp = _normalized(row["timestamp"]) if row else None
    source = f"{row['file']}#{row['timestamp']}" if reply else f"{path}#{tag}"
    listed = rec.listed()
    consumed = [doc for doc in rec.consumed_artifacts(*where) if doc in listed] if where else []
    uid = records.answer(
        prov,
        origin,
        reply if reply and alone else question["answer"],
        to=[question_node.uid],
        premises=[parent for parent, _ in question_node.links if question_node.roles.get(parent) == ROLE_PREMISE],
        thread=path,
        consumed=consumed,
        verbatim_ref=source,
        answered_at=stamp,
        op="import",
        ref={"file": source.split("#")[0], "position": source.split("#", 1)[1], "question": f"{path}#{tag}", "answered_at": stamp},
    )
    lines = [f"{origin}を保存しました: {uid}（{path}#{tag}）"]
    if where is None or rec.consumes(*where) is None:
        lines.append(f"報告: ステージの定義が見つからないため、上位の文書への前提を結んでいません: {uid}（{path}#{tag}）")
    return lines


def _import_gate(rec, row):
    prov = rec.prov
    fields = row["fields"]
    stage = fields.get("Stage", "")
    where = f"{row['file']}#{row['timestamp']}"
    listed = rec.listed()
    targets = [doc for doc in listed if _in_stage(doc, rec.rel, stage, fields.get("Unit"))]
    if not targets:
        return []
    target_uids = [prov.document_node(doc).uid for doc in targets]
    if "User Input" not in fields or fields.get("Autonomous", "").lower() == "true":
        if _all_approved(prov, target_uids):
            return []
        return [f"報告: ステージ {stage} のゲートは AI-DLC が自分で承認しています。ユーザーの承認として保存していません: {where}"]
    if _gate_imported(prov, where, target_uids):
        return []
    config = prov.config()
    upstream = {up for doc in targets for up in find_document_entry(config, doc).get("upstream") or []} - set(targets)
    phase = rec.stage_of(targets[0])[0]
    questions = f"{rec.rel}/{phase}/{stage}/{stage}-questions.md"
    summary = "\n".join(f"{name}: {fields[name]}" for name in ("Stage", "User Input") if name in fields)
    stamp = _normalized(row["timestamp"])
    uid = records.answer(
        prov,
        APPROVAL,
        person_reply(row) or summary,
        to=target_uids,
        thread=questions if (prov.repo / questions).is_file() else None,
        consumed=sorted(upstream),
        verbatim_ref=where,
        answered_at=stamp,
        op="import",
        ref={"file": row["file"], "position": row["timestamp"], "answered_at": stamp},
    )
    return [f"承認を保存しました: {uid}（ゲート {where}）"]


def _in_stage(doc, record_rel, stage, unit):
    prefix = PurePosixPath(record_rel)
    path = PurePosixPath(doc)
    if not path.is_relative_to(prefix):
        return False
    folders = path.relative_to(prefix).parts[1:-1]
    return bool(stage) and stage in folders and (not unit or unit == "stage-level" or unit in folders)


def _is_answered(prov, question_node):
    return any(
        node.prefix == PREFIX_QA
        and node.origin in (PRIMARY, APPROVAL)
        and node.roles.get(question_node.uid) == ROLE_TARGET
        for node in prov.nodes().values()
    )


def _all_approved(prov, target_uids):
    approved = set()
    for node in prov.nodes().values():
        if node.origin == APPROVAL and node.state == STATE_VALID:
            approved.update(uid for uid, _ in node.links if node.roles.get(uid) == ROLE_TARGET)
    return set(target_uids) <= approved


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
