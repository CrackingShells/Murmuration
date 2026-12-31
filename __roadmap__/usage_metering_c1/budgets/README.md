# Budgets on tokens and dated prices

## Context
Needs the token records and the installer rule. Gives every later reader one price function, and the budget hook a state without a USD baseline.

## Reference Documents
- [R01 Architecture v1](../../../__reports__/usage_metering/00-architecture_v1.md) — the brief, section 10.C
- [R02 Knowledge transfer from release B](../../../__reports__/usage_metering/02-knowledge_transfer_v0.md) — what release B leaves
- [R03 Design and module map](../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract of this release

## Goal
Costs come from dated prices or are unknown, and budgets keep working through an update.

## Pre-conditions
- [ ] `token_records.md` and `installer_update.md` are done and integrated
- [ ] The live update from 0.5.0 works on macOS and Windows

## Success Gates
- ✅ `[run]` `python3 -I scripts/golden_hooks.py --check` passes, and no recorded result was edited
- ✅ `[static]` No fallback price is left

## Status
```mermaid
graph TD
    budget_and_prices[Dated prices, unknown cost, versioned state]:::inprogress
    readers[Readers of usage]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `budget_and_prices.md` | 📄 Leaf Task | 🔄 In Progress |
| `readers/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
