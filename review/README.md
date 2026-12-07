# ledger-flow 上位レビューおよび再設計成果物

このディレクトリおよび `spec/` には、オーナー視点から現行の `ledger-flow` 試作を俯瞰レビューした結果、承認済みの設計方針（ADR-0001〜0004）、および再設計フェーズ（v0.3）の実装・Web UIプロトタイプ3案の案内をまとめている。

※比較参照のため、旧設計文書群 `design/` はそのまま残している。

---

## ドキュメント・成果物案内

### 1. レビュー成果物（`review/`）

| ファイル | 内容 |
|---|---|
| [`01_owner_alignment_audit.md`](01_owner_alignment_audit.md) | **成果物1**: オーナーの発言・本質要求に対する照合レビュー。適切に作られている箇所と、Claudeの曲解・過剰設計・実装乖離の8項目を根拠付きで洗い出した。 |
| [`02_target_architecture_advice.md`](02_target_architecture_advice.md) | **成果物2**: 俯瞰的視点からの最終構成案とアドバイス。5つの設計転換、最終構成の2案（宣言的Sidecar型 vs Node-First型）の比較、AI-DLCとの棲み分け、移行ロードマップ、既存ドキュメント整理方針。 |
| [`03_brownfield_and_revision_strategy.md`](03_brownfield_and_revision_strategy.md) | **追加分析**: 失効ノードの修正動線（`revise` の迂回リスクと `replace + rebind` 統一案の検証）および過剰に複雑化した既存システムの AI-DLC 改修における機能性分析・拡張ロードマップ（D6〜D9）。 |

### 2. 再定義した仕様ドキュメント正本（`spec/`）

| ファイル | 役割 |
|---|---|
| [`../spec/00_vision_and_requirements.md`](../spec/00_vision_and_requirements.md) | **What & Why**: 解決したい課題、ミッションクリティカルな要求、用語定義、スコープと非目標。 |
| [`../spec/01_domain_model.md`](../spec/01_domain_model.md) | **ドメインモデル**: ノード粒度、出所4区分、親子関係（DAG）、4状態ライフサイクル、失効伝播・再有効化・親付け替え・破棄のルール。 |
| [`../spec/02_architecture_and_integration.md`](../spec/02_architecture_and_integration.md) | **How**: Doorstop非依存の軽量ストレージ、宣言的同期（`ledger sync`）、AI向け失効ガード（`ledger context`）、ローカル承認UI（`ledger ui`）、AI-DLC統合設計。 |
| [`../spec/03_operations_and_governance.md`](../spec/03_operations_and_governance.md) | **運用と管理**: 日常の開発フロー、既存プロジェクト導入手順、AIエージェントへのルール、ドキュメント・ADR管理規約。 |
| [`../spec/adr/`](../spec/adr/) | 主要な設計転換4件の意思決定記録（ADR-0001〜0004：すべて承認済み・v0.3反映済み）。 |

### 3. ローカル承認Web UI プロトタイプ3案（再設計フェーズ最終成果物）

`ledger ui` でローカル起動して比較・実操作できるほか、各HTMLファイル単体でも見本シナリオ（仕様巻き戻り13ノード）で対話シミュレーション可能。

| 案 | ファイル / ルート | 特徴 |
|---|---|---|
| **比較ギャラリー** | [`../src/ledger_flow/ui_assets/index.html`](../src/ledger_flow/ui_assets/index.html) (`/`） | ゲート状態サマリーと3案の比較ランチャー |
| **案A: Canvas Inspector** | [`../src/ledger_flow/ui_assets/proto-a-canvas.html`](../src/ledger_flow/ui_assets/proto-a-canvas.html) (`/a`) | 現行試作の正統進化。全面グラフ＋ドラッグパン/ホイールズーム＋因果パス強調＋右ドック型インスペクタ＋Rebindピッカー＋直接確定バー |
| **案B: Triage Workbench** | [`../src/ledger_flow/ui_assets/proto-b-triage.html`](../src/ledger_flow/ui_assets/proto-b-triage.html) (`/b`) | 処理速度重視の2ペイン。左に上流→下流トポロジカル順キュー＆進捗バー、右に局所グラフ＋差分＋キーボード操作（`J/K`・`1/2/3`）＋AI推奨一括選択 |
| **案C: Document-Synced Split** | [`../src/ledger_flow/ui_assets/proto-c-docsplit.html`](../src/ledger_flow/ui_assets/proto-c-docsplit.html) (`/c`) | 仕様書ファースト。左に文書ストリーム（失効箇所の赤帯警告＋`ledger context` リアルタイムプレビュータブ）、右に連動因果グラフ＋詳細操作パネル |

---

## オーナー意思決定チェックリスト（2026-12-06 全件承認・実装完了）

| # | 論点 | 承認内容 | 反映状態 |
|---|---|---|---|
| **D1** | **親の指定の承認（`parents_approved`）の撤廃** | 廃止し、4状態モデル＋`rebind` に統一（ADR-0001） | **実装・テスト完了** |
| **D2** | **ノード粒度の再定義** | 仕様・決定アイテム単位＋AI-DLC既存ID・`traceability.json` 統合＋`ledger sync`（ADR-0003） | **実装・テスト完了** |
| **D3** | **失効ノードのゲート扱い** | 執筆時=advisory / ゲート時=blocking（`--strict`）＋`ledger context`（ADR-0004） | **実装・テスト完了** |
| **D4** | **承認の主インターフェースとフック簡素化** | ローカルWeb UI（`ledger ui`）中心、プロトタイプ3案作成、`UserPromptSubmit` フック撤廃（ADR-0004） | **実装・テスト・3案完了** |
| **D5** | **最終構成の選択とDoorstop脱却** | Doorstop依存を廃止し、純Python＋PyYAMLの宣言的Sidecar構成（案A）へ移行（ADR-0002） | **実装・テスト完了** |
