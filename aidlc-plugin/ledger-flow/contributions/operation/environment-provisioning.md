---
target: environment-provisioning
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

### Step (ledger-flow): 出所と因果の記録

このステージの質問ファイルと成果物は、memory の「出所と因果の記録 (ledger-flow)」の規則に従って書く。質問には、前提にしたノードを宣言して、UID のタグを付ける。記述は、親を指定して登録し、UID のタグを付ける。記録したノードの親の指定をユーザーに示して、承認を受ける。ゲートを開く前に、センサー `ledger-gate` の結果に「失効」の印があれば、紐付けを維持できるノードの再有効化と、維持できないノードの破棄を、ユーザーに提案する。
