# Live check

## Context
A3, level 4. The one live check before the push, on a local dev copy built from this branch.

## Goal
Murmuration seen working live on Windows with `python3` reachable, and the banner's "known bug" dropped.

## Pre-conditions
- [x] `verify` done

## Success Gates
- ✅ `live_dev_copy.md` gates pass

## Status
```mermaid
graph TD
    live_dev_copy[Live session on a local dev copy]:::done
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
| `live_dev_copy.md` | 📄 Leaf Task | ✅ Done |
| `next/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
| `live_dev_copy.md` | `fix/windows-0-3-3` | e02fac2, 92162b9 (report), 1a570e4 (banner) | Headless `claude -p` in a dev lab, CLI 2.1.347, sonnet-5-5, USD 0.75 in all. Hook medians: binary PostToolBatch 50 ms, SubagentStart 64 ms; Python UserPromptSubmit 128 ms, resume 252 ms; startup install 1.4 s. A `claude -p` that inherits an app session's environment records `entrypoint: claude-desktop`, and user_words drops its prompts as another session's, as designed; the run cleared `CLAUDE*`. An explorer's own script output was CRLF; the lab's `.gitattributes` stores it LF |
