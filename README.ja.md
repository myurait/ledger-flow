[English](README.md) | 日本語

# LEDGER-flow

**Lifecycle Evidence, Development Governance & Review — flow**

定義文書（要件・仕様・設計と、作業の定義）の記述ごとに、出所と、どの回答・承認・前提から来たかを記録し、上位が改定されたときに、下位の仕様・決定を失効したものとして可視化するツールです。

> 実装中です。コマンド `ledger` は動きます。AI-DLCとの接続は、確認が残っています。進め方は [design/12_実装の計画.md](design/12_実装の計画.md)、確認した内容は [design/20_確認の記録.md](design/20_確認の記録.md) にあります。

## 解決したい問題

AIに仕様の決定や設計をさせると、重大な手戻りが起きます。ユーザーの回答は、その時点で最善と思った前提の上で出したものです。前提がひっくり返っても、その回答に基づく決定は見直されず、矛盾した決定として文書に残ります。

原因は、記述がどの経緯・順序で文書化されたかを記録せず、ユーザーから得た回答をすべて並列に扱っていることにあります。

## 方針

1. 記述ごとに出所を区別する
   - ユーザーの一次回答
   - AIが整理した情報
   - AIが補完した情報
   - ユーザーから承認を受けた情報
2. 承認は、答えた対象の提案と、その時点の前提と組で記録する
3. どの経緯・順序で文書化されたかを残す
4. 記述をツリーノードで結び、因果関係を記録する
5. 上位が改定されたら、下位の仕様・決定を失効したものとして可視化する
6. 対象は、システムの定義文書（要件・仕様・設計）と、作業の定義文書のすべて

## 作り方

- [AI-DLC](https://github.com/awslabs/aidlc-workflows) を作り替えずに、pluginで拡張します。
- ツリーの記録には [Doorstop](https://github.com/doorstop-dev/doorstop) を使います。
- 既存の部品に無い働き（回答・承認の記録、孫以降までの「失効」の計算、表示、承認と破棄）だけを、コマンド `ledger` として作ります。
- 「失効」の印は、表示と報告に使います。作業は止めません。
- 手元のマシンとgitだけで動きます。外部サービスは使いません。
- コマンドの本体は、特定のAIツールに依りません。AIツールごとに違う部分は、コマンドを起動するだけの薄い部分に分けます。

## 使い方

Python 3.10以上（3.15未満）と [uv](https://docs.astral.sh/uv/) が要ります。リリースの前なので、コミットを指定して入れます。

```bash
uv tool install git+https://github.com/myurait/ledger-flow@<コミット>
```

定義文書のあるリポジトリで、ノードの保存場所 `provenance/` を作り、対象の文書を登録します。

```bash
ledger init
ledger doc add docs/requirements.md
ledger doc add docs/design.md
```

質問・提案と、それへのユーザーの回答・承認を記録し、記述を登録します。親になるのは、指定したノード（`--to`・`--premise`・`--parent`）だけで、ツールが自動で結ぶノードはありません。記述の登録で返るUIDを、文書の記述の末尾にタグ（`[ST-xxxxxxxx]` の形）として付けます。

```bash
ledger ask --doc docs/design.md --text "検索の結果はタスクごとに出すか" --premise <前提のUID>
ledger answer --origin 承認 --to <質問のUID> --doc docs/design.md --prompt <発言の番号> --text "A"
ledger register --doc docs/design.md --origin 整理 --parent <回答のUID> --text "タスクごとに一意のキーを持つ。"
ledger import
```

`--prompt` は、`ledger init --hooks` で入れたClaude Codeのフックが保存した、ユーザーの発言の番号です（`ledger prompts` で一覧が出ます）。フックを使わないときは、発言の原文が残っている文書を、`--text <原文> --source <文書のパス>` で指定します。原文が、保存された発言にも文書にもそのまま現れないときは、`ledger approve`・`ledger discard` はエラーになります。

親の指定はAIが行い、ユーザーが `ledger approve` で承認します。親の指定が承認されていないノードは、「承認待ち」と表示されます。

```bash
ledger approve <UID>... --prompt <発言の番号>
```

上位の記述を書き直したあとに検査すると、その記述を親にしたノードと、その下のノードに「失効」の印が出ます。

```bash
ledger check
ledger tree <UID>
ledger show <UID>
ledger docs
```

失効したノードは、AIの提案とユーザーの発言を根拠に、1つずつ扱います。紐付けを維持できるノードは `ledger approve` で再有効化し、維持できないノードは `ledger discard` で破棄します。既存のノードの親を付け替えるコマンドはありません。旧いノードを破棄し、新しい親で登録し直します。コマンドの一覧と条件は [design/13_コマンドとファイルの形.md](design/13_コマンドとファイルの形.md) にあります。

開発では、次の1つのコマンドで、すべての試験を実行します。

```bash
uv run pytest
```

## 文書

設計と計画は `design/` にあります。

- [10_設計.md](design/10_設計.md): 出所と因果を管理する設計
- [11_統合の管理.md](design/11_統合の管理.md): リポジトリの管理方針と、既存のプロジェクトへの適用
- [12_実装の計画.md](design/12_実装の計画.md): ビジョン、全体の計画と順序、実装とリポジトリ管理のルール
- [13_コマンドとファイルの形.md](design/13_コマンドとファイルの形.md): コマンドとファイルの形
- [01_調査結果.md](design/01_調査結果.md): 類似の方針・手法・ツールの調査

## 旧LEDGER-flow

役の定義・ルール・テンプレートと `ledger init` で配る、以前のLEDGER-flowの内容は、タグ [`v0.1-archive`](https://github.com/myurait/ledger-flow/tree/v0.1-archive) にあります。以前のLEDGER-flowを導入済みのプロジェクトは、導入の時点で内容をコピーしているので、そのまま動きます。

## ライセンス

MIT
