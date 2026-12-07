import json
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from ledger_flow import context as ctx_mod
from ledger_flow import journal, records
from ledger_flow.errors import LedgerError
from ledger_flow.marks import effective_status, run_check
from ledger_flow.provenance import open_provenance
from ledger_flow.spec_parser import parse_spec_items
from ledger_flow.sync import sync_documents
from ledger_flow.views import _children_map
from ledger_flow.vocab import STATUS_DISCARDED

UI_ASSETS_DIR = Path(__file__).resolve().parent / "ui_assets"
PROTOTYPE_FILES = {
    "a": "proto-a-canvas.html",
    "b": "proto-b-triage.html",
    "c": "proto-c-docsplit.html",
    "gallery": "index.html",
}


def build_ui_state(prov):
    """Web UI 3案すべてが共通で利用する状態 JSON ペイロードを構築する。"""
    nodes = prov.nodes()
    check = run_check(prov)
    marks_by_uid = {m["uid"]: m for m in check.marks}
    invalidated = set(marks_by_uid)
    children_map = _children_map(nodes)
    proposals = prov.load_proposals()
    rows = journal.read_all(prov.store)

    discards = {}
    journal_by_uid = {}
    for row in rows:
        uid = row.get("uid")
        if uid:
            journal_by_uid.setdefault(uid, []).append(
                {
                    "ts": row["ts"],
                    "op": row["op"],
                    "actor": row.get("actor", ""),
                    "reason": row.get("reason", ""),
                }
            )
            if row.get("op") == "discard":
                discards[uid] = row

    # 文書ごとの行番号・見出しマップ
    doc_lines = {}
    for entry in prov.config()["documents"]:
        path = entry["path"]
        text = prov.document_text(path)
        if text is None:
            continue
        doc_lines[path] = {item.id: item.line for item in parse_spec_items(text)}

    ui_nodes = []
    for uid in sorted(nodes):
        node = nodes[uid]
        eff = effective_status(node, invalidated)
        line_no = doc_lines.get(node.path, {}).get(node.anchor, 0)
        parent_entries = []
        for link in node.parents:
            p = nodes.get(link.id)
            parent_entries.append(
                {
                    "uid": link.id,
                    "role": link.role,
                    "origin": p.origin if p else "",
                    "status": effective_status(p, invalidated) if p else "missing",
                    "text": prov.body_of(p) if p else "",
                    "replaced_by": list(p.replaced_by) if p else [],
                }
            )
        entry = {
            "uid": node.id,
            "kind": node.kind,
            "origin": node.origin,
            "status": node.status,
            "effective_status": eff,
            "text": prov.body_of(node),
            "path": node.path,
            "anchor": node.anchor,
            "line": line_no,
            "verbatim_ref": node.verbatim_ref,
            "recorded_at": node.recorded_at,
            "parents": parent_entries,
            "children": sorted(children_map.get(node.id, ())),
            "mark": marks_by_uid.get(node.id),
            "proposal": proposals.get(node.id),
            "journal": journal_by_uid.get(node.id, [])[-10:],
        }
        if node.status == STATUS_DISCARDED:
            drow = discards.get(node.id, {})
            repls = list(node.replaced_by)
            entry["discard"] = {
                "reason": drow.get("reason", ""),
                "at": drow.get("ts", ""),
                "replaced_by": repls,
                "replacements": [
                    {"uid": rid, "text": prov.body_of(nodes[rid])}
                    for rid in repls
                    if rid in nodes
                ],
                "replaced_text": prov.body_of(nodes[repls[0]]) if repls and repls[0] in nodes else "",
            }
        ui_nodes.append(entry)

    # ドキュメント一覧（文書フロー表示用）
    documents = []
    for doc_entry in prov.config()["documents"]:
        path = doc_entry["path"]
        doc_nodes = [n for n in ui_nodes if n["path"] == path]
        doc_nodes.sort(key=lambda item: (item["line"] or 10**9, item["uid"]))
        documents.append(
            {
                "path": path,
                "node_uids": [n["uid"] for n in doc_nodes],
                "content": prov.document_text(path) or "",
            }
        )

    ctx_data = ctx_mod.build_context(prov)
    return {
        "name": prov.repo.name,
        "gate_blocked": check.gate_blocked,
        "counts": ctx_data["counts"],
        "nodes": ui_nodes,
        "reports": check.reports,
        "documents": documents,
        "overrides": ctx_data["overrides"],
        "context_markdown": ctx_mod.format_context_markdown(ctx_data),
    }


_AI_ACTION_MAP = {
    "承認": "approve",
    "再有効化": "revalidate",
    "親付け替え": "rebind",
    "差し替え": "replace",
    "破棄": "discard",
}


def apply_ui_actions(prov, actions):
    """Web UI から送信された一連の確定操作（approve / revalidate / rebind / replace / discard）を順次適用する。"""
    if not isinstance(actions, list) or not actions:
        raise LedgerError("確定する操作が空です")

    proposals = prov.load_proposals()
    # 上位から安全に処理するため、種別ごとに適切な順序で実行
    approves = [a for a in actions if a.get("action") == "approve"]
    revalidates = [a for a in actions if a.get("action") == "revalidate"]
    replaces = [a for a in actions if a.get("action") == "replace"]
    rebinds = [a for a in actions if a.get("action") == "rebind"]
    discards = [a for a in actions if a.get("action") == "discard"]

    applied = []

    if revalidates:
        uids = [a["uid"] for a in revalidates]
        reasons = {a["uid"]: a.get("reason", "") for a in revalidates}
        ordered = records.revalidate(
            prov,
            uids,
            reason="; ".join(filter(None, dict.fromkeys(reasons.values()))) or "Web UI で再有効化",
            ref="ledger-ui",
            actor="human",
        )
        applied.extend({"uid": uid, "action": "revalidate"} for uid in ordered)

    for item in replaces:
        uid = item["uid"]
        new_items = item.get("new_items")
        if not new_items:
            new_items = [
                {
                    "uid": item.get("new_uid") or None,
                    "text": item.get("text") or "",
                    "parents": item.get("parents") or [],
                }
            ]
        res = records.replace(
            prov,
            uid,
            new_items,
            reason=item.get("reason") or "Web UI で後継案へ差し替え",
            ref="ledger-ui",
            actor="human",
            write_markdown=item.get("write_markdown", True),
        )
        applied.append({"uid": uid, "action": "replace", "created": res["created"]})

    for item in rebinds:
        uid = item["uid"]
        new_parents = item.get("parents") or []
        records.rebind(
            prov,
            uid,
            new_parents,
            reason=item.get("reason") or "Web UI で親を付け替えて再有効化",
            ref="ledger-ui",
            actor="human",
        )
        applied.append({"uid": uid, "action": "rebind", "parents": new_parents})

    if approves:
        uids = [a["uid"] for a in approves]
        ordered = records.approve(
            prov,
            uids,
            reason=approves[0].get("reason") or "Web UI で承認",
            ref="ledger-ui",
            actor="human",
        )
        applied.extend({"uid": uid, "action": "approve"} for uid in ordered)

    for item in discards:
        uid = item["uid"]
        records.discard(
            prov,
            [uid],
            reason=item.get("reason") or "Web UI で破棄",
            ref="ledger-ui",
            replaced_by=item.get("replaced_by") or (),
            actor="human",
        )
        applied.append({"uid": uid, "action": "discard"})

    # AI推奨と異なるユーザー判断（オーバーライド）があれば、後続AIへの引き継ぎ用に記録する
    action_by_uid = {a["uid"]: a for a in actions if a.get("uid")}
    for item in applied:
        uid = item["uid"]
        prop = proposals.get(uid)
        if not prop:
            continue
        expected = _AI_ACTION_MAP.get(prop.get("action", ""))
        if expected and expected != item["action"]:
            item["override"] = True
            item["ai_recommended"] = prop.get("action")
            journal.append(
                prov.store,
                "override",
                uid,
                {"ai_recommended": prop.get("action")},
                {"human_action": item["action"]},
                reason=action_by_uid.get(uid, {}).get("reason") or None,
                ref="ledger-ui",
                actor="human",
                ai_recommended=prop.get("action"),
            )

    return applied


def make_server(store, repo, host="127.0.0.1", port=8765, default_variant="a"):
    """127.0.0.1 専用のローカル Web UI サーバーを生成する。"""
    if host not in ("127.0.0.1", "localhost"):
        raise LedgerError("セキュリティのため、ledger ui は 127.0.0.1（localhost）のみで起動できます")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, filename):
            path = UI_ASSETS_DIR / filename
            if not path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"UIファイルが見つかりません: {filename}"})
                return
            body = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urlparse(self.path)
            route = parsed.path.rstrip("/") or "/"
            if route == "/api/state":
                try:
                    with open_provenance(store, repo) as prov:
                        self._send_json(HTTPStatus.OK, build_ui_state(prov))
                except LedgerError as err:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err)})
                return
            if route == "/":
                self._send_html(PROTOTYPE_FILES.get(default_variant, "proto-a-canvas.html"))
                return
            key = route.lstrip("/")
            if key in PROTOTYPE_FILES:
                self._send_html(PROTOTYPE_FILES[key])
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self):
            parsed = urlparse(self.path)
            route = parsed.path.rstrip("/")
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            try:
                payload = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError as err:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"不正なJSONです: {err}"})
                return

            if route == "/api/actions":
                try:
                    with open_provenance(store, repo) as prov:
                        applied = apply_ui_actions(prov, payload.get("actions", []))
                        state = build_ui_state(prov)
                    self._send_json(HTTPStatus.OK, {"applied": applied, "state": state})
                except LedgerError as err:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err)})
                return

            if route == "/api/sync":
                try:
                    with open_provenance(store, repo) as prov:
                        lines = sync_documents(prov)
                        state = build_ui_state(prov)
                    self._send_json(HTTPStatus.OK, {"synced": lines, "state": state})
                except LedgerError as err:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    return ThreadingHTTPServer((host, port), Handler)


def serve_ui(store, repo, *, host="127.0.0.1", port=8765, variant="a", open_browser=True):
    server = make_server(store, repo, host=host, port=port, default_variant=variant)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}/"
    print(f"ledger-flow ローカル承認UIを起動しました: {url}")
    print("  標準UI（Canvas Inspector）: /   比較ギャラリー: /gallery")
    print("終了するには Ctrl+C を押してください。")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n終了しました。")
    finally:
        server.server_close()
