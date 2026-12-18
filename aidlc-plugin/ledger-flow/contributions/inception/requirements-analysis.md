---
target: requirements-analysis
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

ステージ開始前に `ledger context` で有効な仕様と参照禁止（失効・破棄済み）ノードを確認する。元の AI-DLC 成果物には `<!-- ledger: ... -->` 等の管理メタデータを一切書かず（完全非侵襲 Sidecar 原則）、既存ID（`FR`/`NFR`/`AC`/`BR`/`ADR`）をそのまま利用しつつ、親リンクや提案は `provenance/` 側（`ledger register` / `ledger propose` / `ledger adopt`）で管理する。ゲート前に未処理の失効ノードがあれば `ledger propose` で復旧案を作成し、ユーザーに `ledger ui` での確定を依頼する。
