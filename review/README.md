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
| [`04_real_repo_trial_plan.md`](04_real_repo_trial_plan.md) | **実リポジトリ試行項目書**: 実際のプライベート AI-DLC リポジトリへ導入検証するための 5 領域チェックリスト（互換性・1 仕様 1 ノード遵守・親子配置・巻き戻り＆差し替え・大規模＆スコープ運用）とレポート雛形。 |

### 2. 再定義した仕様ドキュメント正本（`spec/`）

| ファイル | 役割 |
|---|---|
| [`../spec/00_vision_and_requirements.md`](../spec/00_vision_and_requirements.md) | **What & Why**: 解決したい課題、ミッション、原則、用語、機能要件（`REQ-01`〜`06`）、非目標。 |
| [`../spec/01_domain_model.md`](../spec/01_domain_model.md) | **ドメインモデル**: ノード粒度・1 意思決定 = 1 ノード原則（`DOM-01`）、出所 5 区分（`DOM-02`）、親子 DAG（`DOM-03`）、4 状態モデル（`DOM-04`）、失効伝播（`DOM-05`）、`replace + rebind` 統一原則（`DOM-06`）。 |
| [`../spec/02_architecture_and_integration.md`](../spec/02_architecture_and_integration.md) | **How**: 軽量 YAML ストア（`ARCH-01`）、宣言的同期（`ARCH-02`）、3 段ガード＆スコープ付きゲート（`ARCH-03`）、Canvas Inspector UI（`ARCH-04`）、AI-DLC プラグイン統合（`ARCH-05`）、AI-DLC 互換性契約（`ARCH-06`）。 |
| [`../spec/03_operations_and_governance.md`](../spec/03_operations_and_governance.md) | **運用と管理**: 日常フロー（`OPS-01`）、オーバーライド引き継ぎ（`OPS-02`）、AI 運用ルール 4 箇条（`OPS-03`）、複雑システム段階導入（`OPS-04`）、文書管理規約（`OPS-05`）。 |
| [`../spec/adr/`](../spec/adr/) | 主要な設計転換 5 件の意思決定記録（ADR-0001〜0005：すべて承認済み・実装反映済み）。 |

### 3. ローカル承認Web UI（`ledger ui`）

`ledger ui` でローカル起動して操作できる。既定の `/` は **Canvas Inspector**（高精細 HTML+SVG ズーム描画・初期 96% 表示・URL ハッシュ `#<UID>` 直接フォーカス・差し替えドラフト・失効クラスタ絞り込み・2 段階 AI プレビュー）。

---

## オーナー意思決定チェックリスト（2026-12-06 全件承認・実装完了）

| # | 論点 | 承認内容 | 反映状態 |
|---|---|---|---|
| **D1** | **親の指定の承認（`parents_approved`）の撤廃** | 廃止し、4状態モデル＋`rebind` に統一（ADR-0001 / `DEC-D1`） | **実装・テスト完了** |
| **D2** | **ノード粒度の再定義** | 仕様・決定アイテム単位＋AI-DLC既存ID・`traceability.json` 統合＋`ledger sync`（ADR-0003 / `DEC-D2`） | **実装・テスト完了** |
| **D3** | **失効ノードのゲート扱い** | 執筆時=advisory / ゲート時=blocking（`--strict`）＋`ledger context`（ADR-0004 / `DEC-D3`） | **実装・テスト完了** |
| **D4** | **承認の主インターフェースとフック簡素化** | ローカルWeb UI（`ledger ui`）中心、Canvas Inspector採用、`UserPromptSubmit` フック撤廃（ADR-0004 / `DEC-D4`） | **実装・テスト完了** |
| **D5** | **最終構成の選択とDoorstop脱却** | Doorstop依存を廃止し、純Python＋PyYAMLの宣言的Sidecar構成へ移行（ADR-0002 / `DEC-D5`） | **実装・テスト完了** |
| **D6** | **失効ノードの修正モデル** | 独立 `revise` は設けず `replace + rebind` に統一（ADR-0005 / `DEC-D6`） | **実装・テスト完了** |
| **D7** | **`replaced_by` 配列化と書き戻し** | 複数ID配列（Split対応）＋汎用Markdown追記書き戻し（ADR-0005 / `DEC-D7`） | **実装・テスト完了** |
| **D8** | **同一ID改定の不変条件** | Markdown直接編集時も子の失効スキップ不可＋AI意味変更上書き禁止（ADR-0005 / `DEC-D8`） | **実装・テスト完了** |
| **D9** | **複雑システム改修向け拡張（P1〜P4）** | `origin=観測`・`--scope` ゲート・ノード単位 `proposals/<UID>.json`・失効クラスタ表示（ADR-0005 / `DEC-D9`） | **実装・テスト完了** |
| **D10** | **粒度規律・高精細UI・AI-DLC互換性契約** | 1意思決定=1ノード（まとめ承認禁止）、高精細ズーム＆`#<UID>`リンク、AI-DLC互換3契約（`OWNER-07`〜`10` / `ARCH-06`） | **実装・テスト完了** |
