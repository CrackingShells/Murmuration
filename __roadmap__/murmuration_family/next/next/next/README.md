# Rename, hooks, hand-off, ledger

## Context
Level 3 of murmuration_family. Depends on L2: CI that vendors and builds for every plugin, the `murmuration-software` scaffold, and the MCP server. Produces the research rename, the software plugin's hooks and `/leaf` command, the lead hand-off, and the prediction ledger; L4 verifies the family end to end.

## Reference Documents
- [R01 architecture v0](../../../../../__reports__/murmuration_family/00-architecture_v0.md) — §4.3 ledger, §4.4 brief contract, D2 (MCP reads and records, hooks push)
- [R05 harness reach](../../../../../__reports__/murmuration_family/01-harness_reach_v0.md) — which hosts start a session from a note; Codex hook events and trust review
- [R06 cost model port](../../../../../__reports__/murmuration_family/02-cost_model_v0_port.md) — what `predict()` returns and its limits

## Goal
Both plugins carry their final names and behaviour: research renamed with a migration path, software enforced by hooks, the lead hands off near the window, and every level is predicted and scored.

## Pre-conditions
- [ ] L2 merged; `vendor_core.py --check`, `claude plugin validate` on both plugins and the MCP selftest pass on `feat/murmuration-family`

## Success Gates
- ✅ Each leaf's gates pass after it is rebased onto the integration tip, and again after the last L3 merge
- ✅ The three [REVIEW] verifiers (git guard bypass, state lost at hand-off, ledger drift logic) end in ACCEPT
- ✅ Each plugin's `hooks/hooks.json` parses and lists each hook once

## Gotchas
- `software_hooks`, `leaf_command`, `lead_handoff` and `prediction_ledger` all add rows to `plugins/murmuration-software/hooks/hooks.json`: the coordinator merges them one at a time and resolves that file by hand.
- Leaves edit `core/` and re-run `vendor_core.py`; a conflict in a vendored copy is resolved by re-running it, never by hand.
- `research_rename` moves `plugins/murmuration/` and merges last in this level, rebased over the others.
- Deviation (coordinator, 2026-12-17): `lead_handoff` depends on `software_hooks` (registry, software resume brief, PreCompact safety net), although they are authored as siblings. `software_hooks` merges first, then `lead_handoff` rebases, wires its safety-net gate onto them, and is verified once on the whole leaf.
- New binary subcommands follow the existing pattern: a Rust subcommand, a Python fallback, and an equality selftest between them. Hashed sources change, so local installs run the Python launcher until CI rebuilds.

## Status
```mermaid
graph TD
    next[End-to-end verification and pilot]:::planned
    research_rename[Research rename]:::inprogress
    software_hooks[Software hooks]:::inprogress
    leaf_command[Leaf command]:::done
    lead_handoff[Lead hand-off]:::inprogress
    prediction_ledger[Prediction ledger]:::inprogress
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `next/` | 📁 Directory | ⬜ Planned |
| `research_rename.md` | 📄 Leaf Task | 🔄 In Progress |
| `software_hooks.md` | 📄 Leaf Task | 🔄 In Progress |
| `leaf_command.md` | 📄 Leaf Task | ✅ Done |
| `lead_handoff.md` | 📄 Leaf Task | 🔄 In Progress |
| `prediction_ledger.md` | 📄 Leaf Task | 🔄 In Progress |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
