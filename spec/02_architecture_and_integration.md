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

## [ARCH-02] 宣言的同期（`ledger sync`）と安全な書き戻し

AIがドキュメントを執筆する際、1項目ごとに `ledger register` を叩く手続き的負担をなくし、**文書自体に宣言的に因果を記述して `ledger sync` で取り込む**方式を基本とする。

### 3.1 AI-DLCプロジェクトでの取り込み（既存資産の直接活用・書式警告・途中導入）
- **永続IDと `traceability.json`**: `FR` / `NFR` / `AC` / `BR` / `ADR`（ハイフン有無双方に対応）の ID と、`of`・`source`・`traceability.json` のマッピングをそのままノードおよび親リンクとして取り込む。二重 ID（`[ST-xxx]`）を付与させない。見出し・箇条書きに加え、先頭列が `ID` 系ヘッダである Markdown 仕様定義テーブルの行も仕様アイテムとして抽出する（先頭列が `要件` 等のトレーサビリティ参照表は重複抽出しない）。本文のない章見出しラベルはノード化せず子仕様へ文脈を引き継ぎ、複数文書に同一 ID 参照があっても上流正本を上書きしない。`memory.md` および `review-iteration-*.md` 等の作業・レビュー反復ログは仕様文書から除外する。
- **質問ファイルと監査ログ**: `*-questions.md` の `## Q<n>.` / `### Q<n>.` / `## Q-<n>` / `## Question <n>` / `## Question Q-<n>` / `### Question R-<n>` と `[Answer]:`、および監査ログを取り込む。回答済みの 1 対 1 Q&A は単体成文の原則に基づき 1 枚の完結した決定ノードへ統合する。振り返り・一括承認等の定型運用メタ質問（`Question L*`, `Plan Approval` 等）は事前除外し、境界ケースは `DOM-01` の分離基準に基づきエージェントが推論判断する。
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
1. **全体俯瞰キャンバス・直感的なパン＆ズーム・複数リポジトリ切替**: 左（上位）→ 右（下位）の有向グラフで、`active` / `proposed` / `invalidated` / `discarded` を色分け表示し、未確定の `adopt` 親候補も青い破線で可視化する。通常の 2 本指スクロール／ホイールでパン（スクロール）、ピンチイン・アウト／`Ctrl`+ホイールで高精細ズームを行う。`ledger ui --add-repo <path>` により、単一ポート上で複数リポジトリ（進行中プロジェクトと `ledger-flow` 自身など）をヘッダーからシームレスに切り替えられる。
2. **URL ハッシュ（`#<UID>`）による直接フォーカス**: 各ノードは `#DOM-01`（または `#node=DOM-01&tab=docflow`）形式の URL ハッシュを持ち、AI や他者からのリンク指定で該当ノードへ自動フォーカス・中央表示・詳細ペイン展開できる。ドロワー上部から `#リンク` をワンクリックでコピーできる。
3. **スティッキー上部＋スクロール可能な詳細インスペクタ（幅リサイズ可能）**:
   - **上部固定エリア（常時表示）**: ステータスバッジ・UID・AIの復旧提案・アクションボタン（親を設定して有効化／承認／再有効化／親付け替え／差し替え案を作成／破棄）を上部に固定し、本文が長文であっても常に操作できる。
   - **詳細・差分タブ**: **ノードタイトル（論点・見出し）**と**ノード本文（仕様・決定の成文）**を明確に分けて表示し、失効原因となる親本文の変更および破棄親→後継ノードの差分を **Split/Unified 差分表示** で比較する。
   - **文書フロータブ**: 対象文書の周辺仕様の流れとMarkdown原文の中で、選択ノードの位置づけと前後の有効・失効状態をそのまま確認できる。
   - **AIコンテキストタブ**: `ledger context` でAIへ渡される正の仕様・参照禁止リスト・オーバーライド判断をリアルタイム確認できる。
4. **AI推奨案の2段階プレビュー＆承認フロー**:
   - 「AI推奨案をプレビュー」で適用後の全体像・変更一覧テーブル・ゲート通過可否を俯瞰確認したうえで、第2段階の「プレビューを承認して確定」で一括反映する。
5. **即時反映と履歴記録**: 確定操作によりバックエンドが上位ノードから順に `provenance/nodes/` と `provenance/log/`（差し替え時は Markdown 追記含む）を直接更新する。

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
   - 互換対象インターフェースは、AI-DLC プラグイン標準（`sensors/`, `tools/`, `overlays`, `memory/`）、センサー入出力契約（`--output-path`, `{pass, findings, findings_count}`, 未導入時 `exit 127`）、および AI-DLC 成果物書式（`traceability.json`、`*-questions.md`、`audit/*.md`、`source-of-truth` YAML ブロック、`FR`/`NFR`/`AC`/`BR` 永続 ID）とする。
   - AI-DLC 本体のアップデート等により `traceability.json` や質問・監査ファイルの書式が想定外になった場合でも、`ledger aidlc sync/check` はクラッシュせず構造化された互換性警告（`報告: ...（互換性フォールバック）`）を出して安全に継続する。
   - これら書式・フォールバック・センサー契約は自動契約テスト（`tests/test_aidlc_integration.py`）で継続検証する。
2. **完全非侵襲 Sidecar 契約（元文書への書き戻し・メタデータ汚染の全面禁止）**:
   - AI-DLC 管理下の成果物（`aidlc/spaces/...`）か汎用 Markdown 設計書（`docs/`, `spec/` 等）かを問わず、**`ledger-flow` から元の Markdown 文書へ直接書き戻し・コメント挿入を行わない**（`ledger replace` は常に `markdown_written: false` を返し、`provenance/` 側のみで世代交代と履歴管理を完結させる）。
   - 元文書の修正自体は人間または AI ワークフロー側が通常の Markdown 編集として行い、`ledger sync`（一方向の読み取り専用同期）で本文コピーと失効状態を最新化する。
3. **ゲート遮断後の AI-DLC 側への復帰プロトコル**:
   - `ledger-gate` センサーが未処理の失効・未承認提案により `pass: false`（`blocking`）でステージ進行を止めた場合、次の 4 手順で復帰する：
     1. オーナーが `ledger ui` を開き、失効差分と AI 提案を確認して確定する（AI との会話で特定ノードを指す場合は `#<UID>` ハッシュリンクを用いる）。
     2. 確定後、AI は `ledger context` を再読み込みし、最新の有効仕様・参照禁止リスト・オーバーライド記録（`overrides`）をコンテキストへ反映する。
     3. オーナーが AI 推奨を覆したノード（`overrides`）がある場合、AI は実装前に 1 往復だけ意味的解釈をすり合わせ、該当の `override` 記録と合意内容を AI-DLC ステージの **Adversarial Reviewer** へ引き継ぐ。
     4. AI-DLC のゲート再評価を実行し、`ledger-gate` が `pass: true` になったことを確認して次ステージへ進む。

---

## 7. 将来の拡張性（構成案B：Node-First型への道筋）

コアエンジン（`nodes/` ストア・失効計算・履歴ログ・`ledger ui`・`ledger context`）を、文書パーサー層（Markdown / AI-DLCアダプタ）から疎結合に分離しておく。

これにより、将来 PDA や独立プロジェクトで「Markdownを手書きせず、仕様ノード自体を正本にして仕様書Markdownを自動生成したい（Node-First型）」となった場合も、パーサーの代わりにジェネレータ（`ledger render`）を1つ追加するだけで同じコアとUIをそのまま活用できる。
