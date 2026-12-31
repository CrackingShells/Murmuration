# Attack duplication, leftovers and hook work

**Goal**: Find code that should not exist or should not run on each hook call.
**Pre-conditions**:
- [x] All code leaves are integrated
- [x] The reviewer implemented none of them
**Success Gates**:
- ✅ `[static]` Each attack below has a result
- ✅ `[static]` Every finding is fixed or answered with a reason
**References**: [R03 §4, §5, §6](../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Attack and close
**Goal**: Find code that should not exist or should not run on each hook call.
**Implementation Logic**:
Read the whole diff against `origin/main`: duplicate helpers and a second parser, price function or caller of the binary; leftovers of failed attempts; unused code; committed probe or confirm code; logic left in both Python and Rust; files read, parsed or written on each hook call without need; comments and docs that describe the old behaviour.

Findings (whole diff of `core/`, `scripts/` and `.github/` read on `ffcf7d1`). No leftover of a failed attempt and no committed probe or confirm code was found; each lasting test names a mistake of its own.

| Finding | Outcome |
|:--|:--|
| 1. A second pricing and summing path, `figures_of`, beside `Sum::request` | Fixed `4613dcc`: `Sum::request` stays; requests are priced only when a spend is asked |
| 2. The recorded cost, which nothing reads, doubled each price lookup | Fixed `991099f`: gone from spend, state and log. Records hold both output counts |
| 3. The checksum of the rows was computed twice per call | Fixed `4364e7d` |
| 4. Each finished compaction call was formatted again on every call | Fixed `3a7f91b`. The calls in the resume point still grow with their number (about 1 ms per 100): left, agents compact a few times |
| 5. Small duplicates | Fixed `70f2a5a` for the JSON helpers and `0cd45f4` for the lock. Left: two two-line checks whose helper would be longer |
| 6. Stale or unreadable comments | Fixed `074d12f` |
| 7. Record layout and file helpers known outside `metering/` | Left: release D defines that interface. Named in the hand-over |
| Above 5000 agents the query listed the oldest | Fixed `3befecd`: the latest |

Judged rightly separate: `kept_requests` and `rebuild`; `read_registry` and `registry.rs`; `read_states` and `load_state`; the three number readers; the two `host_of`. Hook time over all fixes, three pairs of 60 on a loaded machine: no measurable change.
**Deliverables**: this file, findings with evidence and outcome above
**Consistency Checks**: `! grep -q '^Findings: pending' __roadmap__/usage_metering_c1/budgets/readers/review/review_reuse_and_cost.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): close the review of reuse and hook work`
