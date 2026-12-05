from ledger_flow.statements import (
    LIST_ITEM,
    PARAGRAPH,
    TABLE_ROW,
    document_body,
    find_by_tag,
    split_statements,
)

DOCUMENT = """---
title: 見本
---

# 見出し

最初の段落の1行目。
最初の段落の2行目。

- 箇条書きの項目A
  - 入れ子の項目B
- 項目C
  続きの行

1. 番号つきの項目

| 名前 | 内容 |
|---|---|
| 行1 | 内容1 |
| 行2 | 内容2 |

```
コードの中の行
- コードの中の項目
```

<!-- コメント
複数行 -->

---

最後の段落。
"""

BODIES = [
    "最初の段落の1行目。\n最初の段落の2行目。",
    "箇条書きの項目A",
    "入れ子の項目B",
    "項目C\n続きの行",
    "番号つきの項目",
    "| 行1 | 内容1 |",
    "| 行2 | 内容2 |",
    "最後の段落。",
]


def test_A4_1_記述に分ける対象と分けない対象():
    statements = split_statements(DOCUMENT)
    assert [item.body for item in statements] == BODIES
    assert [item.kind for item in statements] == [
        PARAGRAPH, LIST_ITEM, LIST_ITEM, LIST_ITEM, LIST_ITEM, TABLE_ROW, TABLE_ROW, PARAGRAPH,
    ]
    assert all(item.tag is None for item in statements)


def test_A4_1_同じ文書を2回分けると同じ結果になる():
    assert split_statements(DOCUMENT) == split_statements(DOCUMENT)


def test_A4_1_記述の末尾にタグを足してもほかの記述と本文が変わらない():
    before = split_statements(DOCUMENT)
    tagged = DOCUMENT.replace("- 項目C\n  続きの行", "- 項目C\n  続きの行 [ST-k7f3q9xa]")
    after = split_statements(tagged)

    assert [item.body for item in after] == [item.body for item in before]
    assert [item.kind for item in after] == [item.kind for item in before]
    assert [item.tag for item in after] == [None, None, None, "ST-k7f3q9xa", None, None, None, None]
    assert find_by_tag(after, "[ST-k7f3q9xa]").body == "項目C\n続きの行"
    assert find_by_tag(after, "ST-k7f3q9xa") is find_by_tag(after, "[ST-k7f3q9xa]")
    assert find_by_tag(after, "ST-zzzzzzzz") is None


def test_表の行のタグは最後のセルの末尾に付く():
    text = "| 名前 | 内容 |\n|---|---|\n| 行1 | 内容1 [ST-m2d8w5zc] |\n| 行2 | 内容2 |\n"
    statements = split_statements(text)
    assert [(item.body, item.tag) for item in statements] == [
        ("| 行1 | 内容1 |", "ST-m2d8w5zc"),
        ("| 行2 | 内容2 |", None),
    ]


def test_文書の本文はタグと行末の空白を除いたもの():
    plain = "- 項目A\n\n| 名前 | 内容 |\n|---|---|\n| 行1 | 内容1 |\n"
    tagged = "- 項目A [ST-k7f3q9xa]  \n\n| 名前 | 内容 |\n|---|---|\n| 行1 | 内容1 [ST-m2d8w5zc] |\n"
    assert document_body(tagged) == document_body(plain) == plain.rstrip("\n")


def test_記述の途中にある角括弧はタグとして扱わない():
    statements = split_statements("[ST-k7f3q9xa] から始まる文。\n")
    assert statements[0].tag is None
    assert statements[0].body == "[ST-k7f3q9xa] から始まる文。"


def test_A4_1_見出しの下線は記述にしない():
    assert [item.body for item in split_statements("見出し\n=====\n\n本文。\n")] == ["本文。"]
