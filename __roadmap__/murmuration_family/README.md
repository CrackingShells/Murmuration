# murmuration_family

## Context
Splits today's `murmuration` plugin into a family on one shared core: `murmuration-research` (the renamed research team) and `murmuration-software` (a coordinator-led software team), for Claude Code and Agent Plugins 1.0 clients. Roles and defaults come from the Phase A token cost model and Eliott's answers of 2026-12-17; every policy value is a sourced parameter, the cost model is swappable, and a prediction ledger checks it against actual spend. Integration branch `feat/murmuration-family` in its own worktree; it lands through one reviewed PR, on Eliott's go.

## Reference Documents
- [R01 architecture v0](../../__reports__/murmuration_family/00-architecture_v0.md) — shape, decisions D1–D3, contracts (§4), roles, risks
- [R02 Phase A synthesis](/Users/hacker/Documents/src/CrackingShells/agent-cost-theory/__statera__/synthesis.md) — the priced decisions and what the lab did not establish
- [R03 Phase A model](/Users/hacker/Documents/src/CrackingShells/agent-cost-theory/__design__/model.md) — per-call cache rule and closed forms that cost_model_v0 ports
- [R04 CONTRIBUTING](../../CONTRIBUTING.md) — commit types, lanes, release rules

## Goal
Both plugins install and run from this repository, share one vendored core, and predict their own cost.

## Pre-conditions
- [x] Architecture plan approved by Eliott; λ = 9 with ties to one reviewer (2026-12-17)
- [x] Integration worktree `feat/murmuration-family` cut from `origin/main` at 2041718 (murmuration 0.3.3)
- [ ] Wolfram is not required: the licence server is down, so nothing in build or run time may depend on it

## Success Gates
- ✅ Every [REVIEW] leaf passes its gates and an adversarial verifier's attacks
- ✅ `murmuration-research` produces byte-identical hook output and `harness.jsonl` lines on the recorded self-test payloads, before and after the split
- ✅ The cost model v0 reproduces the lab's numbers (synthesis rows 1–11, held-out reads) within the lab's rounding, with no Wolfram
- ✅ Both plugins pass `claude plugin validate` and `check_plugin.py`, and coexist in one project without touching each other's agents
- ✅ Nothing is pushed to GitHub or Nest, and no PR is opened, without Eliott's go

## Gotchas
- **Vendoring keeps today's layout.** `core/rust` is copied to `plugins/<name>/rust`, `core/python/*` to `plugins/<name>/scripts/`, `core/skills/*` to `plugins/<name>/skills/`; plugin-specific files sit beside them and are never overwritten. So CI, `build_manifest.py` sources-hash and `install_binary.py` keep working at every commit. Vendored files are generated: edit `core/`, then run `python3 -I scripts/vendor_core.py`.
- Any change to a hashed source (Rust, hook scripts) makes local `install_binary.doubt()` report "sources changed" and install the Python launcher until CI rebuilds. Expected; never commit binaries by hand (`build(bin)` is CI's).
- Commit types follow CONTRIBUTING: code types (`feat`, `fix`, `refactor`, `test`, `build`, `ci`, `docs`) for plugin and core work, `rdm(murmuration_family)` for this roadmap, `reports(murmuration_family)` for reports. A research type never touches `plugins/**`.
- **Subagent environment.** Grep and `grep -r` are blocked by the colgrep hook: run colgrep `index_build` on the worktree path, then `search` with absolute `paths`. System `python3` (stdlib only, run with `-I`); `cargo` for Rust. One `CARGO_TARGET_DIR` per worktree under the scratchpad, deleted at merge.
- **Git rules (Candler M4).** No `git checkout --`, `git restore` or `git stash` over uncommitted work; `git rebase -x` only as `env -u GIT_DIR -u GIT_WORK_TREE git rebase -x ...`; no `git config` writes to the shared repository; subagents never push. Every commit builds.
- **Shared files at L3.** `software_hooks`, `leaf_command` and `lead_handoff` all edit `plugins/murmuration-software/hooks/hooks.json`. The coordinator merges L3 one leaf at a time and re-runs the hook self-tests after each.
- MCP tools are one module each under `core/python/mcp_tools/` (discovered by directory scan), so later leaves add tools without editing the server.
- `candler_pilot` is another repository and a live, paid run: it starts only on Eliott's go.

## Status
```mermaid
graph TD
    next[Core, cost model, software roles]:::planned
    profile_contract[Profile contract and policy block]:::inprogress
    harness_reach_probe[Harness reach probe]:::inprogress
    brief_contract[Brief contract skill]:::inprogress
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
| `profile_contract.md` | 📄 Leaf Task | 🔄 In Progress |
| `harness_reach_probe.md` | 📄 Leaf Task | 🔄 In Progress |
| `brief_contract.md` | 📄 Leaf Task | 🔄 In Progress |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
