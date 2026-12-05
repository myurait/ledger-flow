import re
from dataclasses import dataclass

TAG_PATTERN = r"\[(ST-[a-z][a-z0-9]{7})\]"
_TAIL_TAG = re.compile(r"[ \t]*" + TAG_PATTERN + r"(?=[ \t]*\|?[ \t]*$)")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_HEADING = re.compile(r"^\s{0,3}#{1,6}(\s|$)")
_RULE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_SETEXT = re.compile(r"^\s{0,3}(=+|-+)\s*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])\s+(.*)$")
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")

PARAGRAPH = "段落"
LIST_ITEM = "箇条書き"
TABLE_ROW = "表の行"


@dataclass(frozen=True)
class Statement:
    kind: str
    start: int
    end: int
    body: str
    tag: str | None


def split_statements(text):
    """Markdown の文書を記述に分ける。start と end は行の番号（0 始まり）。"""
    lines = text.splitlines()
    found = []
    block = None
    fence = None
    index = _front_matter_end(lines)

    def close():
        nonlocal block
        if block:
            kind, start, texts = block
            statement = _statement(kind, start, start + len(texts) - 1, "\n".join(texts))
            if statement.body:
                found.append(statement)
        block = None

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence):
                fence = None
        elif _FENCE.match(line):
            close()
            fence = _FENCE.match(line).group(1)
        elif stripped.startswith("<!--"):
            close()
            while index < len(lines) and "-->" not in lines[index]:
                index += 1
        elif not stripped:
            close()
        elif _is_table_header(lines, index):
            close()
            index += 2
            while index < len(lines) and lines[index].strip() and "|" in lines[index]:
                row = _statement(TABLE_ROW, index, index, lines[index].strip())
                if row.body:
                    found.append(row)
                index += 1
            continue
        elif block and block[0] == PARAGRAPH and _SETEXT.match(line):
            block = None
        elif _HEADING.match(line) or _RULE.match(line):
            close()
        elif _LIST_ITEM.match(line):
            close()
            block = (LIST_ITEM, index, [_LIST_ITEM.match(line).group(1).strip()])
        elif block:
            block[2].append(stripped)
        else:
            block = (PARAGRAPH, index, [stripped])
        index += 1
    close()
    return found


def find_by_tag(statements, tag):
    """タグ（[ST-xxxxxxxx] か ST-xxxxxxxx）を持つ記述を返す。無ければ None。"""
    uid = tag.strip().strip("[]")
    for statement in statements:
        if statement.tag == uid:
            return statement
    return None


def document_body(text):
    """文書の本文。記述のタグと行末の空白を除く。"""
    lines = [_TAIL_TAG.sub("", line).rstrip() for line in text.splitlines()]
    return "\n".join(lines).rstrip("\n")


def _statement(kind, start, end, text):
    tag = None
    match = _TAIL_TAG.search(text)
    if match:
        tag = match.group(1)
        text = text[: match.start()] + text[match.end() :]
    return Statement(kind, start, end, text.strip(), tag)


def _front_matter_end(lines):
    if lines and lines[0].rstrip() == "---":
        for index in range(1, len(lines)):
            if lines[index].rstrip() in ("---", "..."):
                return index + 1
    return 0


def _is_table_header(lines, index):
    if "|" not in lines[index] or index + 1 >= len(lines):
        return False
    separator = lines[index + 1]
    return "|" in separator and bool(_TABLE_SEPARATOR.match(separator))


def tag_statement(text, statements, uids):
    """statements の末尾に、対応する UID のタグ（[UID]）を付けた文書の本文を返す。"""
    lines = text.split("\n")
    for statement, uid in zip(statements, uids):
        line = lines[statement.end]
        bare = line.rstrip()
        tail = line[len(bare):]
        if statement.kind == TABLE_ROW:
            lines[statement.end] = bare[:-1].rstrip() + f" [{uid}] |" + tail
        else:
            lines[statement.end] = bare + f" [{uid}]" + tail
    return "\n".join(lines)
