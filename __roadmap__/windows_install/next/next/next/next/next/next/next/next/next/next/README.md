# Push and release

## Context
A3, level 5. Eliott pushes from a machine with GitHub credentials (this host has none, on purpose).

## Goal
0.3.3 released by CI and installed from Nest.

## Pre-conditions
- [x] `live_dev_copy` done

## Success Gates
- ⬜ `push_release.md` gates pass

## Status
```mermaid
graph TD
    push_release[Push, merge and release 0.3.3]:::done
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `push_release.md` | 📄 Leaf Task | ✅ Done |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
| `push_release.md` | `fix/windows-0-3-3`, `ci/release-log-sigpipe` | 423afe1 (PR #5 merge), c828864 (`build(bin)`), df8d3c1 (PR #6 merge, fix 912136e), c99f68c (`build(bin)`), 5367f10 (`chore(release): murmuration 0.3.3`) | PR #5 merged green on 5 targets; its push run 49722950917 failed in `release` at step 2 (exit 141: `git log | head -20` under `set -o pipefail`, 26 commits in range, SIGPIPE), nothing bumped or tagged. PR #6 (https://github.com/CrackingShells/Murmuration/pull/6) changed it to `git log -20`; push run 49727505422 (https://github.com/CrackingShells/Murmuration/actions/runs/49727505422) then cut the release commit 5367f10, annotated tag `v0.3.3` and the Release https://github.com/CrackingShells/Murmuration/releases/tag/v0.3.3. Nest check on bic-msi: plugin updated 0.3.2 to 0.3.3 in `mm_live`, data `murmuration.exe --version` prints `murmuration 0.3.3` |
