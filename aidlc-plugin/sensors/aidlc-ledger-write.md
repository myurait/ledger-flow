---
id: ledger-write
kind: deterministic
command: bun {{HARNESS_DIR}}/tools/aidlc-sensor-ledger-write.ts
default_severity: advisory
description: 成果物と質問ファイルの保存のたびに、ledger で出所と因果の取り込みと検査を行う (ledger-flow plugin, advisory)
category: document-provenance
fire_on: write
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

# ledger-write sensor (ledger-flow)

成果物と質問ファイルが保存されるたびに、`ledger` を起動する。

- 保存されたパスから記録ディレクトリが分かれば `ledger aidlc import --record <記録ディレクトリ>` で、質問・回答・ゲートの承認を取り込む
- `ledger import` で、対象の文書の記述を取り込む
- `ledger check --json` で、印と報告を取得する

印と報告は `findings` に 1 行ずつ入れる。印や報告があっても `pass` は真にする。作業は止めない。

`ledger` が入っていない、または失敗したときも `pass` は真で、その内容を `findings` に入れる。
