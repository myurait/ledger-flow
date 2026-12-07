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

## 2. ストレージ設計（`provenance/`）

Doorstopの `QA/`・`ST/` という人工的な2階層や未使用フィールド（`active`, `normative`, `level`, `header`, `ref`, `reviewed`）を廃止し、シンプルで人間にも読みやすい純粋なYAML形式にする。

```text
<repository>/
└── provenance/
    ├── config.yml                  # スキーマバージョン、対象文書パス、ベースラインコミット
    ├── nodes/                      # 1ノード1ファイル（フラット、または種別サブディレクトリ）
    │   ├── FR1.yml                 # AI-DLCの永続IDをそのまま使用した例
    │   ├── SPEC-k7f3q9xa.yml       # 汎用Markdownの仕様ノード例
    │   └── QA-m4n8p2bc.yml         # 質問・回答ノード例
    ├── proposals/                  # AIが起票した失効復旧提案（コミット不要・UI表示用）
    ├── log/
    │   └── <host>-<clone>.jsonl    # 追記専用ログ（クローンごとに分離しマージ衝突を防止）
    └── .clone-id                   # ローカル識別子（.gitignore対象）
```

### ノードYAMLの最小スキーマ例

```yaml
id: BR1.1
kind: spec                      # question | answer | spec
origin: 整理                    # 一次回答 | 承認 | 整理 | 補完 | ""（導入前ベースライン）
status: active                  # proposed | active | discarded
location:
  path: aidlc/spaces/main/intents/auth/construction/u1/functional-design/rules.md
  anchor: BR1.1                 # 見出し・ID・タグ等の位置識別子
parents:
  - id: QA-m4n8p2bc
    role: 前提                  # 対象 | 前提
    hash: "9TcFUzsQ..."         # 紐付け・再有効化時点の親フィンガープリント
text: |
  検索の単位はタスクグループとし、グループIDごとに一意のキーを持つ。
recorded_at: "2026-12-05T10:34:09Z"
verbatim_ref: ""                # answerの場合、監査ログ行や決定記録などの参照
replaced_by: ""                 # discardedの場合、後継ノードID
```

### Git運用との親和性
- 1ノード1ファイル＋クローン別JSONLログにより、複数ブランチ・worktreeでの並行編集でもマージコンフリクトが起きにくい。
- `.gitattributes` に `provenance/** linguist-generated=true` を設定し、PR差分での可読性を保つ。
- 検査・表示・コンテキスト生成コマンドはファイルを一切変更しない（リードオンリー）。

---

## 3. 宣言的同期（`ledger sync`）と文書記法

AIがドキュメントを執筆する際、1項目ごとに `ledger register` を叩く手続き的負担をなくし、**文書自体に宣言的に因果を記述して `ledger sync` で取り込む**方式を基本とする。

### 3.1 AI-DLCプロジェクトでの取り込み（既存資産の直接活用）
- **永続IDと `traceability.json`**: `FR` / `NFR` / `AC` / `BR` のIDと、`of`・`source`・`traceability.json` のマッピングをそのままノードおよび親リンクとして取り込む。二重ID（`[ST-xxx]`）を付与させない。
- **質問ファイルと監査ログ**: `*-questions.md` の `## Q<n>.` と `[Answer]:`、および監査ログの `QUESTION_ANSWERED`（`Person Reply`）と `GATE_APPROVED` を取り込む。質問見出しまたはコメントで前提ノードIDを宣言すれば、回答ノードへも前提リンクを自動継承する。
- **Intent Capture の出所タグ**: `[desc]`, `[Q<n>]`, `[memory:<id>]`, `[assumption]` をそのまま `origin` および親リンクへ変換する。

### 3.2 汎用Markdown文書（PDA・独自設計書）での宣言的記法
管理対象の仕様・決定項目だけを明示的な記法でマークする（通常の説明段落には何も書かない）。

```markdown
### [SPEC-auth-01] 認証はステートレスJWT方式を採用する
<!-- ledger: origin=整理 parents=REQ-01,QA-m4n8p2bc -->
アクセストークンは有効期限15分のJWTとし、サーバー側にセッション状態を持たない。
```

- `ledger sync` が文書を走査し、以下を一括実行する：
  1. 新規宣言された仕様ブロックをノードとして登録（`origin=補完` または `parents` 空なら `status: proposed`、`origin=整理` かつ有効な `parents` ありなら `status: active`）。
  2. 既存ノードの本文が変わっていればノード側のスナップショットを更新し、追記ログに記録。
  3. 文書から削除されたノードがあれば「削除検知（要破棄確認）」として報告。
- 従来の手続きコマンド（`ledger ask` / `ledger answer` / `ledger register`）も補助CLIとして残すが、AIの日常執筆は宣言的記法＋`ledger sync` を第一選択とする。

---

## 4. AI向け失効ガード（`ledger context`）とゲート設計

「失効した仕様が正として使われてしまう」事故を防ぐため、3つの接点で防御を行う。

### 4.1 執筆時（Writeフック / `ledger-write` センサー）：軽量通知のみ
- 保存されたファイルに直接関係する失効ノードと新規提案のみを簡潔に返す（最大でも影響サマリー数行）。
- 作業は止めない。関係のない未タグ警告を数百行返さない。

### 4.2 ゲート時（`ledger-gate` センサー / `ledger check --strict`）：失効ガード
- ステージ承認ゲートまたはマージ前チェックで、**未処理の `invalidated` ノードまたは `proposed`（未承認仮説）が残っている場合、デフォルトで不合格（blocking）** とする。
- 通過するには、人間が `ledger ui`（またはCLI）で再有効化・親付け替え・破棄を確定するか、明示的なリスク受容を記録する必要がある。
- ※導入初期の段階的移行向けに `--advisory` モードも設定可能とするが、ミッションクリティカルな運用では `blocking` を標準にする。

### 4.3 読み込み時（`ledger context`）：AIへの安全な仕様コンテキスト供給
- 後続ステージや新規セッション開始時に、`ledger context --for <doc|stage>` を実行すると、次を構造化して出力する：
  1. **有効仕様一覧（`active`）**: 参照してよい正の仕様とID
  2. **参照禁止リスト（`invalidated` / `discarded`）**: 文書に残っていても**正の仕様として扱ってはならない**ノード一覧と失効理由
  3. **未承認仮説一覧（`proposed`）**: まだ確定していないAIの提案一覧

---

## 5. ローカル承認UI（`ledger ui`：Canvas Inspector）

グラフ中心の **Canvas Inspector** を標準のローカル承認UI（`127.0.0.1` バインド、外部通信なし）として採用する。

### UIの構成とワークフロー
1. **全体俯瞰キャンバス**: 左（上位）→ 右（下位）の有向グラフで、`active` / `proposed` / `invalidated` / `discarded` を色分け表示する。ドラッグパン・ホイールズーム・検索・因果パス強調に対応する。
2. **スティッキー上部＋スクロール可能な詳細インスペクタ（幅リサイズ可能）**:
   - **上部固定エリア（常時表示）**: ステータスバッジ・UID・AIの復旧提案・アクションボタン（承認／再有効化／親付け替え／破棄）を上部に固定し、本文が長文であっても常に操作できる。
   - **詳細・差分タブ**: ノード本文全文をスクロール可能なテキストエリアで閲覧でき、失効原因となる親本文の変更は **GitHub風のスプリット差分表示（行番号・`−`/`+` マーカー・単語ハイライト、Split/Unified切替可）** で比較する。
   - **文書フロータブ（案Cの利点を統合）**: 対象文書の周辺仕様の流れとMarkdown原文の中で、選択ノードの位置づけと前後の有効・失効状態をそのまま確認できる。
   - **AIコンテキストタブ**: `ledger context` でAIへ渡される正の仕様・参照禁止リストをリアルタイム確認できる。
3. **AI推奨案の2段階プレビュー＆承認フロー**:
   - 「AI推奨案をプレビュー」を押すと、即座に確定せず **プレビューモード** に入る。グラフ全体が「適用後（After）」の状態（状態遷移バッジ、親付け替えによる青い新エッジ、ゲート通過可否の変化）を俯瞰表示し、「適用前（Before）」との切替や変更一覧テーブルで確認したうえで、第2段階の「このプレビューを承認して確定」で一括反映する。
4. **即時反映と履歴記録**: 確定操作によりバックエンドが上位ノードから順に `provenance/nodes/` と `provenance/log/` を直接更新する。

> **なぜチャット貼付＋`--prompt`フックより優れているのか**:
> 人間が自分の手でUIの確定ボタンを押すため、「AIが勝手に承認コマンドを実行する」リスクをツール側の複雑なプロンプト監視フックなしで根本解決できる。さらに、Claude Code・Codex・Cursor・KiroなどどのAIツールを使っていても同じ承認体験がそのまま機能する。

---

## 6. AI-DLCプラグインのスリム化

AI-DLCプラグイン（`aidlc-plugin/ledger-flow/`）は、以下の原則で簡素化する。

1. **ワーカーの重複排除**: `write` と `gate` で145行を丸ごとコピーするのではなく、モード引数（`--mode write|gate`）で責務を分ける（またはビルド時に共通モジュールから生成する）。
2. **ステージ適用範囲の適正化**: 仕様・設計・計画を扱うステージ（ideation / inception / constructionの設計系）を主対象とし、単なるデプロイ実行やビルド実行ステージに無意味な定型プロンプトを一律注入しない。
3. **`ledger sync` 1回の呼び出しに統合**: センサー起動ごとにPythonプロセスを3回立ち上げるのではなく、`ledger aidlc check --record <dir> --mode <write|gate>` の1コマンド内で同期・検査・JSON出力を完結させる。

---

## 7. 将来の拡張性（構成案B：Node-First型への道筋）

コアエンジン（`nodes/` ストア・失効計算・履歴ログ・`ledger ui`・`ledger context`）を、文書パーサー層（Markdown / AI-DLCアダプタ）から疎結合に分離しておく。

これにより、将来 PDA や独立プロジェクトで「Markdownを手書きせず、仕様ノード自体を正本にして仕様書Markdownを自動生成したい（Node-First型）」となった場合も、パーサーの代わりにジェネレータ（`ledger render`）を1つ追加するだけで同じコアとUIをそのまま活用できる。
