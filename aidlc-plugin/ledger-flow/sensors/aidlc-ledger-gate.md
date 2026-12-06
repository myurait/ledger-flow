---
id: ledger-gate
kind: deterministic
command: bun {{HARNESS_DIR}}/tools/aidlc-sensor-ledger.ts --mode gate
default_severity: blocking
description: ステージゲート直前に ledger-flow で失効・未承認提案を検査し、未処理が残っていれば通過をブロックする
category: document-provenance
fire_on: gate
matches: "**/intents/**/*.md"
input_schema:
  output_path: string
  stage_slug: string
output_schema:
  pass: boolean
  findings: string[]
  findings_count: integer
timeout_seconds: 120
---

# ledger-gate sensor (ledger-flow v0.3)

ゲート直前に `ledger aidlc check --mode gate --json` を実行する。未処理の失効ノード（`invalidated`）または未承認の提案（`proposed`）が残っている場合は `pass: false` を返し、矛盾した仕様のまま後続ステージへ進むことを防ぐ。
