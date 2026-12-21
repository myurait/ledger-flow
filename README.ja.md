[English](README.md) | 日本語

> **アーカイブ済み / 移行のお知らせ**: 本リポジトリはプロトタイプとしてアーカイブされ、後継プロジェクト **[myurait/sdd-ui](https://github.com/myurait/sdd-ui)**（ライブデモ: https://myurait.github.io/sdd-ui/）へ移行しました。今後の開発・利用は `sdd-ui` をご利用ください。

# LEDGER-flow

**Lifecycle Evidence, Development Governance & Review — flow**

仕様・仮説・意思決定のあいだに明示的な親子関係（因果グラフ）を構築し、上位の前提が変わったときに下位の仕様・決定を機械的に「**失効（`invalidated`）**」させることで、矛盾した決定が正の仕様として生き残る事故を防ぐローカルツールです。

> **v0.3 再設計完了（ブランチ: `review/architecture-and-spec-overhaul`）**: オーナー承認（ADR-0001〜0004）に基づき、Doorstop依存と `parents_approved` を撤廃し、4状態モデル・宣言的同期（`ledger sync`）・AI向け失効ガード（`ledger context`）・ローカル承認UI（`ledger ui`：プロトタイプ3案）へ刷新しました。

## 解決したい課題

AI駆動開発（AI-DLCなど）で仕様が上流へ巻き戻った際、古い前提に基づいて決めた下流の仮説・設計判断・作業計画が見直されず、そのまま「正の仕様」として文書に残ってしまう問題を防ぎます。

## 設計の柱（v0.3）

1. **4状態ライフサイクル**: `proposed`（未承認の仮説・親なし仕様）/ `active`（有効）/ `invalidated`（失効：動的算出）/ `discarded`（破棄：履歴保持）。通常の親指定に対する個別承認は行いません（[ADR-0001](spec/adr/0001-drop-parent-approval-gate.md)）。
2. **仕様・決定アイテム単位の宣言的同期**: Markdownの雑文・説明段落は管理対象外とし、仕様・要件・仮説・Q&Aのみをノード化します。AI-DLCの永続ID（`FR`/`NFR`/`AC`/`BR`）や `traceability.json` をそのまま取り込み、二重ID管理を廃止しました（[ADR-0003](spec/adr/0003-spec-item-granularity.md)）。
3. **3段構えの失効ガード**:
   - **執筆時（Write）**: 非ブロッキングで影響失効ノードのみを軽量通知
   - **ゲート時（Gate / `--strict`）**: 未処理の失効・未承認提案が残っていれば通過をブロック
   - **読み込み時（`ledger context`）**: AI向けに「有効な正の仕様」と「参照禁止（失効・破棄済み）」リストを分離出力
4. **ローカル承認Web UI（`ledger ui`）**: ブラウザ上で因果グラフ・親の変更差分・AI復旧提案を見ながら、人間が直接「承認」「再有効化」「親付け替え（Rebind）」「破棄」を確定できます（[ADR-0004](spec/adr/0004-invalidation-guard-and-local-ui.md)）。
5. **ローカル完結・Doorstop非依存**: 純Python＋PyYAMLとGitのみで動作し、外部サーバー不要・特定AIツール非依存です（[ADR-0002](spec/adr/0002-drop-doorstop-dependency.md)）。

## クイックスタート

Python 3.10以上と [uv](https://docs.astral.sh/uv/) が必要です。

```bash
uv tool install git+https://github.com/myurait/ledger-flow
```

リポジトリで初期化し、管理対象の仕様文書を登録します。

```bash
ledger init
ledger doc add docs/requirements.md
```

元の Markdown 文書には `ledger-flow` 専用の管理メタデータを一切書かず、AI-DLC 形式などの自然な仕様 ID（`FR-1` / `FR-1.1` / `ADR-001` 等）のみで記述します（完全非侵襲 Sidecar 原則）。以下は `ledger-flow` 自身の仕様を AI-DLC 形式で記述した導入例です。

```markdown
### FR-1 失効ノードの後続工程への誤用を防ぐ
親ノードの改定または破棄を検知した場合、すべての子孫ノードを動的に失効（invalidated）として算出し、ゲート検査で後続ステージへの進行をブロックする。
```

```bash
ledger answer --origin 一次回答 --text "失効した仕様が正として使われる事故を機械的に防ぎたい" --uid REQ-01
ledger sync
ledger adopt        # 途中導入・親未設定ノードの親候補を推論し、UI承認用の提案として登録
ledger check --strict
```

上位の `FR-1` を改定すると、下位の仕様・回答が自動的に失効します。ローカル承認UIを開いて差分と影響ツリーを確認し、再有効化・親付け替え・破棄を確定できます。

```bash
ledger ui                      # 比較ギャラリー（案A / 案B / 案C を切替可能）
ledger ui --variant a          # 案A: Canvas Inspector（グラフ中心）
ledger ui --variant b          # 案B: Triage Workbench（2ペイン・処理速度重視）
ledger ui --variant c          # 案C: Document-Synced Split（仕様書×グラフ連動）
```

AIエージェントに現在の正の仕様だけを渡す場合：

```bash
ledger context
```

AI-DLC プロジェクトとの統合（`traceability.json`・`rules.md`・質問ファイル・監査ログを一括同期・検査）：

```bash
ledger aidlc sync --record aidlc/spaces/main/intents/<intent>
ledger aidlc check --record aidlc/spaces/main/intents/<intent> --mode gate
```

## テスト

```bash
uv run pytest
```

## ドキュメント

- **仕様正本（`spec/`）**:
  - [spec/00_vision_and_requirements.md](spec/00_vision_and_requirements.md) — ビジョン・要件定義
  - [spec/01_domain_model.md](spec/01_domain_model.md) — ドメインモデル・4状態遷移・失効ルール
  - [spec/02_architecture_and_integration.md](spec/02_architecture_and_integration.md) — アーキテクチャ・ローカルUI・AI-DLC統合設計
  - [spec/03_operations_and_governance.md](spec/03_operations_and_governance.md) — 運用フロー・AIルール・文書管理規約
  - [spec/adr/](spec/adr/) — 設計判断の意思決定記録（ADR-0001〜0004）
- **レビュー・再設計記録（`review/`）**:
  - [review/README.md](review/README.md) — 上位レビュー全体サマリー・意思決定結果
  - [review/01_owner_alignment_audit.md](review/01_owner_alignment_audit.md) — オーナー発言との整合性レビュー
  - [review/02_target_architecture_advice.md](review/02_target_architecture_advice.md) — 俯瞰的最終構成の提言

## ロードマップ

- **Step 1（現在）**: 日本語 UI・日本語テキスト解析を前提に、実プロジェクトでの取り込み互換性・粒度規律・失効復旧フローを安定化。
- **Step 2（次期・Step 1 の課題解消後）**: Web UI / CLI メッセージの多言語化（i18n）、語彙チェック・パーサ・親推論の言語非依存化、英語ドキュメント整備を進め、OSS として広く使える形へ育てる（詳細: `spec/00_vision_and_requirements.md` §7）。

## ライセンス

MIT
