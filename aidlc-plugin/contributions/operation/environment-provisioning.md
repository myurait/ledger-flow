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

このステージの質問ファイルと成果物は、memory の「出所と因果の記録 (ledger-flow)」の規則に従って書く。ゲートを開く前に、センサー `ledger-gate` の結果に「覆った」の印があれば、質問ファイルに、改定後の前提で承認し直すか答え直すかの質問として足す。
