# Usage metering, release B: budget hook in Rust only

## Context
Second of the four usage-metering releases. The budget hook exists in Python and in Rust; release C changes how usage is counted and must find one implementation. Same behaviour for agents as in 0.4.5.

## Reference Documents
- [R01 Architecture v1](../../__reports__/usage_metering/00-architecture_v1.md) — section 10.B is the brief, 11 the settled decisions
- [R02 Release A, knowledge transfer](../../__reports__/usage_metering/01-knowledge_transfer_v0.md) — "What release B needs to know"
- [R03 Design and baseline](design_and_baseline.md) — interface, reuse list, delegated cases and test inventory of this release

## Goal
`budget.py` is gone, the budget hook exists only in Rust, and its counting code is a module of its own that release C can change.

## Pre-conditions
- [x] Release A is on `main` (v0.4.5) and the recorded scenarios pass

## Success Gates
- ✅ `test ! -e core/python/budget.py` and no reference to it outside the `__*__/` stores, which keep it as history
- ✅ The recorded `binary` results of every scenario kept are byte-identical to those of `bfe3364`, except `notes_ceiling_halt`, recorded again with its calls in another order
- ✅ The replay through both hooks has no unexplained difference
- ✅ `install_smoke` passes on macOS, Linux and Windows, and one live session on Windows shows a budget note
- ✅ CI has cut the release after the merge (v0.5.0), and its binaries print the new version
- ✅ A knowledge-transfer note tells release C what differed and what it needs

## Gotchas
- `core/` is the source, `plugins/` the copy: edit `core/`, then `python3 -I scripts/vendor_core.py`.
- Not in this release: the unknown-model fallback, token records, `prices.json`, the price download, the late last request.
- Alpine and other musl systems cannot run the shipped Linux binary. They have budgets today through the Python hook and lose them here; the session start message says so.

## Status
```mermaid
graph TD
    design_and_baseline[Design and baseline]:::done
    build[Build]:::done
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `design_and_baseline.md` | 📄 Leaf Task | ✅ Done |
| `build/` | 📁 Directory | ✅ Done |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
