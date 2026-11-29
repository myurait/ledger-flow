from ledger_flow.config import find_document_entry, normalize_document_path
from ledger_flow.errors import LedgerError
from ledger_flow.statements import split_statements
from ledger_flow.vocab import APPROVAL, PREFIX_STATEMENT, PRIMARY, SUPPLEMENT, UNIT_STATEMENT


def import_documents(prov, paths=()):
    """文書を記述に分け、ノードの本文を文書に合わせる。保存した内容を日本語の行で返す。"""
    config = prov.config()
    if paths:
        targets = [normalize_document_path(path, prov.repo) for path in paths]
        for path in targets:
            find_document_entry(config, path)
    else:
        targets = [entry["path"] for entry in config["documents"]]

    texts = {}
    for path in targets:
        text = prov.document_text(path)
        if text is None:
            raise LedgerError(f"文書を取得できません: {path}")
        texts[path] = text

    lines = []
    for path, text in texts.items():
        for statement in split_statements(text):
            if statement.tag is None:
                continue
            node = prov.nodes().get(statement.tag)
            if node is None:
                created = prov.create_node(
                    PREFIX_STATEMENT,
                    text=statement.body,
                    origin=SUPPLEMENT,
                    unit=UNIT_STATEMENT,
                    parents=[],
                    op="import",
                    path=path,
                    tag_from_uid=True,
                    name=statement.tag.split("-", 1)[1],
                )
                lines.append(f"親を持たない補完として保存しました: {created.uid}（{path}）")
            elif node.origin not in (PRIMARY, APPROVAL) and node.text != statement.body:
                prov.change_text(node, statement.body, "import")
                lines.append(f"本文を文書に合わせて保存しました: {node.uid}（{path}）")
    return lines
