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
    verify[Verify the 0.3.3 diff]:::done
    next[Live check]:::inprogress
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `verify.md` | 📄 Leaf Task | ✅ Done |
| `next/` | 📁 Directory | 🔄 In Progress |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
| `verify.md` | `fix/windows-0-3-3` | fixes squashed into bb08705, 47bd6f4, bb73d7e, ac5c51b, 484bf16, cc1ae02 | Verifier: F1, F2, F5, F6, F8, F9 reproduce as fixed; 8 findings, 6 fixed, 2 declined. Rust reviewer: no bug; 2 nits fixed; 4 old clippy errors declined |
