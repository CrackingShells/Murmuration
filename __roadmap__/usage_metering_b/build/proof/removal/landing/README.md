# Landing

## Context
Last level: everything that needs the whole release in one place.

## Goal
The release is on `main`, cut by CI, and release C knows what it needs.

## Pre-conditions
- [ ] `remove_python_hook` is merged into the release branch
- [ ] Eliott has agreed to the push and the pull request

## Success Gates
- ⬜ The pull request is merged with Eliott's agreement, and CI has cut the release

## Status
```mermaid
graph TD
    land_and_close[Land and close]:::inprogress
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `land_and_close.md` | 📄 Leaf Task | 🔄 In Progress |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
