"""保存場所のノードと ledger check --json から、承認の画面の試作が取得する JSON を作る。

使い方: python build_data.py <リポジトリ> <名前> <出力の JSON> [<エージェントの提案の JSON>]
エージェントの提案の JSON は {UID: {"action": "再有効化"|"破棄", "text": 理由}} の形。
"""

import json
import subprocess
import sys
from pathlib import Path

import yaml

LEDGER = Path(__file__).resolve().parents[2] / ".venv/bin/ledger"


def load_nodes(store):
    nodes = {}
    for prefix in ("QA", "ST"):
        for path in sorted((store / prefix).glob("*.yml")):
            if path.name.startswith("."):
                continue
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            uid = path.stem
            links = data.get("links") or []
            parents = []
            for link in links:
                if isinstance(link, dict):
                    parents.extend(link.keys())
                else:
                    parents.append(link)
            location = data.get("location") or {}
            nodes[uid] = {
                "uid": uid,
                "prefix": prefix,
                "origin": data.get("origin") or "",
                "state": data.get("state") or "有効",
                "text": str(data.get("text") or "").strip(),
                "path": location.get("path") or "",
                "verbatim_ref": data.get("verbatim_ref") or "",
                "recorded_at": data.get("recorded_at") or "",
                "roles": data.get("roles") or {},
                "parent_uids": parents,
                "approved": dict(data.get("parents_approved") or {}),
                "replaced_by": data.get("replaced_by") or "",
            }
    return nodes


def load_journal(store):
    rows = []
    for path in sorted((store / "log").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def main(repo, name, out, proposals_file=None):
    repo = Path(repo).resolve()
    store = repo / "provenance"
    check = json.loads(
        subprocess.run(
            [str(LEDGER), "check", "--json", "--store", str(store), "--repo", str(repo)],
            check=True, capture_output=True, text=True,
        ).stdout
    )
    nodes = load_nodes(store)
    rows = load_journal(store)
    marks = {mark["uid"]: mark for mark in check["marks"]}
    pending = {r["uid"] for r in check["reports"] if r["kind"] == "親の指定の承認待ち"}
    needs_proposal = {r["uid"] for r in check["reports"] if r["kind"] == "ユーザーへの提案が要る仕様"}
    unapproved = {r["uid"] for r in check["reports"] if r["kind"] == "承認されていない補完"}
    discards = {row["uid"]: row for row in rows if row.get("op") == "discard"}

    children = {uid: [] for uid in nodes}
    for uid, node in nodes.items():
        for parent in node["parent_uids"]:
            if parent in children:
                children[parent].append(uid)

    lines_of = {}
    for path in {node["path"] for node in nodes.values() if node["path"]}:
        document = repo / path
        if document.is_file():
            lines_of[path] = document.read_text(encoding="utf-8").splitlines()

    def line_of(node):
        for number, line in enumerate(lines_of.get(node["path"], []), start=1):
            if f"[{node['uid']}]" in line:
                return number
        return 0

    proposals = json.loads(Path(proposals_file).read_text(encoding="utf-8")) if proposals_file else {}

    result = []
    for uid, node in nodes.items():
        asks = []
        if uid in marks:
            asks.append("失効")
        if uid in pending:
            asks.append("承認待ち")
        if uid in needs_proposal:
            asks.append("提案が要る仕様")
        if uid in unapproved:
            asks.append("承認されていない補完")
        if node["state"] == "破棄":
            asks.append("破棄")
        entry = {
            "uid": uid,
            "prefix": node["prefix"],
            "origin": node["origin"],
            "state": node["state"],
            "text": node["text"],
            "path": node["path"],
            "line": line_of(node),
            "proposal": proposals.get(uid),
            "verbatim_ref": node["verbatim_ref"],
            "recorded_at": node["recorded_at"],
            "parents": [
                {"uid": p, "role": node["roles"].get(p, ""), "origin": nodes.get(p, {}).get("origin", ""),
                 "state": nodes.get(p, {}).get("state", ""), "text": nodes.get(p, {}).get("text", "")}
                for p in node["parent_uids"]
            ],
            "children": sorted(children[uid]),
            "approved": {k: node["approved"].get(k) for k in ("ref", "at")} if node["approved"] else None,
            "asks": asks,
            "mark": marks.get(uid),
        }
        if node["state"] == "破棄":
            row = discards.get(uid, {})
            replaced = node["replaced_by"]
            entry["discard"] = {
                "said": row.get("said", ""), "ref": row.get("ref", ""), "at": row.get("ts", ""),
                "replaced_by": replaced, "replaced_text": nodes.get(replaced, {}).get("text", ""),
            }
        result.append(entry)

    untagged = {}
    for report in check["reports"]:
        if report["kind"] == "タグの無い記述":
            location, _, body = report["detail"].partition(" ")
            path, _, line = location.rpartition(":")
            untagged.setdefault(path, []).append({"line": int(line) if line.isdigit() else 0, "text": body})

    Path(out).write_text(
        json.dumps({"name": name, "nodes": result, "untagged": untagged}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main(*sys.argv[1:5])
