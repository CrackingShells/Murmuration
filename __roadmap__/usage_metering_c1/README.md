# Usage metering, release C1: store tokens, derive costs

## Context
Third of the usage-metering releases, first half. 0.5.0 keeps only USD and charges unknown models as Opus 5.5. C1 stores tokens, model and time per request and derives costs from dated prices. C2 (final totals, `/lab-status`, global policy file, CI boundary check) starts from the released C1.

## Reference Documents
- [R01 Architecture v1](../../__reports__/usage_metering/00-architecture_v1.md) — the brief, section 10.C
- [R02 Knowledge transfer from release B](../../__reports__/usage_metering/02-knowledge_transfer_v0.md) — what release B leaves
- [R03 Design and module map](../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract of this release

## Goal
Every budgeted agent's requests are stored as tokens, every cost is derived from a dated price or shown as unknown, and one query of the Rust binary serves the budget hook's readers.

## Pre-conditions
- [ ] The plan is approved by Eliott (2026-12-31)
- [ ] Release B is out as 0.5.0

## Success Gates
- ✅ `[run]` `cargo test --manifest-path core/rust/Cargo.toml`, `python3 -I scripts/golden_hooks.py --check`, `python3 -I scripts/vendor_core.py --check`, the `--selftest` of each changed Python script, `scripts/e2e_handoff.py` and `scripts/e2e_family.py` pass
- ✅ `[behavioral]` A live session with nested agents and one compaction equals an independent count of its transcripts and compaction log
- ✅ `[behavioral]` A model without a price shows tokens and "cost unknown" in the budget note, status and ledger
- ✅ `[behavioral]` An agent started under 0.5.0 keeps its limits, raises and spend after the update
- ✅ `[behavioral]` An update from 0.5.0 inside a running session leaves budgets and the git guard on, on macOS and on Windows
- ✅ `[run]` The budget hook's median time is not above 0.5.0 by more than 20 % and more than 2 ms, cold and resumed
- ✅ `[run]` The Python files under `core/python/`, without `install_binary.py`, have fewer lines than the 9677 at `db11949`
- ✅ `[static]` Both reviews are closed, and a pull request title and body are written. Nothing is pushed

## Gotchas
- Three roles of a check. **Probe**: before implementation, to learn. **Confirm**: right after, to show the step worked. Both run once; the result is noted in the leaf and the code is deleted, never committed. **Guard**: stays in the suite, names one future mistake, was seen failing on an injected bug. Existing checks that are only run again are marked existing. A check without a role is a defect.
- Guards of this release are G1 to G8, each described in the leaf that writes it. Another one needs a named mistake that none of these catches.
- New logic goes to Rust. Python calls the binary and passes the result on, because later releases remove the Python layers.
- `core/` is the source, `plugins/` the copy: edit `core/`, then `python3 -I scripts/vendor_core.py`. `core/python/cost_model/` is not touched.
- A recorded golden scenario is never rewritten. A step that changes behaviour retires the scenarios it changes and records replacements under new names, in its own commit.
- Self-tests run on the vendored copies (`plugins/*/scripts/`), so vendor first. `install_binary.py` cannot run its self-test from `core/python/`.
- Each leaf reports lines added and removed, and what it deleted.

## Status
```mermaid
graph TD
    token_records[Token records per request]:::inprogress
    installer_update[A newer binary installs at the next prompt]:::inprogress
    budgets[Budgets on tokens and dated prices]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `token_records.md` | 📄 Leaf Task | 🔄 In Progress |
| `installer_update.md` | 📄 Leaf Task | 🔄 In Progress |
| `budgets/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
