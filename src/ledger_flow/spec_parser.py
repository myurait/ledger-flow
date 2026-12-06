import re
from dataclasses import dataclass

from ledger_flow.vocab import ORGANIZED, SUPPLEMENT

# 宣言的仕様アイテムの記法:
# 1. 見出しスタイル:
#    ### [SPEC-auth-01] タイトル
#    <!-- ledger: origin=整理 parents=REQ-01,Q1 -->
#    本文...
#
#    または AI-DLC 永続ID見出し:
#    ### FR1: 検索の単位はタスクグループとする
#    <!-- ledger: origin=整理 parents=Q1 -->
#    本文...
#
# 2. 箇条書きスタイル:
#    - [SPEC-02] パスワードはArgon2idでハッシュ化する <!-- ledger: origin=補完 -->
#    - **FR1**: 検索の単位はタスクグループとする <!-- ledger: origin=整理 parents=Q1 -->

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BRACKET_ID = re.compile(r"^\[([A-Za-z][A-Za-z0-9._-]{1,63})\]\s*(.*)$")
_AIDLC_ID = re.compile(r"^(?:\*\*)?((?:FR|NFR|AC|BR)\d+(?:\.\d+)*)(?:\*\*)?[:\s—–-]+(.*)$")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])\s+(.*)$")
_LEDGER_COMMENT = re.compile(r"<!--\s*ledger:\s*(.*?)\s*-->")


@dataclass(frozen=True)
class SpecItem:
    id: str
    title: str
    body: str
    origin: str | None
    parents: tuple[str, ...]
    line: int  # 1-indexed


def parse_spec_items(text):
    """Markdown 文書から宣言的な仕様・決定アイテムだけを抽出する。一般の説明段落は無視する。"""
    lines = text.splitlines()
    items = []
    index = _front_matter_end(lines)
    fence = None

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence):
                fence = None
            index += 1
            continue
        fence_match = _FENCE.match(line)
        if fence_match:
            fence = fence_match.group(1)
            index += 1
            continue

        heading = _HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            parsed_id = _extract_id(heading.group(2).strip())
            if parsed_id:
                item_id, title_raw = parsed_id
                title, meta = _extract_inline_meta(title_raw)
                start_line = index + 1
                index += 1
                body_lines = []
                inner_fence = None
                while index < len(lines):
                    cur = lines[index]
                    cur_stripped = cur.strip()
                    if inner_fence:
                        body_lines.append(cur)
                        if cur_stripped.startswith(inner_fence):
                            inner_fence = None
                        index += 1
                        continue
                    fm = _FENCE.match(cur)
                    if fm:
                        inner_fence = fm.group(1)
                        body_lines.append(cur)
                        index += 1
                        continue
                    next_h = _HEADING.match(cur)
                    if next_h and len(next_h.group(1)) <= level:
                        break
                    next_b = _BULLET.match(cur)
                    if next_b and _extract_id(next_b.group(1).strip()):
                        break
                    if not body_lines and _LEDGER_COMMENT.fullmatch(cur_stripped):
                        m = _LEDGER_COMMENT.fullmatch(cur_stripped)
                        meta = {**meta, **_parse_meta(m.group(1))}
                        index += 1
                        continue
                    body_lines.append(cur)
                    index += 1
                body_text = "\n".join(body_lines).strip()
                full_body = f"{title}\n{body_text}".strip() if title and body_text else (title or body_text)
                items.append(
                    SpecItem(
                        id=item_id,
                        title=title,
                        body=full_body,
                        origin=_normalize_origin(meta.get("origin")),
                        parents=tuple(meta.get("parents", ())),
                        line=start_line,
                    )
                )
                continue

        bullet = _BULLET.match(line)
        if bullet:
            parsed_id = _extract_id(bullet.group(1).strip())
            if parsed_id:
                item_id, rest = parsed_id
                body_text, meta = _extract_inline_meta(rest)
                start_line = index + 1
                index += 1
                if index < len(lines) and _LEDGER_COMMENT.fullmatch(lines[index].strip()):
                    m = _LEDGER_COMMENT.fullmatch(lines[index].strip())
                    meta = {**meta, **_parse_meta(m.group(1))}
                    index += 1
                items.append(
                    SpecItem(
                        id=item_id,
                        title=body_text,
                        body=body_text,
                        origin=_normalize_origin(meta.get("origin")),
                        parents=tuple(meta.get("parents", ())),
                        line=start_line,
                    )
                )
                continue

        index += 1

    return items


def find_spec_item(text, item_id):
    for item in parse_spec_items(text):
        if item.id == item_id:
            return item
    return None


def _extract_id(content):
    m = _BRACKET_ID.match(content)
    if m:
        return m.group(1), m.group(2).strip()
    m = _AIDLC_ID.match(content)
    if m:
        return m.group(1), m.group(2).strip()
    return None


def _extract_inline_meta(text):
    meta = {}

    def _collect(match):
        meta.update(_parse_meta(match.group(1)))
        return ""

    cleaned = _LEDGER_COMMENT.sub(_collect, text).strip()
    return cleaned, meta


def _parse_meta(raw):
    meta = {}
    for token in raw.split():
        if "=" not in token:
            continue
        key, value = token.split("=", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "origin":
            meta["origin"] = value
        elif key in ("parent", "parents"):
            meta["parents"] = [part.strip() for part in value.split(",") if part.strip()]
    return meta


def _normalize_origin(value):
    if not value:
        return None
    aliases = {
        "organized": ORGANIZED,
        "整理": ORGANIZED,
        "supplement": SUPPLEMENT,
        "補完": SUPPLEMENT,
    }
    return aliases.get(value.lower(), value)


def _front_matter_end(lines):
    if lines and lines[0].rstrip() == "---":
        for index in range(1, len(lines)):
            if lines[index].rstrip() in ("---", "..."):
                return index + 1
    return 0
