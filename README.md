English | [日本語](README.ja.md)

# LEDGER-flow

**Lifecycle Evidence, Development Governance & Review — flow**

A tool that records, for every statement in your definition documents (requirements, specifications, designs, and work definitions), where the statement came from and which answers, approvals, and premises it rests on. When an upstream statement is revised, it shows which downstream specifications and decisions may be overturned.

> Under development. Only some of the commands work yet. See [design/12_実装の計画.md](design/12_実装の計画.md) (Japanese) for the plan.

## The problem

When an AI makes specification decisions and designs, serious rework follows. A user's answer is given on top of the premises that looked best at the time. When a premise is later overturned, the decisions built on that answer are not revisited, and they stay in the documents as contradictory decisions.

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
5. When an upstream statement is revised, show that downstream specifications and decisions may be overturned
6. Cover all definition documents: system definitions (requirements, specifications, designs) and work definitions

## How it is built

- It extends [AI-DLC](https://github.com/awslabs/aidlc-workflows) with a plugin, without modifying AI-DLC.
- It uses [Doorstop](https://github.com/doorstop-dev/doorstop) to store the tree.
- Only what the existing parts lack (recording answers and approvals, computing "may be overturned" down to grandchildren and beyond, display, and resolution) is built, as the `ledger` command.
- The "may be overturned" mark is used for display and reporting. It never blocks work.
- It runs on your own machine and git. It uses no external service.
- The command itself does not depend on a particular AI tool. Tool-specific parts are thin layers that only invoke the command.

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
