# Removal

## Context
Follows the proof. From here there is no Python hook to compare with.

## Goal
One implementation is left, and no test, script or text refers to the other.

## Pre-conditions
- [ ] Both reviews in `proof/` are accepted, and every replay difference has an explanation

## Success Gates
- ✅ No reference to `budget.py` is left in shipped code, CI or documentation

## Status
```mermaid
graph TD
    remove_python_hook[Remove the Python hook]:::inprogress
    landing[Landing]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `remove_python_hook.md` | 📄 Leaf Task | 🔄 In Progress |
| `landing/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
