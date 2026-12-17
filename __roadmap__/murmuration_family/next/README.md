# Core, cost model, software roles

## Context
Level 1 of murmuration_family. Depends on L0: the profile contract (schema, loader, research profile, split table), the brief contract skill, and the harness reach findings. Produces the profile-driven core with its vendoring tool, the cost model v0, and the software roles; L2 packages them.

## Reference Documents
- [R01 architecture v0](../../../__reports__/murmuration_family/00-architecture_v0.md) — §2 vendoring layout, §4.1–4.2 and §4.5 contracts, §5 roles
- [R02 Phase A synthesis](/Users/hacker/Documents/src/CrackingShells/agent-cost-theory/__statera__/synthesis.md) — the numbers cost_model_v0 must reproduce

## Goal
The research plugin runs from a profile-driven core with unchanged output, the cost model answers the synthesis rows, and the software roles are written.

## Pre-conditions
- [ ] L0 merged into `feat/murmuration-family`: `core/profile.schema.json`, `core/python/profile.py`, `plugins/murmuration/profile.json`, `core/skills/brief-contract/`, `01-harness_reach_v0.md`

## Success Gates
- ✅ core_extraction: golden hook outputs byte-identical; every `--selftest`, `cargo test` and `vendor_core.py --check` pass; verifier finds no silent output change
- ✅ cost_model_v0: differential tests against the lab's scripts pass; verifier finds no port mismatch
- ✅ After merging all three, `python3 -I scripts/vendor_core.py` re-run on the integration branch leaves the tree clean

## Gotchas
- `core_extraction` and `cost_model_v0` both add under `core/python/`, in disjoint paths (`cost_model/` is new). `vendor_core.py` arrives with core_extraction, so cost_model and the verdict parser are vendored by re-running it at integration.
- The hook binary is installed in `${CLAUDE_PLUGIN_DATA}/bin/`, not the plugin root: it finds `profile.json` through `CLAUDE_PLUGIN_ROOT` in its environment. Confirm the variable reaches every hook event before relying on it.

## Status
```mermaid
graph TD
    next[Vendoring, scaffold, MCP server]:::planned
    core_extraction[Core extraction]:::inprogress
    cost_model_v0[Cost model v0]:::inprogress
    software_roles_design[Software roles design]:::inprogress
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
| `core_extraction.md` | 📄 Leaf Task | 🔄 In Progress |
| `cost_model_v0.md` | 📄 Leaf Task | 🔄 In Progress |
| `software_roles_design.md` | 📄 Leaf Task | 🔄 In Progress |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
