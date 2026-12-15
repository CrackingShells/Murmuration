# Live check

## Context
A3, level 4. The one live check before the push, on a local dev copy built from this branch.

## Goal
Murmuration seen working live on Windows with `python3` reachable, and the banner's "known bug" dropped.

## Pre-conditions
- [ ] `verify` done

## Success Gates
- ⬜ `live_dev_copy.md` gates pass

## Status
```mermaid
graph TD
    live_dev_copy[Live session on a local dev copy]:::inprogress
    next[Push and release]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `live_dev_copy.md` | 📄 Leaf Task | 🔄 In Progress |
| `next/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
