# システム構成と統合設計

本書では、`spec/01_domain_model.md` で定義したドメインモデルを実装するための、軽量・ローカル完結・AIツール非依存のシステム構成を定義する。

---

## 1. 全体アーキテクチャ（推奨：宣言的Sidecar ＋ ローカル承認UI型）

```mermaid
flowchart TB
  subgraph DOCS["定義文書（Git管理）"]
    M1["AI-DLC成果物 / 質問ファイル / traceability.json"]
    M2["汎用Markdown設計書・作業計画書（PDA等）"]
  end

  subgraph CORE["ledger-flow コア（純Python・Doorstop非依存）"]
    P["Sync / Parser\n宣言的タグ・AI-DLC IDからノード同期"]
    E["Invalidation Engine\n動的失効計算・整合性検証"]
    C["Context Builder\n有効仕様 / 失効禁止リスト抽出"]
    U["Local Web UI（ledger ui）\nグラフ閲覧・差分比較・承認確定"]
  end

  subgraph STORE["provenance/（Git管理）"]
    N["nodes/<id>.yml（1ノード1YAML）"]
    L["log/<host>-<clone>.jsonl（追記専用履歴）"]
    F["config.yml（対象文書・スキーマ設定）"]
  end

  subgraph ADAPTER["薄い接続層"]
    A1["AI-DLC plugin\nwrite=軽量通知 / gate=失効ガード"]
    A2["pre-commit / CI / 汎用フック（任意）"]
  end

  DOCS -- "ledger sync" --> P
  P --> STORE
  STORE --> E
  E --> C
  E --> U
  U -- "人間が直接確定" --> STORE
  C -- "正の仕様コンテキスト" --> AI["AIエージェント"]
  ADAPTER --> CORE
```

### 設計上の4つの柱

1. **Doorstop非依存の軽量ストレージ**: PyYAML と標準ライブラリ（`hashlib`, `json`, `http.server` 等）のみで実装する。外部サーバー・重量級トレーサビリティツールへの依存を持たない。
2. **宣言的同期（Declarative Sync）**: AIに1文ごとにCLIコマンドを逐次実行させる手続き型運用をやめ、文書内の宣言的メタデータおよびAI-DLCの既存ID構造から一括同期（`ledger sync`）できる構造にする。
3. **3段構えの失効ガード**: 編集時は軽量通知、ゲート時は未処理失効のブロック（または明示受容）、AI読み込み時は `ledger context` による有効仕様・失効禁止リストの明示供給を行う。
4. **ローカルWeb UI（`ledger ui`）を人間の中核インターフェースにする**: 承認・再有効化・親付け替え・破棄の確定操作をブラウザ上で人間が直接実行することで、AIの勝手な失効解除を構造的に防ぎ、特定AIツール専用フック（`--prompt` 強制）を不要にする。

---

## [ARCH-01] ストレージ設計（`provenance/`）

Doorstopの `QA/`・`ST/` という人工的な2階層や未使用フィールドを廃止し、シンプルで人間にも読みやすい純粋なYAML形式にする。

```text
<repository>/
└── provenance/
    ├── config.yml                  # スキーマバージョン、対象文書パス、ベースラインコミット
    ├── nodes/                      # 1ノード1ファイル
    │   ├── FR1.yml                 # AI-DLCの永続IDをそのまま使用した例
    │   ├── SPEC-k7f3q9xa.yml       # 汎用Markdownの仕様ノード例
    │   └── QA-m4n8p2bc.yml         # 質問・回答ノード例
    ├── proposals/                  # AIが起票した失効復旧提案（ノード単位 <UID>.json でブランチ競合を抑止）
    ├── log/
    │   └── <host>-<clone>.jsonl    # 追記専用ログ（クローンごとに分離しマージ衝突を防止）
    └── .clone-id                   # ローカル識別子（.gitignore対象）
```

### ノードYAMLの最小スキーマ例

```yaml
id: BR1.1
kind: spec                      # question | answer | spec
origin: 整理                    # 一次回答 | 承認 | 整理 | 補完 | 観測 | ""（導入前ベースライン）
status: active                  # proposed | active | discarded
location:
  path: aidlc/spaces/main/intents/auth/construction/u1/functional-design/rules.md
  anchor: BR1.1                 # 見出し・ID・タグ等の位置識別子
parents:
  - id: QA-m4n8p2bc
    role: 前提                  # 対象 | 前提
    hash: "9TcFUzsQ..."         # 紐付け・再有効化時点の親フィンガープリント
text: |
  失効状態はノードファイルへ永続化せず、検査時に親ハッシュの比較から動的に算出する。
recorded_at: "2026-12-05T10:34:09Z"
verbatim_ref: ""                # answerの場合、監査ログ行や決定記録などの参照
replaced_by: []                 # discardedの場合、後継ノードIDの配列（Split対応）
```

### Git運用との親和性
- 1ノード1ファイル＋ノード単位 `proposals/<UID>.json`＋クローン別JSONLログにより、複数ブランチ・worktreeでの並行編集でもマージコンフリクトが起きにくい。
- `.gitattributes` に `provenance/** linguist-generated=true` を設定し、PR差分での可読性を保つ。
- 検査・表示・コンテキスト生成コマンドはファイルを一切変更しない（リードオンリー）。

---

## [ARCH-02] 非侵襲同期（`ledger sync`）と Sidecar 管理

AI がドキュメントを執筆する際、元の Markdown 文書を管理メタデータで汚染せず、**自然な永続 ID 付きの文書を `ledger sync` で読み取り専用に同期し、因果・世代・履歴はすべて `provenance/` 側で独立管理する**（完全非侵襲 Sidecar 原則）。

### 3.1 AI-DLCプロジェクトでの取り込み（既存資産の直接活用・書式警告・途中導入）
- **永続IDと `traceability.json`**: `FR` / `NFR` / `AC` / `BR` / `ADR`（ハイフン有無双方に対応）の ID と、`of`・`source`・`traceability.json` のマッピングをそのままノードおよび親リンクとして取り込む。二重 ID（`[ST-xxx]`）を付与させない。見出し・箇条書きに加え、先頭列が `ID` 系ヘッダである Markdown 仕様定義テーブルの行も仕様アイテムとして抽出する（先頭列が `要件` 等のトレーサビリティ参照表は重複抽出しない）。本文のない章見出しラベルはノード化せず子仕様へ文脈を引き継ぎ、複数文書に同一 ID 参照があっても上流正本を上書きしない。`memory.md` および `review-iteration-*.md` 等の作業・レビュー反復ログは仕様文書から除外する。
- **質問ファイルと監査ログ（意思決定 Q&A と運用メタ質問の分離）**: `*-questions.md` の `## Q<n>.` / `### Q<n>.` / `## Q-<n>` / `## Question <n>` / `## Question Q-<n>` / `### Question R-<n>` と `[Answer]:`、および監査ログを取り込む。回答済みの 1 対 1 Q&A は単体成文の原則に基づき 1 枚の完結した決定ノードへ統合する。
  - **機械的プレフィルタ**: `ledger aidlc sync` は振り返り・一括承認等の定型運用メタ見出し（`Question L*`, `Plan Approval`, `Consolidated Summary Confirmation`）を事前除外する。
  - **エージェントによる境界ケース処理**: `DOM-01` の分離基準に基づき、通常番号の Q&A として取り込まれた中に運用メタ質問が混入した場合は `ledger propose <UID> --action 破棄` で除外を提案し、逆に運用メタ質問の回答欄へ実質的な仕様変更・制約が追記された場合はメタ質問ごと取り込まずその仕様判断のみを独立した意思決定ノードとして起票する。
- **Intent Capture の出所タグ**: `[desc]`, `[Q<n>]`, `[memory:<id>]`, `[assumption]` をそのまま `origin` および親リンクへ変換する。
- **書式警告（ID 未付与）**: 管理対象の AI-DLC 文書内に永続 ID・宣言タグを持たない見出しセクションがある場合、例外パースは行わず 1 件ずつ書式警告（advisory）として報告する。
- **途中導入フロー（2 段ハイブリッド：`ledger adopt` ＋ エージェント意味推論）**: 既存 AI-DLC 成果物への途中導入時は「親なし active」の例外状態を作らず、初回 1 回限りのオンボーディングとして以下の 2 段で親候補を提案し、`ledger ui` 上のユーザー承認を経て新規導入と同一のグラフ状態へ収束させる。
  1. **第 1 段（決定論的 `ledger adopt`）**: ID 階層・クロスステージ明示 Q&A 参照・同ステージ明示 `Q<n>/R<n>` 参照・上流仕様 ID の明示参照のみで確実な親候補を誤爆ゼロで提案する（一般的な単語重複による機械照合は禁止）。
  2. **第 2 段（エージェント／LLM による意味推論）**: 第 1 段で未解決となったノードと未結合の下流 Q&A を対象に、エージェントが文書文脈を読んで「起点仕様として親なし承認が妥当か／どの上流仕様・Q&A に依拠するか」を判定し、`ledger propose` で根拠付き提案を積む。

### 3.2 汎用 Markdown 文書（独自設計書・PDA 等）での完全非侵襲 Sidecar 運用
- **絶対原則（完全非侵襲）**: AI-DLC 成果物か独自設計書かを問わず、**元の Markdown 文書（オリジン）に `<!-- ledger: ... -->` のような管理メタデータを記述せず、`ledger-flow` から元文書への書き戻し・改変も一切行わない**。
- 元文書は自然な見出し・永続 ID（例：`### [SPEC-auth-01] ...` や `### FR-1.1: ...`）のみで記述し、本文コピー（スナップショット）・出所（`origin`）・親子リンク（`parents`）・世代 ID・履歴はすべて `provenance/` 側で独立管理する。
- `ledger sync` は元文書を読み取り専用で走査し、以下を一方向で同期する：
  1. 新規に現れた仕様アイテムをノードとして登録（親未設定のため `status: proposed`）。
  2. 既存ノードの本文コピーが変わっていれば `provenance/nodes/` 側のスナップショットを更新し、追記ログに記録（下流ノードは動的に失効する）。
  3. 文書から削除されたノードがあれば「削除検知（要破棄確認）」として報告。
- 親子リンクの付与は、執筆 AI による `ledger register` / `ledger propose`、または途中導入時の `ledger adopt` ＋ `ledger ui` 承認を通じて `provenance/` 側のみで完結させる。

---

## [ARCH-03] AI向け失効ガード（`ledger context`）とスコープ付きゲート

「失効した仕様が正として使われてしまう」事故を防ぐため、3つの接点で防御を行う。

### 4.1 執筆時（Writeフック / `ledger-write` センサー）：軽量通知のみ
- 保存されたファイルに直接関係する失効ノードと新規提案のみを簡潔に返す（最大でも影響サマリー数行）。
- 作業は止めない。関係のない未タグ警告を数百行返さない。

### 4.2 ゲート時（`ledger-gate` センサー / `ledger check --strict`）：スコープ付き失効ガード
- ステージ承認ゲートまたはマージ前チェックで、**未処理の `invalidated` ノードまたは `proposed`（未承認仮説）が残っている場合、デフォルトで不合格（blocking）** とする。
- 並行改修時に他 Intent の未処理失効で巻き込みブロックされないよう、`--scope <doc|id-prefix>` で対象スコープを絞り込んでゲート判定できる。
- 通過するには、人間が `ledger ui`（またはCLI）で再有効化・親付け替え・差し替え・破棄を確定する必要がある。

### 4.3 読み込み時（`ledger context`）：AIへの安全な仕様コンテキスト供給
- 後続ステージや新規セッション開始時に、`ledger context` を実行すると、次を構造化して出力する：
  1. **AI推奨と異なるユーザー確定判断（`overrides`）**: ユーザーが AI 推奨を意図的に覆した判断と確定メモ
  2. **参照禁止リスト（`invalidated` / `discarded`）**: 文書に残っていても**正の仕様として扱ってはならない**ノード一覧と失効理由
  3. **未承認仮説一覧（`proposed`）**: まだ確定していないAIの提案一覧
  4. **有効仕様一覧（`active`）**: 参照してよい正の仕様とID

---

## [ARCH-04] ローカル承認UI（`ledger ui`：Canvas Inspector）

グラフ中心の **Canvas Inspector** を標準のローカル承認UI（`127.0.0.1` バインド、外部通信なし）として採用する。

### UIの構成とワークフロー
1. **全体俯瞰キャンバス・ステージ枠レイアウト・3 状態ハイライト・複数リポジトリ切替**:
   - AI-DLC ステージを色付き枠で囲み、各ステージ内を縦破線罫線で **起点仕様 → Q&A → Q&A 派生仕様** の順に展開する（因果階層ビューへの切替も可能）。別ステージを遡る手戻り・新規発行（逆流）は上側迂回のフィードバック点線アーチで可視化する。
   - 未選択時は落ち着いた俯瞰表示（全エッジをカード裏へ配置）、選択時は「選択中・関連チェーン・非関連」の 3 状態で明確にコントラストを分け、選択カードに直接つながるリンクのみ前面へ表示する。通常の 2 本指スクロール／ホイールでパン、ピンチイン・アウト／`Ctrl`+ホイールで高精細ズームを行う。
   - `ledger ui --add-repo <path>` により単一ポート上で複数リポジトリを切り替えられる。
2. **クエリパラメータ＆URL ハッシュ（`?project=<id>#<UID>`）による永続フォーカス**: 選択中のリポジトリとノードを `?project=<id>#<UID>` として URL に保持し、リロード後も同一コンテキストを復元する。ドロワー上部の `#` ボタンからワンクリックでリンクをコピーできる。
3. **スティッキー上部提案バー＋本文初期表示のインスペクタ（幅リサイズ可能）**:
   - **上部固定エリア（常時表示）**: ステータスバッジ・ステージ・UID・`#`・ファイル名・タイトルに加え、コンパクトな AI 提案バー（提案アクション・提案親ジャンプチップ・`承認` / `承認して次へ` / `手動 ▾`）を固定配置する。
   - **詳細タブ（初期表示）**: カードを開いた瞬間に Markdown 本文全文と提案親ノードのプレビューを同一画面に表示し、タブ往復なしで判断できる。
   - **失効・差分タブ（失効時）**: 変更箇所と前後コンテキストのみを表示する折りたたみ差分（プレビュー／Split／Unified）に加え、照合用の自ノード本文を併設する。破棄ノードの記録パネルでは `replaced_by`（後継）と `discarded_by`（破棄根拠）の双方をジャンプチップで辿れる。
   - **原文で確認・管理データタブ**: 原文内の位置づけ、親子一覧、履歴ログ、および `ledger context`（AI コンテキスト）を確認できる。
4. **AI推奨案の2段階プレビュー＆承認フロー**:
   - 「AI推奨案をプレビュー」で適用後の全体像・変更一覧テーブル・ゲート通過可否を俯瞰確認したうえで、第2段階の「プレビューを承認して確定」で一括反映する。
5. **非侵襲な即時反映と履歴記録**: 確定操作によりバックエンドが上位ノードから順に `provenance/nodes/` と `provenance/log/` のみを直接更新する（元の Markdown 文書への書き戻しは行わない）。

---

## [ARCH-05] AI-DLCプラグインのスリム化統合

AI-DLCプラグイン（`aidlc-plugin/ledger-flow/`）は、以下の原則で簡素化する。

1. **ワーカーの重複排除**: `write` と `gate` でワーカー実装を重複させず、単一センサー `aidlc-sensor-ledger.ts` でモード引数（`--mode write|gate`）により責務を分ける。
2. **ステージ適用範囲の適正化**: 仕様・設計・計画を扱うステージ（ideation / inception / constructionの設計系）を主対象とし、単なるデプロイ実行やビルド実行ステージに無意味な定型プロンプトを一律注入しない。
3. **`ledger aidlc check` 1回の呼び出しに統合**: センサー起動ごとに複数プロセスを立ち上げるのではなく、`ledger aidlc check --record <dir> --mode <write|gate>` の1コマンド内で同期・検査・JSON出力を完結させる。

---

## [ARCH-06] AI-DLCワークフローとの互換性契約

`ledger-flow` は AI-DLC ワークフローを補完するツールであるため、AI-DLC の既存運用・成果物フォーマット・ステージ進行を破壊しないための互換性契約を次の 3 点で規定する。

1. **バージョン互換ポリシーと安全フォールバック契約**:
   - 互換対象インターフェースは、AI-DLC プラグイン標準（`sensors/`, `tools/`, `overlays`, `memory/`）、センサー入出力契約（`--output-path`, `{pass, findings, findings_count}`, 未導入時 `exit 127`）、および AI-DLC 成果物書式（`traceability.json`、`*-questions.md`（`Q<n>` / `Question <n>` / `Question Q-<n>` / `Question R-<n>` および運用メタ質問除外）、`audit/*.md`、`source-of-truth` YAML ブロック、`FR`/`NFR`/`AC`/`BR`/`ADR` 永続 ID・仕様定義テーブル、`memory.md` / `review-iteration-*.md` の除外）とする。
   - AI-DLC 本体のアップデート等により `traceability.json` や質問・監査ファイルの書式が想定外になった場合でも、`ledger aidlc sync/check` はクラッシュせず構造化された互換性警告（`報告: ...（互換性フォールバック）`）を出して安全に継続する。
   - これら書式・フォールバック・センサー契約は自動契約テスト（`tests/test_aidlc_integration.py`, `tests/test_aidlc_212_compat.py`）で継続検証する。
2. **完全非侵襲 Sidecar 契約（元文書への書き戻し・メタデータ汚染の全面禁止）**:
   - AI-DLC 管理下の成果物（`aidlc/spaces/...`）か汎用 Markdown 設計書（`docs/`, `spec/` 等）かを問わず、**`ledger-flow` から元の Markdown 文書へ直接書き戻し・コメント挿入を行わない**（`ledger replace` は常に `markdown_written: false` を返し、`provenance/` 側のみで世代交代と履歴管理を完結させる）。
   - 元文書の修正自体は人間または AI ワークフロー側が通常の Markdown 編集として行い、`ledger sync`（一方向の読み取り専用同期）で本文コピーと失効状態を最新化する。
3. **ゲート遮断後の AI-DLC 側への復帰プロトコル**:
   - `ledger-gate` センサーが未処理の失効・未承認提案により `pass: false`（`blocking`）でステージ進行を止めた場合、次の 4 手順で復帰する：
     1. オーナーが `ledger ui` を開き、失効差分と AI 提案を確認して確定する（AI との会話で特定ノードを指す場合は `?project=<id>#<UID>` または `#<UID>` リンクを用いる）。
     2. 確定後、AI は `ledger context` を再読み込みし、最新の有効仕様・参照禁止リスト・オーバーライド記録（`overrides`）をコンテキストへ反映する。
     3. オーナーが AI 推奨を覆したノード（`overrides`）がある場合、AI は実装前に 1 往復だけ意味的解釈をすり合わせ、該当の `override` 記録と合意内容を AI-DLC ステージの **Adversarial Reviewer** へ引き継ぐ。
     4. AI-DLC のゲート再評価を実行し、`ledger-gate` が `pass: true` になったことを確認して次ステージへ進む。

---

## [ARCH-07] 汎用 SDD アダプタ（Kiro / cc-sdd・GitHub Spec Kit）と整合度評価（`ledger sdd sync` / `ledger eval`）

AI-DLC 以外の主要な仕様駆動開発（SDD）フレームワークの成果物に対しても、完全非侵襲 Sidecar 原則のまま因果グラフを構築・可視化・検証できるようにする。

### 対象フレームワークと抽出・親推論ルール
1. **Kiro / cc-sdd（`.kiro/specs/<feature>/`）**
   - `requirements.md`（`### Requirement N:` → `REQ-N`）、`design.md`（コンポーネント契約 `| Requirements | N, M |` → `COMP-*`）、`tasks.md`（`- [ ] N.M ...` ＋ `_Requirements: N_` → `TASK-N.M`）を非侵襲で抽出する。
   - `ledger adopt` でコンポーネント・タスクの明示的な要件参照を決定論的に親候補として提案する。
2. **GitHub Spec Kit（`specs/<nnn>-<feature>/`）**
   - `spec.md`（`User Story N` → `US-N`、`FR-*`、`SC-*`、`## Clarifications` の `- Q: ... → A: ...` を 1 ノード統合の決定ノード化）、`research.md`（`### Decision` を含む番号節 → `RES-N`）、`tasks.md`（`- [x] T### [USN] ... depends on T###` → `T###`）を抽出する。
   - `ledger adopt` で `[USN]`・`depends on T###`・上流 `FR-*` 参照から多段 DAG の親候補を提案する。
3. **承認 UI ステージ枠の自動対応**
   - AI-DLC ステージに該当しない SDD 標準ファイル（`requirements.md` / `spec.md` → `research.md` → `data-model.md` → `design.md` / `plan.md` → `tasks.md`）を自動識別し、同一のステージ枠レイアウトで表示する。

### 整合度評価フレームワーク（`ledger eval`）
複数リポジトリの実成果物を投入した際のグラフ品質を継続的にテストするため、以下の 2 層評価を提供する。
- **決定論的メトリクス（`ledger eval --json`・100 点満点）**: DAG 非循環、元文書 diff = 0、下流結合率、単体成文率、最大階層深さ、最大 Q&A ファンアウト、代表起点改定時の Blast Radius 比。
- **非決定論的・エージェント推論評価（5 軸ルーブリック）**: ① 起点仕様の妥当性、② 親子因果の精度 Precision、③ 欠落エッジの検出 Recall、④ 単体成文・UI 可読性、⑤ 失効 Blast Radius の業務的妥当性。

---

## 7. 将来の拡張性（構成案B：Node-First型への道筋）

コアエンジン（`nodes/` ストア・失効計算・履歴ログ・`ledger ui`・`ledger context`）を、文書パーサー層（Markdown / AI-DLCアダプタ）から疎結合に分離しておく。

これにより、将来 PDA や独立プロジェクトで「Markdownを手書きせず、仕様ノード自体を正本にして仕様書Markdownを自動生成したい（Node-First型）」となった場合も、パーサーの代わりにジェネレータ（`ledger render`）を1つ追加するだけで同じコアとUIをそのまま活用できる。
