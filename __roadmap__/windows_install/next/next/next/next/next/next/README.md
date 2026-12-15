# Windows 0.3.3 fixes

## Context
Amendment A3 (`__reports__/windows_install/A3_windows_0_3_3_fixes.md`): the fixes for F1–F9 of the live Windows check of 0.3.2 (`__reports__/windows_install/live_windows_findings.md`; reminder `murmuration-win-0.3.3`). It follows `live_session` and closes the banner gate that leaf handed over. It ships as 0.3.3, cut by CI.

## Goal
Every Python self-test passes on Windows and CI runs them there; lab files are LF on every OS; `murmuration --version` names the release; a live Windows session with `python3` reachable runs unaided.

## Pre-conditions
- [x] `live_session` done (its banner gate moved here, to `next/next/next/live_dev_copy.md` Step 3)

## Success Gates
- ⬜ [run] F1: the Python scripts write LF on Windows, a typed `\r\n` round-trips, `check_text_io`'s newline rule covers every script, and labs pin their own files to LF in `.gitattributes`
- ⬜ [run] F2: `lab_init.py --selftest` passes on Windows through the colgrep seam
- ⬜ [static] F3: the decision is written (Python is needed for now; rows stay `python3`) in the A3 report and the findings report
- ⬜ [static] F4, F7: both READMEs' Requirements cover the silent async failure, `py.exe` with no Python, the restart, and binary hooks running once installed
- ⬜ [run] F5: CI stamps the next release's version into the binary; `release` fails closed on a mismatch
- ⬜ [run] F6: the budget note uses one separator, in `budget.py` and `budget.rs` alike
- ⬜ [run] F8: the Python fallback locks on Windows (4 concurrent hooks send one block), and the binary's lock is checked the same way and live with parallel subagents
- ⬜ [run] F9: cause recorded; `/lab-status` and the resume brief show `/` paths on Windows
- ⬜ [run] The Windows CI row runs the `user_words`, `lab_init`, `lab_status`, `budget`, `handback`, `resume_brief` and `build_manifest` self-tests
- ⬜ [behavioral] A live session on Windows with `python3` reachable, then the banner drops "known bug"

## Gotchas
- **Ownership.** Same-depth leaves own disjoint files; a self-test that imports a file another leaf is editing may fail mid-edit: report it, re-run, never fix it from the wrong leaf.
- **Hashed inputs.** `budget.py`, `budget.rs`, `main.rs`: the committed `bin/` no longer matches on this branch. That is expected; CI rebuilds on `main`. A dev copy needs its own manifest (`live_dev_copy`).
- **Fix-ups.** A verifier finding fixed after a step's commit is committed with `--fixup` and autosquashed in `push_release` Step 1; `fixup!` never reaches `main`.
- **`dirtree-rdm` on Windows.** The skill ships no Windows binary; build it with `CARGO_TARGET_DIR` on a short path (a long one fails with LNK1104).
- **Leaf grammar vs. the repo's vocabulary.** The skill's leaf grammar knows only the conventional commit types, so steps whose commit is `rdm`, `reports` or `merge` fail `dirtree-rdm validate` (as `release.md` and `release_lifecycle.md` already do). The repo's `.cz.toml` vocabulary wins; READMEs must still validate.

## Status
```mermaid
graph TD
    lab_files[Lab files: LF endings, .gitattributes, colgrep seam]:::planned
    lab_status_paths[Lab status and resume brief paths]:::planned
    budget_fixes[Budget note separator and Windows lock]:::planned
    version_stamp[Version stamped into the binary]:::planned
    next[Integration]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `lab_files.md` | 📄 Leaf Task | ⬜ Planned |
| `lab_status_paths.md` | 📄 Leaf Task | ⬜ Planned |
| `budget_fixes.md` | 📄 Leaf Task | ⬜ Planned |
| `version_stamp.md` | 📄 Leaf Task | ⬜ Planned |
| `next/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
