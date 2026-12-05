English | [日本語](README.ja.md)

# LEDGER-flow

**Lifecycle Evidence, Development Governance & Review — flow**

A tool that records, for every statement in your definition documents (requirements, specifications, designs, and work definitions), where the statement came from and which answers, approvals, and premises it rests on. When an upstream statement is revised, it marks the downstream specifications and decisions as invalidated.

> Under development. The `ledger` command works; the AI-DLC connection is not fully verified yet. See [design/12_実装の計画.md](design/12_実装の計画.md) for the plan and [design/20_確認の記録.md](design/20_確認の記録.md) for what has been verified (both Japanese).

## The problem

When an AI makes specification decisions and designs, serious rework follows. A user's answer is given on top of the premises that looked best at the time. When a premise is later invalidated, the decisions built on that answer are not revisited, and they stay in the documents as contradictory decisions.

The cause is that nothing records in what sequence and from what the statements were written, and every answer obtained from the user is treated as if it stood side by side with the others.

## Policy

1. Distinguish the origin of every statement
   - the user's first-hand answer
   - information the AI organized
   - information the AI filled in
   - information the user approved
2. Record an approval together with the proposal it answered and the premises that held at that time
3. Keep the sequence in which the documents were written
4. Connect statements as tree nodes and record the causal relationships
5. When an upstream statement is revised, mark downstream specifications and decisions as invalidated
6. Cover all definition documents: system definitions (requirements, specifications, designs) and work definitions

## How it is built

- It extends [AI-DLC](https://github.com/awslabs/aidlc-workflows) with a plugin, without modifying AI-DLC.
- It uses [Doorstop](https://github.com/doorstop-dev/doorstop) to store the tree.
- Only what the existing parts lack (recording answers and approvals, computing "invalidated" down to grandchildren and beyond, display, and approval and discard) is built, as the `ledger` command.
- The "invalidated" mark is used for display and reporting. It never blocks work.
- It runs on your own machine and git. It uses no external service.
- The command itself does not depend on a particular AI tool. Tool-specific parts are thin layers that only invoke the command.

## Usage

You need Python 3.10 or later (below 3.15) and [uv](https://docs.astral.sh/uv/). There is no release yet, so install from a commit.

```bash
uv tool install git+https://github.com/myurait/ledger-flow@<commit>
```

In the repository that holds your definition documents, create the node store `provenance/` and register the documents.

```bash
ledger init
ledger doc add docs/requirements.md
ledger doc add docs/design.md
```

Record questions and proposals, record the user's answers and approvals to them, and register statements. A parent is only a node you specify (`--to`, `--premise`, `--parent`); nothing is linked automatically. `ledger register` returns a UID; put it at the end of the statement in the document as a tag (`[ST-xxxxxxxx]`). Origins are given in Japanese: `一次回答` (first-hand answer), `整理` (organized), `補完` (filled in), `承認` (approved).

```bash
ledger ask --doc docs/design.md --text "Should search results be listed per post?" --premise <premise UID>
ledger answer --origin 承認 --to <question UID> --doc docs/design.md --prompt <prompt number> --text "A"
ledger register --doc docs/design.md --origin 整理 --parent <answer UID> --text "Each post has a unique key."
ledger import
```

`--prompt` is the number of a user prompt saved by the Claude Code hooks that `ledger init --hooks` installs (`ledger prompts` lists them). Without the hooks, point to a document that holds the user's verbatim words with `--text <verbatim text> --source <document path>`. `ledger approve` and `ledger discard` fail when the text appears verbatim neither in a saved prompt nor in that document.

The AI specifies the parents, and the user approves that specification with `ledger approve`. A node whose parents are not yet approved is shown as "承認待ち" (awaiting approval of its parents).

```bash
ledger approve <UID>... --prompt <prompt number>
```

After you revise an upstream statement, the check marks the nodes that rest on it, and the nodes below them, as "invalidated".

```bash
ledger check
ledger tree <UID>
ledger show <UID>
ledger docs
```

An invalidated node is handled one by one, on the AI's proposal and the user's statement: `ledger approve` revalidates a node whose link can be kept, and `ledger discard` discards one that cannot. There is no command that changes the parent of an existing node; discard the old node and register it again with the new parent. The full command list and conditions are in [design/13_コマンドとファイルの形.md](design/13_コマンドとファイルの形.md) (Japanese).

For development, one command runs all tests.

```bash
uv run pytest
```

## Documents

Design and planning documents are in `design/` (Japanese).

- [10_設計.md](design/10_設計.md): the design for managing origin and causality
- [11_統合の管理.md](design/11_統合の管理.md): repository policy and adoption in existing projects
- [12_実装の計画.md](design/12_実装の計画.md): vision, overall plan and order, and rules for implementation and repository management
- [13_コマンドとファイルの形.md](design/13_コマンドとファイルの形.md): commands and file formats
- [01_調査結果.md](design/01_調査結果.md): survey of similar policies, methods, and tools

## The previous LEDGER-flow

The previous LEDGER-flow (role definitions, rules, templates, distributed with `ledger init`) is kept at the tag [`v0.1-archive`](https://github.com/myurait/ledger-flow/tree/v0.1-archive). Projects that adopted it copied its contents at that time, so they keep working as they are.

## License

MIT
