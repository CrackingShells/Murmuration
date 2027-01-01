# Reviews

## Context
Two reviewers who implemented nothing read the whole branch in parallel, before anything is proven live.

## Goal
Every finding is fixed or answered with evidence.

## Pre-conditions
- [ ] `lab_status_and_boundary` is merged

## Success Gates
- ⬜ `[static]` Both reviews have no open finding

## Status
```mermaid
graph TD
    review_totals[Attack the totals]:::planned
    review_reuse_and_cost[Read for reuse and cost]:::planned
    land[Land]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `review_totals.md` | 📄 Leaf Task | ⬜ Planned |
| `review_reuse_and_cost.md` | 📄 Leaf Task | ⬜ Planned |
| `land/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
