import re
from collections import defaultdict
from pathlib import Path, PurePosixPath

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
_CONSUMES_ITEM = re.compile(r"^\s*-\s+(?:artifact:\s*)?[\"']?([A-Za-z0-9][A-Za-z0-9._-]*)[\"']?\s*$")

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
        if file.is_file():
            front = _FRONT_MATTER.match(file.read_text(encoding="utf-8").replace("\r\n", "\n"))
            return _consumes_of(front.group(1)) if front else []
    return None


def _consumes_of(front):
    """frontmatter の consumes の項目。AI-DLC の frontmatter は、値に `: ` を含む行があり YAML として取得できないので、行の形で取得する。"""
    names = []
    inside = False
    for line in front.splitlines():
        if line.strip() and not line.startswith((" ", "\t", "-")):
            key, _, value = line.partition(":")
            inside = key.strip() == "consumes"
            if inside and value.strip().startswith("["):
                names += [item.strip(" \"'") for item in value.strip().strip("[]").split(",") if item.strip(" \"'")]
        elif inside:
            item = _CONSUMES_ITEM.match(line)
            if item:
                names.append(item.group(1))
    return names


class _Record:
    """1 つの intent の記録ディレクトリの、ステージ・ユニット・成果物・ステージの定義。"""

    def __init__(self, prov, record_dir):
        self.prov = prov
        self.dir = record_dir
        self.rel = normalize_document_path(str(record_dir), prov.repo)
        self.stages = {}
        self.artifacts = {}
        self.by_name = defaultdict(list)
        self._consumes = {}
        for phase in _folders(record_dir):
            if phase.name in _NOT_PHASES:
                continue
            for folder in _folders(phase):
                for unit, stage in self._stage_dirs(phase.name, folder):
                    where = (phase.name, stage.name, unit)
                    self.stages[normalize_document_path(str(stage.resolve()), prov.repo)] = where
                    for file in _stage_artifacts(stage):
                        path = normalize_document_path(str(file), prov.repo)
                        self.artifacts[path] = where
                        self.by_name[file.stem].append(path)

    def _stage_dirs(self, phase, folder):
        """フェーズの直下のディレクトリの、(ユニット, ステージのディレクトリ)。ステージの定義が無く、定義のあるステージのディレクトリを下に持つディレクトリは、ユニット。"""
        if self.consumes(phase, folder.name) is None:
            inside = [item for item in _folders(folder) if self.consumes(phase, item.name) is not None]
            if inside:
                return [(folder.name, stage) for stage in inside]
        return [(None, folder)]

    def consumes(self, phase, stage):
        if (phase, stage) not in self._consumes:
            self._consumes[(phase, stage)] = stage_consumes(self.prov.repo, phase, stage)
        return self._consumes[(phase, stage)]

    def consumed_artifacts(self, phase, stage, unit=None):
        """ステージの consumes の成果物のうち、この記録ディレクトリにあるファイル。ユニットのステージは、同じユニットの成果物を使い、無ければユニットに属さない成果物を使う。"""
        found = []
        for name in self.consumes(phase, stage) or []:
            paths = self.by_name.get(name, [])
            if unit is not None:
                own = [path for path in paths if self.artifacts[path][2] == unit]
                paths = own or [path for path in paths if self.artifacts[path][2] is None]
            found += paths
        return found

    def stage_dir(self, path):
        """記録ディレクトリの下のパスが属する、ステージの記録のディレクトリ。無ければ None。"""
        for parent in PurePosixPath(path).parents:
            if str(parent) in self.stages:
                return str(parent)
        return None

    def stage_of(self, path):
        """記録ディレクトリの下のパスの、(フェーズ, ステージ, ユニット)。ステージの記録のディレクトリの下でなければ None。"""
        return self.stages.get(self.stage_dir(path))

    def listed(self):
        return [entry["path"] for entry in self.prov.config()["documents"]]


def _folders(directory):
    return sorted(item for item in directory.iterdir() if item.is_dir() and not item.name.startswith("."))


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
            phase, stage, unit = rec.artifacts[path]
            upstream = [up for up in rec.consumed_artifacts(phase, stage, unit) if up in listed and up != path]
            uid = records.doc_add(prov, path, upstream)
            listed.add(path)
            pending.remove(path)
            lines.append(f"文書を登録しました: {path}（{uid}）")
            if rec.consumes(phase, stage) is None:
                lines.append(f"報告: ステージ {stage} の定義が見つからないため、上位の文書なしで登録しました: {path}")
    return lines


def _answer_rows(rows):
    """(ステージ, ユニット, 質問の番号) ごとの、最新の QUESTION_ANSWERED の行と、その行がその質問だけに答えているか。"""
    found = {}
    for row in rows:
        if row["event"] != "QUESTION_ANSWERED":
            continue
        numbers = {int(number) for number in _QUESTION_TOKEN.findall(row["fields"].get("Details", ""))}
        for number in numbers:
            found[(row["fields"].get("Stage"), _unit_of(row), number)] = (row, len(numbers) == 1)
    return found


def _unit_of(row):
    """監査ログの行のユニット。Unit の欄が無いか、ユニットに属さない印（stage-level）なら None。"""
    unit = row["fields"].get("Unit")
    return None if unit in (None, "", "stage-level") else unit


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
    stage, unit = where[1:] if where else (None, None)
    row, alone = answered_rows.get((stage, unit, question["number"]), (None, False))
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
    if where is None or rec.consumes(*where[:2]) is None:
        lines.append(f"報告: ステージの定義が見つからないため、上位の文書への前提を結んでいません: {uid}（{path}#{tag}）")
    return lines


def _import_gate(rec, row):
    prov = rec.prov
    fields = row["fields"]
    stage = fields.get("Stage", "")
    where = f"{row['file']}#{row['timestamp']}"
    listed = rec.listed()
    unit = _unit_of(row)
    targets = [
        doc
        for doc in listed
        if doc in rec.artifacts and rec.artifacts[doc][1] == stage and unit in (None, rec.artifacts[doc][2])
    ]
    if not targets:
        return []
    target_uids = [prov.document_node(doc).uid for doc in targets]
    if "User Input" not in fields or fields.get("Autonomous", "").lower() == "true":
        if _all_approved(prov, target_uids):
            return []
        return [f"報告: ステージ {stage} のゲートは AI-DLC が自分で承認しています。ユーザーの承認として保存していません: {where}"]
    if _gate_imported(prov, where, target_uids):
        return []
    if len({rec.artifacts[doc][2] for doc in targets}) > 1:
        if _all_approved(prov, target_uids):
            return []
        return [f"報告: ステージ {stage} のゲートの承認は、どのユニットの文書への承認かが監査ログから分からないため、保存していません: {where}"]
    config = prov.config()
    upstream = {up for doc in targets for up in find_document_entry(config, doc).get("upstream") or []} - set(targets)
    questions = f"{rec.stage_dir(targets[0])}/{stage}-questions.md"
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
