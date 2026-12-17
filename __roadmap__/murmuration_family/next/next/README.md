# Vendoring, scaffold, MCP server

## Context
Level 2 of murmuration_family. Depends on L1: the profile-driven core with `scripts/vendor_core.py`, the cost model, the software roles and the verdict parser. Produces CI that keeps vendored copies honest and ships one binary build to every plugin, the `murmuration-software` plugin tree, and the portable MCP surface (decision D2). L3 builds the behaviour on top.

## Reference Documents
- [R01 architecture v0](../../../../__reports__/murmuration_family/00-architecture_v0.md) — §2 layers, D2/D3, §4.1 profile
- [R05 harness reach](../../../../__reports__/murmuration_family/01-harness_reach_v0.md) — which manifests and MCP config paths each host reads
- [R04 CONTRIBUTING](../../../../CONTRIBUTING.md) — CI jobs, one version, release rules

## Goal
CI vendors and builds for every plugin, the software plugin validates on Claude Code and Agent Plugins, and an MCP server answers status, policy and cost questions.

## Pre-conditions
- [ ] L1 merged and `python3 -I scripts/vendor_core.py --check` clean on `feat/murmuration-family`

## Success Gates
- ✅ ci_vendoring: the workflow fails on a planted drift and passes on the clean tree (run locally through the same commands the job runs)
- ✅ software_scaffold: `claude plugin validate plugins/murmuration-software` and `check_plugin.py` pass
- ✅ mcp_server: an MCP session over stdio lists the tools and answers each; verifier finds no protocol or state defect

## Gotchas
- `software_scaffold` creates `plugins/murmuration-software/`; `ci_vendoring` discovers plugins by `plugins/*/profile.json`, so its tests use a fixture plugin and the coordinator re-runs the vendoring after both merge.
- Release: one version for the family. Both `plugin.json` files bump together through `.cz.toml` `version_files`.
- Per R05, placeholders such as `${CLAUDE_PLUGIN_ROOT}` belong only in Claude Code's own files; the root `mcp.json` read by other hosts needs a form those hosts resolve.

## Status
```mermaid
graph TD
    next[Rename, hooks, hand-off, ledger]:::planned
    ci_vendoring[Core vendoring and drift check]:::inprogress
    software_scaffold[Software plugin scaffold]:::inprogress
    mcp_server[MCP server]:::inprogress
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
| `ci_vendoring.md` | 📄 Leaf Task | 🔄 In Progress |
| `software_scaffold.md` | 📄 Leaf Task | 🔄 In Progress |
| `mcp_server.md` | 📄 Leaf Task | 🔄 In Progress |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
