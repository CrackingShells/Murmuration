# Verification

## Context
A3, level 3. A fresh verifier reviews the finished diff (code, workflow, docs) before anything runs live.

## Goal
Every F-line's "Done when" confirmed against the code by an agent that did not write it.

## Pre-conditions
- [ ] Level 2 done

## Success Gates
- ⬜ `verify.md` gates pass

## Status
```mermaid
graph TD
    verify[Verify the 0.3.3 diff]:::inprogress
    next[Live check]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `verify.md` | 📄 Leaf Task | 🔄 In Progress |
| `next/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
