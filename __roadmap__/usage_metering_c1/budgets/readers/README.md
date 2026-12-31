# Readers of usage

## Context
Needs records, prices and the versioned state. Replaces the Python code that works out agents, runs and spend from the hook's files by one query of the binary.

## Reference Documents
- [R01 Architecture v1](../../../../__reports__/usage_metering/00-architecture_v1.md) — the brief, section 10.C
- [R02 Knowledge transfer from release B](../../../../__reports__/usage_metering/02-knowledge_transfer_v0.md) — what release B leaves
- [R03 Design and module map](../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract of this release

## Goal
Status and ledger read usage from `murmuration usage` and nowhere else.

## Pre-conditions
- [x] `budget_and_prices.md` is done and integrated

## Success Gates
- ⬜ `[static]` No Python reads the hook's log or state files for usage
- ⬜ `[run]` The Python line count is below 9677, counted as in the campaign's gate

## Status
```mermaid
graph TD
    usage_and_readers[murmuration usage, status and ledger]:::inprogress
    review[Reviews]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `usage_and_readers.md` | 📄 Leaf Task | 🔄 In Progress |
| `review/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
