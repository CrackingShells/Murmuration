# Proof

## Context
Follows the build. `budget.py` still exists here, so it can serve as the independent reference one last time.

## Goal
Nothing is miscounted, no stored file is misread, and no wrong binary is installed.

## Pre-conditions
- [ ] `rust_hook` and `installer` are merged into the release branch

## Success Gates
- ✅ Both reviewers accept, on correctness and on fit

## Status
```mermaid
graph TD
    review_counting[Review counting]:::inprogress
    review_installer[Review installer]:::planned
    removal[Removal]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `review_counting.md` | 📄 Leaf Task | 🔄 In Progress |
| `review_installer.md` | 📄 Leaf Task | ⬜ Planned |
| `removal/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
