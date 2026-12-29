# Usage metering, release A: correct prices

## Context
First of the four usage-metering releases. Agents on models without a price are charged as Opus 5.5; release B starts from the prices and the CI check added here.

## Reference Documents
- [R01 Architecture v1](../../__reports__/usage_metering/00-architecture_v1.md) — section 10.A is the brief, section 11 the settled decisions

## Goal
Opus 5.6, Sonnet 5.6 and Fable 5.2 are charged at their list price, and CI replays the recorded hook scenarios.

## Pre-conditions
- [x] The recorded scenarios pass on 1842375 before any edit

## Success Gates
- ✅ The gates of `correct_prices.md` pass, except the live one, left to release C
- ✅ CI has cut the release after the merge (v0.4.5), and its binaries print the new version

## Status
```mermaid
graph TD
    correct_prices[Correct prices]:::done
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `correct_prices.md` | 📄 Leaf Task | ✅ Done |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
