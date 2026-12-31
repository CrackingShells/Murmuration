# Proof and landing

## Context
Last level. Proves the release in live sessions and prepares the pull request, without pushing.

## Reference Documents
- [R01 Architecture v1](../../../../../../__reports__/usage_metering/00-architecture_v1.md) — the brief, section 10.C
- [R02 Knowledge transfer from release B](../../../../../../__reports__/usage_metering/02-knowledge_transfer_v0.md) — what release B leaves
- [R03 Design and module map](../../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract of this release

## Goal
Each condition of the campaign has evidence or is reported as open.

## Pre-conditions
- [x] Both reviews are closed
- [ ] Test packages for macOS and Windows are built from the reviewed tip

## Success Gates
- ⬜ `[static]` The evidence table in the leaf covers every campaign gate
- ⬜ `[static]` Nothing is pushed; push, pull request and merge each wait for Eliott

## Status
```mermaid
graph TD
    prove_live_and_land[Prove live, prepare the pull request]:::inprogress
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `prove_live_and_land.md` | 📄 Leaf Task | 🔄 In Progress |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
