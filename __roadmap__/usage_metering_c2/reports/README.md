# Lab status and boundary

## Context
Needs both leaves above: the sessions query and the policy layer. Removes the old reader, then closes the boundary that removal makes possible.

## Goal
One reader of Claude Code's files is left, and CI keeps it so.

## Pre-conditions
- [ ] `final_totals` and `policy_layer` are merged and the level is reviewed as a whole

## Success Gates
- ✅ `[static]` `lab_status.py` holds no parser, price or cache
- ⬜ `[behavioral]` The boundary check fails on an injected violation in Rust and in Python, and runs in CI (seen failing in both; it is in the workflow, which first runs with the pull request)

## Status
```mermaid
graph TD
    lab_status_and_boundary[Lab status on the query and the boundary check]:::done
    review[Reviews]:::done
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `lab_status_and_boundary.md` | 📄 Leaf Task | ✅ Done |
| `review/` | 📁 Directory | ✅ Done |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
