# Live Windows session

## Context
Added by A2: the live Windows check left `install` so 0.3.0 could ship tested on Windows in CI only. Runs after `release`, from the version on Nest, when a Windows machine is at hand.

## Goal
Murmuration observed working in a real Windows session.

## Pre-conditions
- [ ] `release` done

## Success Gates
- ⬜ `live_session.md` gates pass

## Status
```mermaid
graph TD
    live_session[Windows install and session from Nest]:::done
    next[Windows 0.3.3 fixes]:::inprogress
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `live_session.md` | 📄 Leaf Task | ✅ Done |
| `next/` | 📁 Directory | 🔄 In Progress |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|
| A2 | 2026-10-30 | `__reports__/windows_install/A2_lifecycle_and_live_split.md` | ["live_session.md"] | The live Windows gate leaves `install`; no Windows machine this week |
| A3 | 2026-12-15 | `__reports__/windows_install/A3_windows_0_3_3_fixes.md` | ["next/"] | The live Windows check found F1–F9; they ship as 0.3.3 and close `live_session`'s banner gate |

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
