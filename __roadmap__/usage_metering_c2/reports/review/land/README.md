# Land

## Context
Last level: the finished branch is measured and proven live, and left ready for a pull request.

## Goal
Every check of the release has a stated result, and release D has its hand-over note.

## Pre-conditions
- [ ] Both reviews are closed

## Success Gates
- ⬜ `[static]` Each check has a result or is named as not done
- ⬜ `[static]` Nothing is pushed; no build, worktree or process is left except the branch's own worktree

## Status
```mermaid
graph TD
    land_and_close[Prove live and close]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `land_and_close.md` | 📄 Leaf Task | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
