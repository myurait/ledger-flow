---
id: ledger-gate
kind: deterministic
command: bun {{HARNESS_DIR}}/tools/aidlc-sensor-ledger-gate.ts
default_severity: advisory
description: ゲートの直前に、ledger で出所と因果の取り込みと検査を行い、印の一覧を出す (ledger-flow plugin, advisory)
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
timeout_seconds: 240
---

# ledger-gate sensor (ledger-flow)

ステージのゲートの直前に、`ledger` を起動する。

- 保存されたパスから記録ディレクトリが分かれば `ledger aidlc import --record <記録ディレクトリ>` で、質問・回答・ゲートの承認を取り込む
- `ledger import` で、対象の文書の記述を取り込む
- `ledger check --json` で、印と報告を取得する

保存で起動するセンサー (`ledger-write`) が動かなかった間に入った回答も、ここで拾う。印と報告は `findings` に 1 行ずつ入れる。印や報告があっても `pass` は真にする。ゲートは止めない。
