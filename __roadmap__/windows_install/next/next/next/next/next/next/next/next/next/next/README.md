# Push and release

## Context
A3, level 5. Eliott pushes from a machine with GitHub credentials (this host has none, on purpose).

## Goal
0.3.3 released by CI and installed from Nest.

## Pre-conditions
- [ ] `live_dev_copy` done

## Success Gates
- ⬜ `push_release.md` gates pass

## Status
```mermaid
graph TD
    push_release[Push, merge and release 0.3.3]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `push_release.md` | 📄 Leaf Task | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
