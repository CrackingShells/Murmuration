# Integration

## Context
A3, level 2. Runs after the four fix leaves: the newline rule needs every script fixed first, the CI leaf needs `MURMURATION_EXE` and `--version` from them, and the docs describe what they built.

## Goal
CI checks what the fix leaves built, and the docs say it.

## Pre-conditions
- [ ] `lab_files`, `lab_status_paths`, `budget_fixes`, `version_stamp` done

## Success Gates
- ⬜ `text_io_rule.md`, `ci_workflow.md`, `docs.md` gates pass

## Status
```mermaid
graph TD
    text_io_rule[Newline rule on every script]:::planned
    ci_workflow[CI: version lockstep and Windows self-tests]:::planned
    docs[Requirements and versioning docs]:::planned
    next[Verification]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `text_io_rule.md` | 📄 Leaf Task | ⬜ Planned |
| `ci_workflow.md` | 📄 Leaf Task | ⬜ Planned |
| `docs.md` | 📄 Leaf Task | ⬜ Planned |
| `next/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
