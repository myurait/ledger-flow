import re
from dataclasses import dataclass

from ledger_flow.vocab import OBSERVED, ORGANIZED, SUPPLEMENT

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
    end_line: int = 0  # 1-indexed inclusive
    status: str = ""
    heading_level: int = 0  # 0 for bullet, 1..6 for heading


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
                    if next_h and (len(next_h.group(1)) <= level or _extract_id(next_h.group(2).strip())):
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
                        end_line=index,
                        status=meta.get("status", ""),
                        heading_level=level,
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
                        end_line=index,
                        status=meta.get("status", ""),
                        heading_level=0,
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


def append_replacement_to_markdown(text, old_id, new_entries):
    """既存文書を壊さず、旧仕様セクションに破棄マーカーを付与し、直後に後継仕様ブロックを追記する。

    new_entries: list of dicts {"id": str, "text": str, "origin": str, "parents": list[str]}
    """
    item = find_spec_item(text, old_id)
    lines = text.splitlines()
    replaced_ids = ",".join(e["id"] for e in new_entries)
    blocks = []
    heading_prefix = "#" * (item.heading_level if item and item.heading_level > 0 else 3)

    for entry in new_entries:
        body_lines = [ln for ln in str(entry["text"]).strip().splitlines()]
        first_line = body_lines[0] if body_lines else entry["id"]
        rest_lines = body_lines[1:]
        meta_parts = []
        if entry.get("origin"):
            meta_parts.append(f"origin={entry['origin']}")
        if entry.get("parents"):
            meta_parts.append(f"parents={','.join(entry['parents'])}")
        meta_comment = f"<!-- ledger: {' '.join(meta_parts)} -->" if meta_parts else ""
        if item and item.heading_level == 0 and not rest_lines:
            suffix = f" {meta_comment}" if meta_comment else ""
            blocks.append(f"- [{entry['id']}] {first_line}{suffix}")
        else:
            sec = [f"{heading_prefix} [{entry['id']}] {first_line}"]
            if meta_comment:
                sec.append(meta_comment)
            sec.extend(rest_lines)
            blocks.append("\n".join(sec))

    addition = "\n\n".join(blocks)

    if item is None:
        base = text.rstrip()
        return (f"{base}\n\n{addition}\n" if base else f"{addition}\n")

    # 旧セクションへ status=discarded マーカーを付与
    start_idx = item.line - 1
    end_idx = max(item.end_line, item.line)
    marker = f"<!-- ledger: status=discarded replaced_by={replaced_ids} -->"
    if item.heading_level > 0:
        if start_idx + 1 < len(lines) and _LEDGER_COMMENT.fullmatch(lines[start_idx + 1].strip()):
            existing = lines[start_idx + 1]
            if "status=discarded" not in existing:
                lines[start_idx + 1] = existing.replace("-->", f"status=discarded replaced_by={replaced_ids} -->")
        else:
            lines.insert(start_idx + 1, marker)
            end_idx += 1
    else:
        if "status=discarded" not in lines[start_idx]:
            if _LEDGER_COMMENT.search(lines[start_idx]):
                lines[start_idx] = lines[start_idx].replace("-->", f"status=discarded replaced_by={replaced_ids} -->")
            else:
                lines[start_idx] = f"{lines[start_idx]} {marker}"

    # 末尾の空行を詰めた直後に新仕様ブロックを挿入
    insert_at = min(end_idx, len(lines))
    while insert_at > start_idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    inserted = [""] + addition.splitlines() + [""]
    lines[insert_at:insert_at] = inserted
    return "\n".join(lines).rstrip() + "\n"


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
        elif key == "status":
            meta["status"] = value.lower()
        elif key == "replaced_by":
            meta["replaced_by"] = [part.strip() for part in value.split(",") if part.strip()]
    return meta


def _normalize_origin(value):
    if not value:
        return None
    aliases = {
        "organized": ORGANIZED,
        "整理": ORGANIZED,
        "supplement": SUPPLEMENT,
        "補完": SUPPLEMENT,
        "observed": OBSERVED,
        "観測": OBSERVED,
    }
    return aliases.get(value.lower(), value)


def _front_matter_end(lines):
    if lines and lines[0].rstrip() == "---":
        for index in range(1, len(lines)):
            if lines[index].rstrip() in ("---", "..."):
                return index + 1
    return 0
