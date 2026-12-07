import json
import threading
from urllib.request import Request, urlopen

import pytest

from conftest import parse_json
from ledger_flow.errors import LedgerError
from ledger_flow.ui_server import make_server


def _http_json(url, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = Request(url, data=data, headers=headers, method=method)
    with urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_ui_server_rejects_non_localhost(init_repo):
    with pytest.raises(LedgerError):
        make_server(init_repo / "provenance", init_repo, host="0.0.0.0", port=0)


def test_ui_server_serves_three_prototypes_and_e2e_decisions(init_repo, run_ledger):
    doc = init_repo / "docs/spec.md"
    doc.parent.mkdir(parents=True)
    doc.write_text(
        "### [FR1] 検索はタスク単位\n<!-- ledger: origin=整理 parents=REQ-1 -->\n単一タスク。\n\n"
        "### [AC1] 500ms以内応答\n<!-- ledger: origin=整理 parents=FR1 -->\n500ms以内。\n\n"
        "### [SPEC-old] 旧連番キー\n<!-- ledger: origin=整理 parents=REQ-1 -->\n連番。\n\n"
        "### [SPEC-new] 新UUIDキー\n<!-- ledger: origin=整理 parents=REQ-1 -->\nULID。\n\n"
        "### [SPEC-url] URLにキーを使う\n<!-- ledger: origin=整理 parents=SPEC-old -->\nURLパス。\n\n"
        "- [SPEC-hyp] 夜間バッチは3時 <!-- ledger: origin=補完 -->\n",
        encoding="utf-8",
    )
    run_ledger(init_repo, "doc", "add", "docs/spec.md")
    run_ledger(init_repo, "answer", "--origin", "一次回答", "--text", "検索機能", "--uid", "REQ-1")
    run_ledger(init_repo, "sync")

    # Trigger rollback: revise FR1 & discard SPEC-old with replacement SPEC-new
    doc.write_text(doc.read_text(encoding="utf-8").replace("単一タスク。", "タスクグループ単位。"), encoding="utf-8")
    run_ledger(init_repo, "sync")
    run_ledger(init_repo, "discard", "SPEC-old", "--replaced-by", "SPEC-new", "--reason", "ULIDへ変更")
    run_ledger(init_repo, "propose", "AC1", "--action", "再有効化", "--text", "そのまま成立")
    run_ledger(init_repo, "propose", "SPEC-url", "--action", "親付け替え", "--text", "SPEC-newへ付け替え", "--suggest-parent", "SPEC-new")

    server = make_server(init_repo / "provenance", init_repo, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # Verify default / serves finalized Canvas Inspector, plus /gallery, /b, /c
        for route, marker in (
            ("/", "Canvas Inspector"),
            ("/a", "d-sticky-top"),
            ("/a", "previewRibbon"),
            ("/a", "gh-diff"),
            ("/gallery", "プロトタイプ比較"),
            ("/b", "Triage Workbench"),
            ("/c", "Document-Synced Split"),
        ):
            with urlopen(base + route, timeout=5) as resp:
                html = resp.read().decode("utf-8")
                assert resp.status == 200
                assert marker in html

        # Fetch live state including document content for Document Flow tab
        status, state = _http_json(base + "/api/state")
        assert status == 200
        assert state["gate_blocked"] is True
        assert state["documents"][0]["content"] and "FR1" in state["documents"][0]["content"]
        by_uid = {n["uid"]: n for n in state["nodes"]}
        assert by_uid["AC1"]["effective_status"] == "invalidated"
        assert by_uid["SPEC-url"]["effective_status"] == "invalidated"
        assert by_uid["SPEC-hyp"]["effective_status"] == "proposed"
        assert by_uid["AC1"]["proposal"]["action"] == "再有効化"

        # Commit batch decisions via Web UI API: revalidate AC1, rebind SPEC-url -> SPEC-new, approve SPEC-hyp
        status2, res = _http_json(
            base + "/api/actions",
            method="POST",
            body={
                "actions": [
                    {"uid": "AC1", "action": "revalidate", "reason": "UI確認済"},
                    {"uid": "SPEC-url", "action": "rebind", "parents": ["SPEC-new"], "reason": "後継へ付け替え"},
                    {"uid": "SPEC-hyp", "action": "approve", "reason": "3時でOK"},
                ]
            },
        )
        assert status2 == 200
        assert res["state"]["gate_blocked"] is False
        assert res["state"]["counts"]["invalidated"] == 0
        assert res["state"]["counts"]["proposed"] == 0
    finally:
        server.shutdown()
        server.server_close()

    # CLI strict gate now passes!
    gate_after = run_ledger(init_repo, "check", "--strict", "--json")
    assert gate_after.returncode == 0
    assert parse_json(gate_after)["gate_blocked"] is False
