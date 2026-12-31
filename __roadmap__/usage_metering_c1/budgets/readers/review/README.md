# Reviews

## Context
Two reviewers who implemented nothing read the whole integrated branch. Findings go back to the implementer who wrote the code.

## Reference Documents
- [R01 Architecture v1](../../../../../__reports__/usage_metering/00-architecture_v1.md) — the brief, section 10.C
- [R02 Knowledge transfer from release B](../../../../../__reports__/usage_metering/02-knowledge_transfer_v0.md) — what release B leaves
- [R03 Design and module map](../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract of this release

## Goal
No open finding on counts, stored formats, duplication or hook work.

## Pre-conditions
- [x] All code leaves are done and integrated, and the automated checks of the campaign pass on that tip

## Success Gates
- ⬜ `[static]` Every finding is fixed or answered with a reason, in the leaf
- ⬜ `[run]` The automated checks pass again after the fixes

## Gotchas
- Attack cases are probes: run once, noted, deleted. A real defect strengthens one of G1 to G8; it adds no new test by default.

## Status
```mermaid
graph TD
    review_counting_and_state[Attack counts and stored formats]:::inprogress
    review_reuse_and_cost[Attack duplication, leftovers and hook work]:::inprogress
    land[Proof and landing]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `review_counting_and_state.md` | 📄 Leaf Task | 🔄 In Progress |
| `review_reuse_and_cost.md` | 📄 Leaf Task | 🔄 In Progress |
| `land/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
