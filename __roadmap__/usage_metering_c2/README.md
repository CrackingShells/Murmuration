# Usage metering, release C2: final totals, `/lab-status`, one policy for all projects

## Context
Third of the usage-metering releases, second half. 0.6.0 (C1) stores the tokens of each request of a budgeted agent and derives costs from dated prices. `/lab-status` still has its own parser, prices and cache, and no session total comes from Claude Code's own final record. C2 ends both, adds a global policy file, and lets CI guard the boundary. Release D starts from the released C2.

## Reference Documents
- [R01 Architecture v1](../../__reports__/usage_metering/00-architecture_v1.md) — sections 5, 7, 8, 10.C; section 11 holds settled decisions
- [R03 Design and module map](../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract: sections 3 to 6, above all 4 (C2) and 8
- [R04 Knowledge transfer from release C1](../../__reports__/usage_metering/04-knowledge_transfer_v0.md) — what C1 leaves

## Goal
`/lab-status` shows final session totals where Claude Code recorded them and live counts elsewhere, each marked, all from `murmuration usage`. A global `~/.config/murmuration/policy.json` applies below the project's file. CI fails when code outside `metering/` names a host usage file or a price.

## Pre-conditions
- [x] The plan, its shape and the separate session are approved by Eliott (2027-01-01)
- [x] C1 is out as 0.6.0 and verified on GitHub (2027-01-01)

## Success Gates
- ⬜ `[run]` `cargo test --manifest-path core/rust/Cargo.toml`, `python3 -I scripts/golden_hooks.py --check`, `python3 -I scripts/vendor_core.py --check`, `python3 -I scripts/check_core_generic.py`, the `--selftest` of each changed Python script, `scripts/e2e_handoff.py` and `scripts/e2e_family.py` pass, the last two with `MURMURATION_EXE` set to the local build
- ⬜ `[behavioral]` `/lab-status` on a real project equals 0.6.0 or each difference is explained, for an ended, a resumed, a copied and an open session and one behind an endpoint without a price
- ⬜ `[behavioral]` `status` and the ledger show the same figures as 0.6.0
- ⬜ `[behavioral]` An update from 0.5.0 to the published 0.6.0, and from 0.6.0 to this branch, leaves budgets and the git guard on, the second on macOS and on Windows
- ⬜ `[run]` The budget hook is not slower than 0.6.0 by more than 20 % and more than 2 ms, on the main thread and on an agent; the times of `/lab-status`, first and later runs, are noted
- ⬜ `[behavioral]` The boundary check was seen failing on an injected violation in Rust and in Python
- ⬜ `[static]` Both reviews are closed; the hand-over note for release D and a pull request draft exist. Nothing is pushed

## Gotchas
- If the map in R03 is wrong, report the evidence and correct R03. Do not work around it.
- One parser, one price function, one place in Python that calls the binary (`ledger.query_usage`). A second one is a defect, even if it works.
- New logic goes to Rust; Python passes results on and lays them out. No dependencies. `core/python/cost_model/` is not touched.
- Unknown is never zero and never a guess. No fallback price.
- **Probe** and **confirm** checks run once; the result is noted in the leaf and the code is deleted, never committed. A **guard** stays: it names one future mistake and was seen failing on an injected bug.
- Edit `core/`, then `python3 -I scripts/vendor_core.py`. Binaries are built by CI, never committed by hand.
- Recorded golden scenarios are never rewritten. An intended change gets a new named scenario.
- Self-tests point `HOME` and `USERPROFILE` to an empty folder.
- Public files say "an institute gateway", without its name, address or models.
- Each leaf reports what it deleted and the lines added and removed. A new helper names the existing ones that could not serve, and why.

## Status
```mermaid
graph TD
    final_totals[Final totals and the sessions query]:::inprogress
    policy_layer[Global policy layer]:::inprogress
    reports[Lab status and boundary]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `final_totals.md` | 📄 Leaf Task | 🔄 In Progress |
| `policy_layer.md` | 📄 Leaf Task | 🔄 In Progress |
| `reports/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
