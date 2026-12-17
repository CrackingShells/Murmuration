# End-to-end verification and pilot

## Context
Level 4 of murmuration_family. Depends on L3: both plugins at their final names and behaviour. Produces the end-to-end verification of the family; its `next/` holds the Candler pilot.

## Goal
Every end-to-end check of the plan passes on the integrated branch, with results on record.

## Pre-conditions
- [ ] All L3 leaves merged and their gates re-run on `feat/murmuration-family`

## Success Gates
- ✅ family_verification's gates pass and `04-verification_v0.md` is committed
- ✅ The tree after verification holds no scratch repository, config directory or build directory

## Gotchas
- Install checks use a temporary `CLAUDE_CONFIG_DIR`, never the user's own configuration.
- Deviation (coordinator, 2026-12-17): the `check_plugin.py` half of the install gate cannot pass as worded. The family launches hooks with `python3` or the data-folder binary rather than `uv run`, and uses Claude Code's `PostToolBatch`, on purpose; the four flagged classes are recorded in `04-verification_v0.md`, and the loader install half passes. No live model session was run: gates 2-4 use scripted hook payloads.

## Status
```mermaid
graph TD
    next[Candler pilot]:::planned
    family_verification[Family verification]:::inprogress
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `next/` | 📁 Directory | ⬜ Planned |
| `family_verification.md` | 📄 Leaf Task | 🔄 In Progress |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
