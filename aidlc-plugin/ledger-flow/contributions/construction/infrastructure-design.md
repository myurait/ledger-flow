---
target: infrastructure-design
plugin: ledger-flow
adds:
  sensors:
    - ledger-write
    - ledger-gate
fragments:
  - anchor: end-of-steps
    order: 100
---

## fragment: end-of-steps

### Step (ledger-flow): 仕様の因果同期と失効チェック

ステージ開始前に `ledger context` で有効な仕様と参照禁止（失効・破棄済み）ノードを確認する。成果物では AI-DLC の既存ID（`FR`/`NFR`/`AC`/`BR`）や宣言的メタデータで前提を明示し、親を記述できない仕様・補完は `proposed` として提案する。ゲート前に未処理の失効ノードがあれば `ledger propose` で復旧案を作成し、ユーザーに `ledger ui` での確定を依頼する。
