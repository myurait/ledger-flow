English | [日本語](README.ja.md)

> **Archived / Moved**: This prototype repository has been archived and succeeded by **[myurait/sdd-ui](https://github.com/myurait/sdd-ui)** (Live Demo: https://myurait.github.io/sdd-ui/). Please follow active development there.

# LEDGER-flow

**Lifecycle Evidence, Development Governance & Review — flow**

A lightweight, Git-native local tool that builds an explicit causal DAG of specifications, hypotheses, Q&A, and decisions — automatically marking downstream nodes as **invalidated** whenever an upstream premise changes or is discarded, so contradictory decisions never linger as active specifications.

## Core Design (v0.3)

1. **4-State Lifecycle**: `proposed` (unapproved AI assumptions / root proposals), `active`, `invalidated` (computed dynamically on check), and `discarded` (preserved as historical record). Supports `rebind` to re-parent valid children onto replacement nodes without cascading UID rewrites.
2. **Spec-Item Granularity & Declarative Sync**: Tracks meaningful specification/decision items rather than every prose paragraph. Integrates natively with AI-DLC permanent IDs (`FR`/`NFR`/`AC`/`BR`), `traceability.json`, `rules.md`, questions, and audit logs.
3. **3-Stage Invalidation Guard**:
   - **Write**: Non-blocking concise notice of affected invalidated nodes
   - **Gate (`ledger check --strict`)**: Blocks progression when unresolved invalidated or proposed nodes remain
   - **Read (`ledger context`)**: Outputs an AI-safe brief separating active specifications from forbidden invalidated/discarded items
4. **Local Decision Web UI (`ledger ui`)**: Localhost-only (`127.0.0.1`) visual approval interface with 3 interactive layout prototypes (`a`: Canvas Inspector, `b`: Triage Workbench, `c`: Document-Synced Split) for direct human approval, revalidation, rebinding, and discard.
5. **Zero Heavy Dependencies**: Pure Python 3.10+ and PyYAML — no Doorstop dependency, no external server, AI-tool agnostic.

## Quick Start

```bash
uv tool install git+https://github.com/myurait/ledger-flow
ledger init
ledger doc add docs/requirements.md
ledger sync
ledger check --strict
ledger context
ledger ui
```

Run tests:

```bash
uv run pytest
```

## Documentation

- Specifications: [`spec/`](spec/00_vision_and_requirements.md) and [`spec/adr/`](spec/adr/)
- Architecture Review & Redesign Notes: [`review/README.md`](review/README.md)

## License

MIT
