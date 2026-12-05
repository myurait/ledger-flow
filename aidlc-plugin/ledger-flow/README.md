# ledger-flow の AI-DLC plugin

AI-DLC (awslabs/aidlc-workflows) のセンサーから、Python のツール `ledger` を起動するための薄い plugin です。AI-DLC の `core/` は編集せず、センサー・ステージへの追加・規則だけを足します。

## 状態

AI-DLC の安定バージョン 2.11.5 で、`aidlc plugin validate`・`build`・`test` を通し、見本のプロジェクトに組み込んで、センサーの起動と結果の出方を確認しました (`design/20_確認の記録.md` の 7 章)。Claude Code の実際のセッションで、成果物の保存のたびにセンサーが起動するかは、まだ確認していません。試験済みの AI-DLC のバージョンは 2.11.5 だけです。

## 何をするか

- センサー `ledger-write` (保存で起動): 成果物と質問ファイルの保存のたびに、取り込みと検査を起動する
- センサー `ledger-gate` (ゲートで起動): ゲートの直前に、取り込みと検査を起動する
- どちらも `advisory` で、作業を止めない。印や報告は `findings` に 1 行ずつ出る
- ワーカーは、次の順に `ledger` を起動する
  1. `ledger aidlc import --record <記録ディレクトリ>` (保存されたパスから記録ディレクトリが分かるときだけ)
  2. `ledger import`
  3. `ledger check --json`
- `ledger aidlc import` の標準出力のうち `報告:` で始まる行は、印・検査の報告より前に `findings` へ入れる
- 取り込みの報告の行、印、検査の報告のどれかがあるときは `pass` が偽になる。AI-DLC が AI に返すのは不合格の結果だけで、`advisory` のセンサーは不合格でも作業を止めない
- `ledger` が入っていないときは、標準出力に何も出さず、終了コード 127 で終わる (AI-DLC は、ツールが無い場合の合格として記録する)
- `ledger` が失敗したときは、`pass` を偽にして失敗の内容を `findings` に出し、終了コード 0 で終わる
- `contributions/` で、Markdown の成果物と質問ファイルを作る既存のステージに、2 つのセンサーを足す
- `memory/rules.md` で、全ステージに共通の規則 (前提の宣言、記述のタグ、一次回答と承認の分け方、印の扱い) を足す

## 構成

```
aidlc-plugin/ledger-flow/
├── .aidlc-plugin/plugin.json
├── sensors/aidlc-ledger-write.md, aidlc-ledger-gate.md
├── tools/aidlc-sensor-ledger-write.ts, aidlc-sensor-ledger-gate.ts
├── contributions/<phase>/<stage>.md
└── memory/rules.md
```

## 前提

- AI-DLC のセンサーが on であること
- 導入先に `ledger` コマンド (ledger-flow のツール) が入っていて、`provenance/` が作ってあること
- Claude Code で使う導入先では、`ledger init --hooks` で、ユーザーの発言を保存するフックを入れてあること (親の指定の承認・再有効化・破棄の発言を、`--prompt <発言の番号>` で指定するため。AI-DLC の監査ログに残るのは、質問への回答として述べられた発言だけです)
- plugin とツールは同じバージョン番号でリリースする (`design/11_統合の管理.md`)

試験は、リポジトリの `tests/test_aidlc_plugin.py` にあります。
