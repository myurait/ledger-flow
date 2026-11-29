# AI-DLC（awslabs/aidlc-workflows）の拡張の口に関する一次資料

対象リポジトリ: awslabs/aidlc-workflows
対象コミット: 229c9e5872dfdf56e9a52d7d7d1bb1116bc63c73（短縮形 229c9e5）
取得方法: `gh api repos/awslabs/aidlc-workflows/contents/<path>?ref=229c9e5`（原文の取得）と、同コミットの浅いクローンに対する検索
表記: パスはすべてリポジトリ内のパス。引用は英語の原文のまま。`<record>` は 1 つの intent（作業単位）の記録ディレクトリ `aidlc/spaces/<space>/intents/<YYMMDD>-<label>/` を指す（`docs/guide/14-artifacts-reference.md`）。
この資料は事実と抜粋だけを記す。解釈や設計の提案は記さない。

---

## 1. リポジトリの構成の概要

### 1.1 core/ のディレクトリ木（2〜3 階層）

`docs/reference/00-overview.md` は `core/` を「the hand-authored, harness-neutral source of truth」と説明している。ハーネス（Claude Code、Kiro、Codex、Cursor、opencode、Copilot）ごとの差分は `harness/<名前>/` にある。

```
core/
  agents/                       役（エージェント）の定義。aidlc-<役名>-agent.md
  aidlc-common/
    conductor.md
    protocols/                  stage-protocol*.md（全ステージ共通の規約。loopback・reviewer・sensors など分割）
    stages/
      initialization/           workspace-detection.md など
      ideation/                 intent-capture.md など
      inception/                requirements-analysis.md など
      construction/             functional-design.md、code-generation.md など
      operation/                deployment-pipeline.md など
  hooks/                        *.ts（フック本体。TypeScript）
  knowledge/
    aidlc-<役名>-agent/         役ごとの方法論資料
    aidlc-shared/               audit-format.md、state-template.md ほか共有資料
  memory/                       org.md、team.md、project.md、phases/、templates/
  scopes/                       aidlc-<scope名>.md（どのステージを実行するかの定義）
  sensors/                      センサーの宣言（Markdown + YAML フロントマター）
  skills/                       aidlc-issue-report、aidlc-knowledge、aidlc-outcomes-pack、aidlc-replay、aidlc-session-cost
  templates/                    onboarding 用
  tools/                        エンジン本体（aidlc.ts、aidlc-state.ts、aidlc-audit.ts、aidlc-jump.ts ほか。TypeScript）
    data/                       ars-priors.json、model-rates.json など
```

根拠: `gh api .../git/trees/229c9e5?recursive=1` の結果（`core/` 以下）。`core/stages/` と `core/protocols/` は存在しない。ステージと protocols は `core/aidlc-common/` の下にある。

そのほかのトップレベル: `harness/`（ハーネス別の設定・アダプター）、`plugins/test-pro/`（プラグインの実例）、`docs/`、`scripts/`、`AGENTS.md`、`CLAUDE.md`。

### 1.2 各ディレクトリの役割

- `core/agents/`: 役の定義（Markdown）。ステージ定義の `lead_agent`・`support_agents` が `agents/*.md` を参照する（`core/aidlc-common/protocols/stage-definition.md`）。
- `core/aidlc-common/stages/<phase>/`: ステージ定義。1 ステージ 1 ファイル。YAML フロントマターが正本で、本文は `## Steps`・`## Sensors`・`## Learn`（`core/aidlc-common/protocols/stage-definition.md`）。
- `core/aidlc-common/protocols/`: 全ステージが従う規約。`stage-protocol.md` ほか。エンジンが `directive.protocol_modules` でロードするモジュール名（例: `loopback`）を指定する（`core/aidlc-common/protocols/stage-protocol-loopback.md` の冒頭）。
- `core/sensors/`: センサーの宣言。6 ファイル（`aidlc-claim-sources.md`、`aidlc-linter.md`、`aidlc-required-sections.md`、`aidlc-traceability.md`、`aidlc-type-check.md`、`aidlc-upstream-coverage.md`）。
- `core/knowledge/`: 役ごとの方法論資料と、全役共通の `aidlc-shared/`（監査形式 `audit-format.md` を含む）。
- `core/hooks/`: ハーネスのイベントに登録されるフック。TypeScript のファイル群（例: `aidlc-write-audit-log.ts`、`aidlc-run-sensors.ts`、`aidlc-record-human-turn.ts`、`aidlc-state-transition-guard.ts`、`aidlc-review-freeze.ts`）。
- `core/tools/`: エンジン。`aidlc.ts` が入口で `aidlc engine <サブコマンド>` として呼ばれる。センサーの実体（`aidlc-sensor-*.ts`）も置かれる。
- `core/scopes/`: scope（enterprise、feature、mvp、poc、bugfix、refactor、infra、security-patch、classic、workshop、express）ごとの定義。
- `core/memory/`: org・team・project 層のルール（人が編集するメモリ）。
- `core/skills/`: Claude Code のスキル。

### 1.3 プロジェクトに導入したときの配置

ハーネス側（Claude Code の場合）。`harness/claude/manifest.ts` の `coreDirs` が `core/<src>` を `.claude/<dst>` に同名で写す。

```
.claude/
  tools/  aidlc-common/  knowledge/  sensors/  scopes/  agents/  hooks/
  skills/aidlc/SKILL.md ほか
  settings.json                  フック登録（hooks ブロック）、permissions、env
  rules/aidlc.md                 メソッドの @-import のスタブ
```

`harness/claude/manifest.ts` のコメント: "The method ("memory") is not a core dir projected into the harness tree; it lives at the workspace-root aidlc/spaces/default/memory/ (one hand-editable copy ...)"。memory は `.claude/` ではなくワークスペース直下の `aidlc/spaces/default/memory/` に置かれる。

成果物・状態・監査ログ（`docs/guide/14-artifacts-reference.md` の Directory Tree）:

```
aidlc/spaces/<space>/intents/<YYMMDD>-<label>/     # <record>
  aidlc-state.md                    状態ファイル（コミットする）
  project-description.json          最初の依頼文（コミットする）
  audit/<host>-<clone>.md           監査ログ。クローンごとのシャード（コミットする）
  .aidlc-engine/                    フレームワークの内部状態（gitignore）
    sensors/<stage>/                センサーの失敗の詳細ファイル
    reviews/                        レビュー記録
  runtime-graph.json                実行の見え方（gitignore）
  verification/                     フェーズ境界の検査結果（コミットする）
  ideation/intent-capture/          ステージごとの成果物
    intent-capture-questions.md     質問ファイル
    intent-statement.md
    stakeholder-map.md
    memory.md                       ステージの日記（learnings が有効なとき）
    reviews/review-01.md            レビューの写し
  inception/requirements-analysis/
    requirements.md
    requirements-analysis-questions.md
    traceability.json
  construction/<unit>/<stage>/      Unit ごとの成果物
aidlc/spaces/<space>/knowledge/     チームの知識（intents/ と並ぶ）
aidlc/spaces/<space>/codekb/<repo>/ リバースエンジニアリングの成果物（リポジトリごと）
aidlc/spaces/<space>/memory/        org.md・team.md・project.md
```

- 成果物（aidlc-docs 相当）: `<record>/<phase>/<stage>/` の下（`docs/guide/14-artifacts-reference.md`）。センサーの `matches` に旧名の `aidlc-docs` が残っている（`core/sensors/aidlc-claim-sources.md` の `matches: "**/{aidlc-docs,intents}/**"`）。
- 監査ログ: `<record>/audit/<host>-<clone>.md`。1 イベント 1 ブロックの Markdown（`docs/guide/10-state-and-audit.md`）。
- 状態ファイル: `<record>/aidlc-state.md`。
- 質問ファイル: 各ステージの成果物フォルダ内の `<stage>-questions.md`（例: `<record>/ideation/intent-capture/intent-capture-questions.md`。`core/aidlc-common/stages/ideation/intent-capture.md` の Step 2）。
- 質問への回答の記録は、質問ファイルの `[Answer]:` と監査ログの `QUESTION_ANSWERED` の両方（3.4・3.6 の抜粋と `docs/guide/10-state-and-audit.md`）。

`docs/guide/14-artifacts-reference.md` のコミット／gitignore の表の抜粋:

```
| `aidlc-state.md`                | `aidlc/active-space`, `intents/active-intent` (per-user cursors) |
| `audit/*.md` (per-clone shards) | `.aidlc-engine/` (framework state) |
| All stage artifacts             | `runtime-graph.json` (re-derivable from the audit shards) |
```

---

## 2. 拡張の口

### 2.1 センサー（sensors）

定義形式（`docs/harness-engineering/06-sensors.md`）: "A sensor manifest is a Markdown file with YAML frontmatter, dropped under `core/sensors/`." フロントマターはどのステージが使うかを持たず、能力の宣言だけを持つ。

フロントマターの欄（`docs/harness-engineering/06-sensors.md` の表）:
- 必須: `id`（ファイル名から `aidlc-` を除いたものと一致）、`kind`（`deterministic` のみ）、`command`、`default_severity`（`advisory` か `blocking`）、`description`
- 任意: `category`、`fire_on`（`write` か `gate`、省略時は `write`）、`matches`（glob）
- ほかに `input_schema`、`output_schema`、`timeout_seconds`（`core/sensors/aidlc-claim-sources.md` のフロントマター）

新しいセンサーを足す方法（`docs/harness-engineering/06-sensors.md`）: "Adding a sensor is two writes: the manifest, then the binding."
1. `core/sensors/aidlc-<id>.md` を置く。ファイル名の `aidlc-` 接頭辞は必須。"the compile resolver ... discovers manifests with `SENSOR_FILE_REGEX = /^aidlc-([a-z][a-z0-9-]*)\.md$/` and silently skips any file without the prefix"。
2. 使うステージのフロントマターの `sensors:` 一覧に id（`aidlc-` なし）を足す。マニフェスト側に「どのステージに適用するか」の欄は無い（"There is no `applies_to:`"）。
3. 変更後はグラフを再コンパイルする（"Recompile after any sensor edit for predictable behaviour."）。

どこで実行されるか（機械実行か、AI の判定か）:
- センサー本体は決定的なスクリプトで、AI は走らせない。`command` はコマンドの前置部分で、ディスパッチャ `core/tools/aidlc-sensor.ts` が `--stage <slug>` と `--output-path <file>`（コード用は `--file-path`）を足して実行する（`docs/reference/07-sensor-system.md` の "`command:` invocation contract"）。ワーカーは `main(argv)` を export し、JSON 1 行（`pass`、`findings`、`findings_count` など）を標準出力に出す（`docs/harness-engineering/06-sensors.md` の例）。
- `fire_on: write`: PostToolUse フックが Write・Edit の後に `matches` に合うファイルへ実行する。`fire_on: gate`: "Immediately before `gate-start` opens its state transaction, the state tool fires each gate-bound sensor once for every existing declared deliverable path"。
- 重大度: `advisory` は記録して通す。`blocking` は検証済みの合格が無ければゲートを止める。"Blocking enforcement applies only to `fire_on: gate` in this release."
- 結果は監査ログに `SENSOR_FIRED`・`SENSOR_PASSED`・`SENSOR_FAILED`・`SENSOR_COULD_NOT_RUN` の行として残り、失敗の詳細は `<record>/.aidlc-engine/sensors/<stage-slug>/` に置かれる（同 06-sensors.md）。
- AI が判定する側の検査はレビュアー（別のサブエージェント）が担う。`core/sensors/aidlc-claim-sources.md` は "It validates citation shape and resolution only; the stage's adversarial reviewer judges whether the cited source actually supports the claim." と記す。
- 学習ループ経由でも足せる: ゲートで人が承認すると、プロジェクト層に `.claude/sensors/aidlc-<id>.md` を作り、ステージの `sensors:` に追記し、`SENSOR_PROPOSED` の行を残す（同 06-sensors.md の末尾）。
- 同梱の 6 本のステージごとの割り当て（`docs/reference/07-sensor-system.md` の "Per-stage sensor matrix"）。
  - `intent-capture`: `[claim-sources, required-sections, upstream-coverage]`
  - `user-stories`、`domain-design`、`units-generation`: `[required-sections, upstream-coverage, traceability]`
  - `code-generation`: `[required-sections, traceability]`
  - Unit 単位の 4 つの設計ステージ（`functional-design`、`infrastructure-design`、`nfr-design`、`nfr-requirements`）: `[required-sections, upstream-coverage, linter, type-check, traceability]`
  - Requirements Analysis の `traceability.json` には専用のセンサーを付けず、ID の記録として使う（同 07-sensor-system.md）。
- プラグインでも足せる実例: `plugins/test-pro/sensors/aidlc-requirement-coverage.md` と `plugins/test-pro/tools/aidlc-sensor-requirement-coverage.ts`（`kind: deterministic`、`command: bun {{HARNESS_DIR}}/tools/aidlc-sensor-requirement-coverage.ts`）。

### 2.2 ステージの定義形式

`core/aidlc-common/protocols/stage-definition.md` が正本。ファイルは YAML フロントマター + 本文（`## Steps`、`## Sensors`、`## Learn`）。主な欄（同ファイルの表）:
- `slug`、`phase`、`execution`（`ALWAYS` か `CONDITIONAL`）、`lead_agent`、`support_agents`、`mode`（`inline`・`subagent`・`pipeline`・`mob`）
- `reviewer`、`review_artifact`、`reviewer_max_iterations`、`review_class`（`adversarial` か `advisory`）、`summary_confirmation`
- `produces`、`consumes`（`{artifact, required, conditional_on?, cited?}`）、`requires_stage`、`scopes`、`sensors`、`inputs`、`outputs`

実例（`core/aidlc-common/stages/inception/requirements-analysis.md` のフロントマター）:

```yaml
produces:
  - requirements
  - requirements-analysis-questions
optional_produces:
  - traceability
consumes:
  - artifact: intent-statement
    required: false
    cited: true
sensors:
  - required-sections
  - upstream-coverage
```

コンパイル: "`aidlc-graph compile` reads all stage YAML sources and regenerates `{{HARNESS_DIR}}/tools/data/stage-graph.json`"。未知の欄は拒否される（"the schema rejects unknown keys"）。

成果物の名前（`produces`）は小文字ケバブで、エンジンが記録ディレクトリ配下のパスに解決する（同ファイルの "Artifact paths are engine-resolved"）。

### 2.3 フック・スクリプト・ツール

- 言語: TypeScript。実行環境は Bun。`docs/reference/06-hooks-and-tools.md` の冒頭: "This implementation uses seventeen TypeScript hook sources in `.claude/hooks/`"。
- 呼ばれ方: `harness/claude/settings.json` の `hooks` ブロックに、イベントごとに `bun "$CLAUDE_PROJECT_DIR/{{HARNESS_DIR}}/tools/aidlc.ts" engine hook <名前>` が登録される。登録されているイベントと名前:
  - PreToolUse: `fold-usage`、`deliver-stage-rules`（Task|Agent）、`guard-tool-call`（Read・Edit・Write・Bash ほか）
  - UserPromptSubmit: `record-human-turn`
  - SessionStart: `session-start`、SessionEnd: `session-end`
  - PostToolUse: `write-audit-log` と `run-sensors`（Write|Edit）、`sync-workflow-state`（TaskUpdate）、`record-human-turn`（AskUserQuestion）、`rebuild-stage-graph`（Bash）
  - PreCompact: `validate-state`、SubagentStart: `deliver-stage-rules`、SubagentStop: `log-subagent`、Stop: `continue-workflow`
- 抜粋（`harness/claude/settings.json`）:

```json
"PostToolUse": [
  { "matcher": "Write|Edit",
    "hooks": [
      { "type": "command",
        "command": "bun \"$CLAUDE_PROJECT_DIR/{{HARNESS_DIR}}/tools/aidlc.ts\" engine hook write-audit-log", "timeout": 1800 },
      { "type": "command",
        "command": "bun \"$CLAUDE_PROJECT_DIR/{{HARNESS_DIR}}/tools/aidlc.ts\" engine hook run-sensors", "timeout": 3600 } ] },
```

- 監査行の保存はツール・フックが担い、AI が直接保存しない: "Tool-owned: agents never write a shard directly (a PreToolUse guard refuses it); every row arrives through the owning command"（`core/knowledge/aidlc-shared/audit-format.md` の Format Standards）。
- 公開の監査用コマンド: `aidlc engine audit append-raw`、`aidlc engine log decision|answer|review|link`、`aidlc engine state reuse-artifact`、`aidlc engine audit history`、`aidlc engine log answers`（`core/aidlc-common/protocols/stage-protocol.md` の "Audit trail rules" と Artifact Re-use）。
- 他ハーネス: `harness/<名前>/` に各ハーネス用のアダプター（例: `harness/codex/hooks/aidlc-codex-adapter.ts`、`harness/kiro/hooks/*.kiro.hook`）がある。

### 2.4 設定で有効・無効を切り替える仕組み

- 5 つのセレモニースイッチ（`docs/guide/13-customization.md` の "Ceremony Switches" の表）:

```
| `sensors`              | `/aidlc --sensors on|off`              | `AIDLC_DISABLE_SENSORS=1`              | Sensor runs and their gate checks |
| `learnings`            | `/aidlc --learnings on|off`            | `AIDLC_DISABLE_LEARNINGS=1`            | Stage learnings read/write ritual |
| `summary_confirmation` | `/aidlc --summary-confirmation on|off` | `AIDLC_DISABLE_SUMMARY_CONFIRMATION=1` | The separate pre-output summary-confirmation checkpoint |
| `plan_approval`        | `/aidlc --plan-approval on|off`        | `AIDLC_DISABLE_PLAN_APPROVAL_GUARD=1`  | The stop that asks you to approve each code plan before it is built |
| `collaborators`        | `/aidlc --collaborators on|off`        | `AIDLC_DISABLE_COLLABORATORS=1`        | A stage's support agents ... |
```

  優先順位: "Precedence is global kill switch (`1`) → valid intent field → scope default → `on`." intent 単位の値は `aidlc-state.md` の Scope Configuration に `Sensors: on (from scope classic)` の形で保存される（`docs/guide/10-state-and-audit.md`）。
- scope（`core/scopes/aidlc-<名前>.md`）が実行するステージ集合と上記スイッチの既定値を決める。ステージ側はフロントマターの `scopes:` に scope 名を指定する（`core/aidlc-common/protocols/stage-definition.md`）。
- ガード方針（Guard Policy）: strict・relaxed・off と、個別のフェンス（`config set guard.<fence> off`）。`docs/guide/13-customization.md` の "Guard Policy" 節。
- プラグイン（`docs/reference/18-plugin-mechanism.md`）: マニフェスト `.aidlc-plugin/plugin.json`。`plugins/test-pro/.aidlc-plugin/plugin.json` の抜粋:

```json
"aidlc": {
  "rulesLevel": "team",
  "contributes": {
    "stages": "stages/", "overlays": "contributions/", "agents": "agents/",
    "scopes": "scopes/", "knowledge": "knowledge/", "sensors": "sensors/",
    "tools": "tools/", "memory": "memory/"
  }
}
```

  `docs/reference/18-plugin-mechanism.md`: "A plugin never edits `core/`; a disabled plugin's files stay installed, but its stages and scopes are filtered out of the graph and its merged contributions are stripped from core stages, so the workflow runs as bare core." 既存ステージには `contributions/<phase>/<stage>.md` のフロントマター（`target`、`adds.produces`、`adds.sensors`、`required_sections`、`fragments`）で加算的に足せる（`plugins/test-pro/contributions/construction/build-and-test.md`）。

---

## 3. 指定ファイルごとの要点と抜粋

### 3.1 `core/sensors/aidlc-claim-sources.md`（出所タグの文法・検査方法・対象段階）

要点:
- 対象段階: Intent Capture のみ（フロントマター `matches: "**/{aidlc-docs,intents}/**"`、`fire_on: gate`、`default_severity: advisory`）。`docs/reference/07-sensor-system.md` の割り当て表でも `intent-capture` だけが `claim-sources` を持つ。
- 出所タグの文法: 成果物の「実質的な段落・箇条書きの項目・表のデータ行」ごとに、行内に次のどれかのタグが要る: `[desc]`、`[scope]`、`[Q<n>]`、`[memory:<id>]`、`[assumption]`。
- 出所の登録簿: 質問ファイルの `## Sources` の箇条書き。`[desc]` は `project-description.json` から導いた値と、`[scope]` は `aidlc-state.md` と、メモリは `org.md`・`team.md`・`project.md` の可視ルールと「完全一致」する必要がある。
- 質問タグ `[Q<n>]` は、兄弟ファイル `intent-capture-questions.md` の可視の記入済み回答に解決される必要がある。
- 検査方法: 決定的スクリプト。Markdown を `Bun.markdown`（CommonMark/GFM パーサ）でパースし、ブロック構造とリンク参照定義から「描画後に文字として見えるタグ」だけを数える。形と解決だけを検査し、出所が主張を実際に支えるかは判定しない（判定はレビュアー）。
- 失敗時: `SENSOR_FAILED`。詳細に「欠けている節、タグの無い主張ブロック、解決しない出所 id、置き場違いの assumption タグ、未確認の assumption の集合」を列挙。

原文の抜粋（`core/sensors/aidlc-claim-sources.md`）:

```
- every substantive paragraph, list item, and table data row has an inline
  `[desc]`, `[scope]`, `[Q<n>]`, `[memory:<id>]`, or `[assumption]` tag
- source-register entries are visible Markdown list items; `[desc]` exactly
  matches the authoritative directions derived from committed
  `project-description.json` (or the legacy state field), `[scope]` exactly
  matches `aidlc-state.md`, ...
- question tags resolve to visible filled answers in the sibling
  `intent-capture-questions.md`
- `[assumption]` appears only in the assumptions section
```

```
It validates citation shape and resolution only; the stage's adversarial
reviewer judges whether the cited source actually supports the claim.
```

```
Each GFM table data
row is a separate claim, while its header and delimiter are scaffolding.
```

ステージ側の契約（`core/aidlc-common/stages/ideation/intent-capture.md` の Step 2）: 質問ファイルの先頭に `## Sources` を置き、登録の書式は次の 3 つ。

```markdown
- [desc] Initial description: "<JSON-escaped authoritative user directions>"
- [scope] Workflow-selected scope: `<scope>`.
- [memory:M<n>] `aidlc/spaces/<active-space>/memory/{org,team,project}.md#<exact H2 heading>`: "<JSON-escaped exact single-line rule>"
```

### 3.2 `core/sensors/aidlc-traceability.md`（ID と traceability.json の形式）

要点:
- 対象: `**/traceability.json`（フロントマターの `matches`）、`fire_on: gate`、`default_severity: advisory`。
- 各ステージが自分の `traceability.json` に持つ「上流 ID の網羅表」を、要素（ID）単位で決定的に検査する。
- 状態は閉じた集合: `OK`、`GAP`、`ORPHAN`、`Deferred`、`N/A`。`OK`・`Deferred`・`N/A` は空でない `target` が要る（`Deferred` と `N/A` では target が理由になる）。
- 上流 ID の出所: FR・NFR の ID は Requirements Analysis が自分の `traceability.json` に記録する `ids`（各 ID に `kind`、サブ要件には親を指す `of`）から取る。
- 検査できる target は決定的に確かめる: ユーザーストーリー、Unit の対応、業務ルール（`BR{group}.{seq}`）、ワークスペース相対のコードパス。
- 後続ステージは同じツールの `--write-upstream` で、必要な上流 ID を `upstream_ids` に `GAP` 行つきで足す。
- Build and Test の網羅ゲートは同じツールを `--stage build-and-test` で呼び、要件と受け入れ基準ごとに「作られた／作られていない」を印字する。

原文の抜粋（`core/sensors/aidlc-traceability.md` の "Expected JSON schema"）:

```json
{
  "stage": "functional-design",
  "unit": "u1-auth",
  "upstream_ids": ["AC1.1.1", "AC1.2.1"],
  "coverage": [
    { "id": "AC1.1.1", "status": "OK", "target": "BR1.1" },
    { "id": "AC1.2.1", "status": "GAP" }
  ],
  "reverse": [
    { "id": "BR1.3", "status": "ORPHAN" },
    { "id": "BR1.4", "status": "N/A", "target": "technical validation rule" }
  ]
}
```

```
Valid statuses are `OK`, `GAP`, `ORPHAN`, `Deferred`, and `N/A`. Every
upstream ID goes in `upstream_ids` and `coverage`, `N/A` there when it does
not apply; `reverse` lists only what the stage produced that traces to nothing
upstream.
```

```
A requirement whose sub-requirements are upstream too (`FR1` beside
`FR1.1`) is traced through them and needs no row of its own.
```

ID の振り方（ステージ側）:
- `AC{story-group}.{story-seq}.{criterion-seq}`（例 `AC1.1.1`）: `core/aidlc-common/stages/inception/user-stories.md`
- `BR{group}.{seq}`（例 `BR1.1`）: `core/aidlc-common/stages/construction/functional-design.md`。`rules.md` の fenced `yaml source-of-truth` ブロックに各ルールの `id`、statement、`source (FR{n}/NFR{n})` などを持つ。

### 3.3 `core/sensors/aidlc-upstream-coverage.md`

要点:
- 対象: `**/{aidlc-docs,intents,codekb}/**`、`fire_on: gate`、`default_severity: advisory`。ほとんどの Markdown 成果物のステージが持つ。
- ステージのフロントマターの `consumes:` 一覧を取得し、そのステージの成果物（集合として）が、必要な上流成果物をそれぞれ参照しているかを調べる。`required: false` は検査しない（`cited: true` と指定すれば検査する）。
- 参照として数える形: 成果物のスラッグが独立した語として現れる、ウィキリンク `[[<slug>]]`、バッククォート付きファイル名、上流ステージのディレクトリがパス区切りとして現れる、のどれか。
- 質問・タイムスタンプ・メモリのファイル（`*-questions.md`、`*-timestamp.md`、`memory.md`）は両側から除外する。

原文の抜粋（`core/sensors/aidlc-upstream-coverage.md`）:

```
- the artifact slug as a standalone token (not embedded in a longer
  kebab token: `requirements` inside `nfr-requirements` does not count)
- a wikilink (`[[<slug>]]`) or backticked filename (`` `<slug>.md` ``)
- the producing stage's directory as a path segment
```

```
Coverage is a property of the stage's whole output, not of each file
```

注: このセンサーが検査するのは成果物の単位（ファイル／ステージ）での参照であり、ID の網羅表は 3.2 の traceability が持つ。

### 3.4 `core/knowledge/aidlc-shared/audit-format.md`（監査ログの欄）

全体の約束（同ファイル）:
- イベント名は表と完全一致。"Event names MUST match this table exactly. Do not invent new event types."
- 1 ブロックに `Timestamp` と `Event` が 1 行ずつ。呼び出し側は指定できない（"callers must not supply either field"）。
- 追記専用: "Append-only: NEVER modify or delete existing entries"。人の判断は逐語で: "Human decisions recorded verbatim: NEVER summarize"。
- `Git Name`: 人の決定を記録する行には、その人の `git config user.name` が付く。署名ではない。

`Person Reply` の定義（同ファイル冒頭）:

```
**Person Reply.** Where an event carries `Person Reply`, it holds the person's own
messages since the question was shown, each as the harness delivered it and
trimmed, kept by the human-turn hook; the conductor's reading of them is the
event's choice field. The hook keeps a bounded amount, so the field can be
shorter than what was said:
- A stage gate keeps up to 8 messages typed in that chat after the gate was
  shown. ...
```

各イベントの欄（同ファイルの Event Registry の表の「欄」列からの抜粋）:

- `QUESTION_ANSWERED`（出力: `aidlc-log.ts answer`）: "Timestamp, Stage, Details (for a question with choices, the choice the conductor read from the reply; the reply itself where no hook kept the person's words, or where one reply answers several questions); optional Unit, Attempt Generation; optional Person Reply (...); optional Message Id ... and Message Ids ...; optional Answer Source `chosen by the agent, reading their message` ...; optional Conductor Summary ..."
- `GATE_APPROVED`（出力: `aidlc-state.ts approve`、`aidlc-unit.ts gate`）: "Timestamp, Stage, User Input; `Brief Digest` (`sha256:<hex>` of the review brief kept for this gate when the person decided, the brief the agent renders after the gate row is written, or `none`), optional `Decisions Accepted Open` (the ids the gate-open row listed: Approve continues with every open decision accepted as it stands), optional Person Reply (...), optional Message Id ..., Review Finding Dispositions (version 1 JSON mapping every current open finding to Accepted risk ...), ..."
- `STAGE_AWAITING_APPROVAL`（ゲートが開く行）: `Brief Digest`、`Sensor State`、`Open Decisions`（成果物の `aidlc-decisions` ブロックが人に残した判断の件数）、`Decisions`（その id）、ゲートの質問記録（`Question Id`、`Question Type: gate`、`Question Shows`）を持つ。
- `STAGE_JUMPED`（出力: `aidlc-jump.ts execute`）: "Timestamp, Direction, Source, Target, Scope; optional Source Baseline. Backward jumps also carry JSON arrays for Changed Upstream Artifacts, Invalidated Downstream Artifacts, and Invalidated Downstream Reviews; under `Unit Ownership: team`, ... also carries `Unit Work: kept` ..."
- `ARTIFACT_REUSED`（出力: `aidlc-state.ts reuse-artifact`、`aidlc-jump.ts reopen --via redo`）: "Timestamp, Stage, Decision, Artifacts, optional Repo, optional Workflow ..., optional Unit ..., and on a `keep` under an active summary confirmation `Summary Authorization Id` and `Kept Outputs` (`<sha256> <record-relative path>; ...`)"。公開の監査 CLI からは保存できない（予約）。
- `PLAN_APPROVAL_RECORDED`（出力: `aidlc-log.ts answer --checkpoint plan-approval`）: "Timestamp, Stage, Details, Checkpoint, Plan Target, Intent, Directive Epoch, Run floor, Approval Fingerprint, Questions File, Questions SHA-256, Prompt SHA-256, Session; optional Person Reply (...)"。この行は「認可の証拠ではなく出所の記録」と記されている（"this Markdown row is not authorization evidence"）。承認は計画の内容（`Plan Target`・`Run floor`・`Approval Fingerprint`）に結びつく。

欄の名前の整理:
- `Person Reply`: 質問が示されてから人が送ったメッセージ（フックが保存。ゲートで最大 8 件、各 8000 文字まで）。
- `Details`: `QUESTION_ANSWERED` と `PLAN_APPROVAL_RECORDED` が持つ、選択された肢などの説明。
- `Brief Digest`: ゲートの時点でレビューの要約（ブリーフ）に付ける `sha256:<hex>`。ゲートを開く行と承認の行の両方にある。
- `Decisions Accepted Open`: 承認が、ゲートを開く行に載っていた未決の判断 id をそのまま受け入れたことの記録。
- `Changed Upstream Artifacts` / `Invalidated Downstream Artifacts` / `Invalidated Downstream Reviews`: 後ろ向きのジャンプの行にだけある欄。値は JSON 配列。

質問の記録（同ファイルの "Question records"）: 質問ごとに 8 桁の 16 進 `Question Id`、`Question Type`、`Question Chat`、`Question Shows`（`sha256:`）が行につく。"The ids are recorded only: nothing reads them to decide anything yet."

回答の記録の実例（`docs/guide/10-state-and-audit.md`）:

```text
## Question Answered
**Timestamp**: 2026-10-13T10:34:07Z
**Event**: QUESTION_ANSWERED
**Stage**: intent-capture
**Details**: Q9: One total per SKU
**Person Reply**: One total per SKU
```

### 3.5 `docs/reference/12-state-machine.md`（STAGE_JUMPED で何がリセットされ何が残るか）

要点（同ファイルの Audit event taxonomy の `STAGE_JUMPED` の行）:
- リセットされるもの: 実行の「試行」（stage attempt）。具体的には run floor、レビューと要約の試行、Unit のチェックポイント承認、ソースのベースライン。対象（`Target`）とそれ以降のステージが対象。
- 残るもの: ターゲットより前のステージの試行。例として「a jump back to Code Generation keeps each Unit's Functional Design」。
- 質問ファイル: 回答は残る。"A reset stage's questions file keeps its answers; the earlier attempt's summary answer in it is cleared when the next step for that stage is emitted, so the summary is confirmed again once."
- 後ろ向きのジャンプは、変更された上流の成果物のパスと無効化される下流の成果物・レビューのパスを行に束ねる。

原文の抜粋（`docs/reference/12-state-machine.md`）:

```
Records the destination slug on `--stage`/`--phase` jump. Backward jumps also bind the concrete changed upstream artifact paths and the downstream artifact/review paths invalidated by the reset. It starts a new attempt (run floor, review and summary attempts, Unit checkpoint approvals, source baseline) for its `Target` and every stage after it in the stage graph, the stages it resets; a stage before the `Target` keeps its attempt, so a jump back to Code Generation keeps each Unit's Functional Design (`stageJumpReaches`).
```

```
| `Verified/Active -> Pending` reset | backward `aidlc-jump execute` (reset phases with EXECUTE stages) | `tools/aidlc-jump.ts` |
```

実装（同コミット `core/tools/aidlc-jump.ts`）: 後ろ向きのジャンプでは `changedUpstreamArtifacts = stageArtifactPaths(pd, targetStage)`、`invalidatedDownstreamArtifacts` は下流ステージの既存成果物のファイルパス、`invalidatedDownstreamReviews` はレビュー記録のパスで、いずれもファイル単位のパス一覧（`JSON.stringify` した配列）として `STAGE_JUMPED` の行に保存される。

ステージの状態表記（`docs/guide/10-state-and-audit.md`）: `[ ]` 未着手、`[-]` 進行中、`[?]` 承認待ち、`[R]` 修正中、`[x]` 完了、`[S]` スキップ。"Redo flow: `[x]` or `[-]` -> `[ ]` -> `[-]`"、"Jump flow: `[-]` at stage A, you request jump to stage B, intervening stages are marked `[S]`"。

### 3.6 `core/aidlc-common/protocols/stage-protocol.md`

質問ファイルの形式（"Question Format" 節）:
- 質問ファイルは常に正本: "The questions file is always the source of truth."
- 質問ごとに `X. Other (please specify)` を最後の選択肢にする。例外は要約確認の 2 つの無記号の肢。
- 回答欄は `[Answer]:`。複数選択は `[Answer]: A, C`。
- 見出しは `## Q<n>. [<trade>] <title>`。固定なのは `Q<n>.` だけ。
- 完了確認: "Confirm ALL `[Answer]:` tags are filled in."

```
**Step 1: Create the questions file** in the appropriate `<record>/` directory with full [Answer]: tag format:
- Include options {{OPTION_LETTERS}} as appropriate for each question
- EVERY ordinary question MUST end with `X. Other (please specify)` as the final
  option. ...
- Leave all `[Answer]:` tags blank
```

```
For multi-select questions (where user may choose more than one option), add "(select all that apply)" to the question text. The user writes multiple letters: `[Answer]: A, C`
```

タイムスタンプ:
- 監査行の時刻はツールが付ける: "The audit trail never needs a timestamp from you: every row is stamped by the tool or hook that appends it."
- 成果物の雛形が UTC 時刻を求めるときはエンジンの時計から取る（`{{INVOKE}} engine now`）。"NEVER use date-only format (e.g. `2026-02-17`). Always include the time component and Z suffix."
- チャット方式で答えたときは、質問ファイルの `[Answer]:` に決まった値・タイムスタンプ・`**Mode:** chat` を記入する（"update each `[Answer]:` tag with the decided value, timestamp, and `**Mode:** chat`"）。
- 回答の方式は 3 つ: Guide me、I'll edit the file、Chat。

Artifact Re-use（"Artifact Re-use (backward jump / redo)" 節）。ステージが既存の成果物を見つけたときの 3 択:

```
   - **Keep** — Accept existing artifacts as-is, skip this stage's generation steps, proceed to approval gate
   - **Modify** — Display existing artifacts as starting context, then walk through the stage's question flow to identify what should change. Update artifacts in-place.
   - **Redo from scratch** — Ignore existing artifacts entirely and execute the stage fresh. Existing files are overwritten.
```

```
{{INVOKE}} engine state reuse-artifact <stage-slug> \
  --decision <keep|modify|redo> \
  --artifacts "<comma-separated list of existing artifacts found>" \
  [--unit <unit>] [--repo <repo>] [--single]
```

```
For a reviewer-backed stage, Keep and Modify retain the engine-owned findings
list and every human decision. Redo from scratch starts a fresh list for that
stage scope, resets numbering to `R-01`, and inherits no earlier decision.
```

後ろ向きジャンプの後の前向きの再実行では、後続の各ステージも同じ選択を出す（"This applies to ALL stages, not just jump targets"）。

ゲートの未決の判断（"Part 3" 付近）:

```
A stage whose artifacts end with decisions only the person can make may list
them in a fenced `aidlc-decisions` block in a declared artifact (yaml:
`decisions:` then `- id: <id>` items with `decision:`, `owner:` and
`blocking:` beside each). The engine records their ids on the gate-open row
(`Open Decisions`, `Decisions`) and Approve records them as accepted open; ...
```

### 3.7 `core/aidlc-common/protocols/stage-protocol-loopback.md`

要点:
- Build and Test の失敗の原因がコード生成にあるとき、Code Generation へ戻して直す手順。
- 戻す先は診断が名指しした Unit だけ。他の Unit は完成した成果物・レビュー・計画承認・チェックポイント承認を保つ。
- ループバックの回数は成果物 `test-results.md` の `## Loop-Back Log`（`### Loop-back N` の数。1 つの intent で最大 3 回）で数える。ジャンプが成果物を消さないことがその理由。
- 戻った後の Code Generation でも計画承認（Plan Approval）は新しい試行ごとにもう一度人に求める。

原文の抜粋（`core/aidlc-common/protocols/stage-protocol-loopback.md`）:

```
**The loop-back counter** lives in test-results.md under `## Loop-Back Log`:
the count of `### Loop-back N` entries IS the bound (max 3 per intent). This
artifact ledger is chosen over parsing the jump's audit rows because it
survives the backward jump (jumps reset checkboxes, never artifacts), is
colocated with the diagnosis it must carry anyway, and is readable at the
final gate; the rows the jump tool emits (a `STAGE_JUMPED` for every unit, a
unit-tagged `GATE_REJECTED` per reopened unit) remain the
deterministic audit cross-check.
```

```
**Plan approval on replay.** The jump opens a new stage attempt for each
unit it reopens, so that unit's prior Plan Approval (bound to the previous
attempt) cannot authorize the replay.
```

```
Backward jumps preserve artifacts, but the
route depends on whether code-generation has ever used the unit lifecycle
ledger:
```

自律ループバックの再実行での Artifact Re-use の決め方（同ファイル末尾）: 修正が対象とする Unit は Modify、それ以外の Unit は Keep、Build and Test 自身は Modify（Redo は `Loop-Back Log` を消すので禁止）。各決定は `engine state reuse-artifact` で監査される。

### 3.8 `core/aidlc-common/protocols/stage-protocol-reviewer.md`

要点:
- ステージのフロントマターに `reviewer` があると、成果物ができた後・承認ゲートの前に、別のサブエージェントとしてレビュアーを呼ぶ。レビュークラスは `adversarial`（反論と修正の繰り返し）か `advisory`（人のゲートのための 1 回だけの判断材料）。ideation・inception の文章ステージの既定は `advisory`。
- 質問ファイルのうち要約確認を持つステージ（`summary_confirmation`）の分は人がライトできる入力で、そのレビュー記録上の指紋が `summary-input:sha256:<digest>`。
- 古さの判定: 終端のレビューの領収（receipt）より後に、レビュー対象の成果物、`source-manifest.json`、または主張されたソースパスがライトされると領収は無効になる。エンジンは次の序数で 1 回だけ回復用の要求を許す。人の却下が成果物またはレビューに束縛された質問の内容を変える修正に至るときは、`revised` を報告する前にレビューを再実行する。

原文の抜粋（`core/aidlc-common/protocols/stage-protocol-reviewer.md`）:

```
**Reviewed outputs and summary inputs.** When a stage declares
`summary_confirmation` (`required` or `if-present`), declared `*-questions`
artifacts are writable human inputs. Their file manifest entry is
`summary-input:sha256:<digest>`: after normalizing line endings,
`summaryInputReviewFingerprint` masks only one visible summary-confirmation
answer value (blank, `Looks correct`, or `Request changes`). ... All other question
content remains bound; ... Only confirmation
bookkeeping preserves the review fingerprint; substantive question edits
invalidate its content binding even though the human Q&A write is permitted.
```

```
If a reviewed output, `source-manifest.json`, or
   claimed source path was written after the terminal receipt and voided it,
   the engine permits exactly one recovery request at the next ordinal; record
   its verdict, stop editing those same surfaces, and present the gate using
   the Review brief.
```

```
the engine already treats the earlier review as
stale (its receipt predates the revised content), and the new request binds
the revised bytes, so step 3 cannot mistake the old review for coverage of the
revision.
```

関連: `core/aidlc-common/protocols/stage-protocol-reviewer-repair.md`（古い領収の回復）と `stage-protocol-reviewer-unit.md`（Unit 単位）が別ファイルとしてある（中身は取得していない）。ソース束縛の領収の説明は `docs/guide/10-state-and-audit.md` の "Source-bound review receipts"（`Unit Source Fingerprint`、`source-manifest.json`）。

### 3.9 `core/aidlc-common/stages/inception/requirements-analysis.md`（FR/NFR の ID の規則）

要点（Step 10）: 機能要件は `FR{n}`、サブ要件は `FR{n}.{m}`、非機能要件は `NFR{n}`。"These IDs are permanent traceability keys. Downstream stages must preserve them exactly rather than renumbering or replacing them with prose references." ID は `traceability.json` の `ids` に記録する。

```
- **Functional requirements** — Organized by feature area or domain. Give every requirement a stable `FR{n}` ID (for example `FR1`) and every sub-requirement an `FR{n}.{m}` ID (for example `FR1.2`).
- **Non-functional requirements** — ... Give every requirement a stable `NFR{n}` ID (for example `NFR3`).

These IDs are permanent traceability keys. Downstream stages must preserve
them exactly rather than renumbering or replacing them with prose references.
```

```json
{
  "stage": "requirements-analysis",
  "ids": [
    { "id": "FR1", "kind": "functional" },
    { "id": "FR1.1", "kind": "functional", "of": "FR1" },
    { "id": "NFR1", "kind": "non-functional" }
  ]
}
```

```
every ID `requirements.md` defines, spelled exactly as it spells them (a
team's own form stays as it is), with its `kind`, and for a
sub-requirement the requirement it belongs to in `of`. Later stages trace from
this list, so an ID left out of it is left out of their tables. The reviewer
checks the list against `requirements.md`.
```

ステージのフロントマター: `review_class: advisory`、`reviewer: aidlc-product-lead-agent`、`sensors: [required-sections, upstream-coverage]`、`produces: [requirements, requirements-analysis-questions]`、`optional_produces: [traceability]`。

### 3.10 `core/aidlc-common/stages/ideation/intent-capture.md`（Assumption Confirmation）

要点（Step 5 "Resolve Assumptions"）:
- 2 つの成果物（`intent-statement.md`、`stakeholder-map.md`）はどちらも `## Assumptions & Open Questions` を持つ（無ければ `None.`）。
- どちらも `None.` でなければ、質問ファイルに `## Assumption Confirmation` を作り、全ての assumption を並べ、`A. Accept assumptions` と `B. Convert to follow-up questions` の 2 択を人に出す。回答は `log decision --question-kind assumption-confirmation` と `log answer` の対で記録する。
- 承認されても assumption は事実にならない。
- 回答欄が空のままのとき、レビュアーを呼ばず、完了へ進まない。
- 出所タグ `[assumption]` は `## Assumptions & Open Questions` の中だけに置ける（3.1 のセンサー）。

```
1. Create `## Assumption Confirmation` in `intent-capture-questions.md` if it
   is absent. ... List every assumption
   and these options: `A. Accept assumptions` and
   `B. Convert to follow-up questions`.
2. Present those two options as a structured question, log it through the
   standard question decision/answer pair (`log decision` with
   `--question-kind assumption-confirmation`, then `log answer` with the
   choice they made), END YOUR TURN, and wait.
3. On `Accept assumptions`, fill the confirmation answer exactly as
   `[Answer]: A. Accept assumptions` and retain the `[assumption]` labels.
   Acceptance does not turn an assumption into fact.
```

```
6. Unsupported content is omitted or elicited with a follow-up. If it is
   useful to preserve but cannot be confirmed, put it only under
   `## Assumptions & Open Questions` and tag each entry `[assumption]`.
```

---

## 4. 記述（段落・要件）の単位で他の記述への依存（親子）を表現できる仕組みがあるか

確認した範囲: 上の 3 節のファイルに加え、`core/sensors/`、`core/aidlc-common/`（stages・protocols）、`core/knowledge/aidlc-shared/` を「supersede」「derived_from」「depends_on」「parent_id」で検索し、`docs/reference/12-state-machine.md`、`docs/reference/20-commit-provenance.md`、`docs/guide/10-state-and-audit.md`、`core/tools/aidlc-jump.ts` のジャンプ部分を確認した。`core/tools/*.ts` の全実装の精査はしていない。

### 4.1 あるもの（粒度ごと）

要件の ID の単位で親子を持てるもの:
- `traceability.json` の `ids[].of`（サブ要件 → 親要件）。形式は 3.9 の JSON。`FR1` と `FR1.1` が並ぶとき `FR1` は子を通して追跡され、自分の行を要らない（`core/sensors/aidlc-traceability.md`）。
- `traceability.json` の `coverage[]`: `{ "id": 上流 ID, "status": ..., "target": 下流の要素 }`。形式は 3.2 の JSON。上流 ID → 下流の要素（業務ルール `BR1.1`、Unit、コードパス）の対応を、ステージごと・Unit ごとの表として持つ。`reverse[]` は上流に辿れない生成物（ORPHAN）。
- 受け入れ基準 `AC{group}.{story}.{criterion}`（`core/aidlc-common/stages/inception/user-stories.md`）と業務ルール `BR{group}.{seq}`（`core/aidlc-common/stages/construction/functional-design.md`）は ID の構造が番号体系に入っている。`rules.md` の各ルールは `source (FR{n}/NFR{n})` を持つ。
- これらの検査は `aidlc-traceability` センサー（ゲートで機械実行、既定は advisory）。

段落・箇条書き・表の行の単位で「出所」を持てるもの:
- `aidlc-claim-sources`（3.1）。実質的な段落・項目・表の行ごとの行内タグ `[desc]`・`[scope]`・`[Q<n>]`・`[memory:<id>]`・`[assumption]` が、登録簿・質問ファイルの回答に解決されるかを機械的に検査する。方向は「主張 → 出所」。対象ステージは Intent Capture だけ（`docs/reference/07-sensor-system.md` の表）。タグの値は登録簿の項目（質問の番号、メモリの規則）を指し、他の段落を指す文法は無い。

ファイル・成果物・ステージ・Unit・コンポーネントの単位で依存を持てるもの:
- ステージのフロントマターの `consumes`・`produces`・`requires_stage`（2.2）と、`aidlc-upstream-coverage`（成果物の参照の有無）。
- `depends_on`: `core/aidlc-common/stages/inception/units-generation.md`（Unit → Unit の依存。循環は不可）、`core/aidlc-common/stages/inception/domain-design.md`（コンポーネント → コンポーネント。`dependents` と対称）。
- ADR の状態 `Superseded by ADR-NNN`（`core/aidlc-common/protocols/stage-protocol-reviewer.md` が ADR の `## Status:` 見出しの値として挙げる）。
- 監査ログの `STAGE_JUMPED`: `Changed Upstream Artifacts` と `Invalidated Downstream Artifacts`・`Invalidated Downstream Reviews`。値は成果物とレビューのファイルパスの JSON 配列（`core/tools/aidlc-jump.ts`）。粒度はファイル。
- 監査ログの `ARTIFACT_REUSED`: `Artifacts`（ファイル名の並び）と `Kept Outputs`（`<sha256> <記録ディレクトリ相対のパス>`）。粒度はファイル。
- ゲートの `aidlc-decisions` ブロック: 成果物の中に `id`・`decision`・`owner`・`blocking` を持つ項目として、人に残る判断を並べる。ゲートを開く行に id が載り、承認が「未決のまま受け入れ」として記録する。他の項目への親子の欄は無い（`core/aidlc-common/protocols/stage-protocol.md`）。
- 監査ログの質問の記録: `Question Id`（8 桁の 16 進）、`Question Shows`（`sha256:`）。"The ids are recorded only: nothing reads them to decide anything yet."（`core/knowledge/aidlc-shared/audit-format.md`）
- コミットからレビュー済み Unit への逆引き: `aidlc attest resolve`（`docs/reference/20-commit-provenance.md`）。粒度はコードのパスとコミット。

### 4.2 見つからなかったもの

- 任意の段落・要件の記述の間で「この記述はあの記述に依存する（親子）」を、文書の中に記して機械的に辿れるようにする文法・欄・センサーは、確認した範囲では見つからなかった。
- `[Q<n>]` などの出所タグは主張から出所（質問の回答・登録簿）へ向かう 1 方向の参照で、主張どうしの親子を表さない。
- 後ろ向きのジャンプが「無効化」と記録する対象はファイル（成果物・レビュー）の単位で、段落や要件の単位ではない。
- `traceability.json` の `of` は FR・NFR の ID の親子に限る。ID の無い段落には親子の欄が無い。
