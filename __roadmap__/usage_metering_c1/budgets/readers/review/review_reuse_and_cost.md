# Attack duplication, leftovers and hook work

**Goal**: Find code that should not exist or should not run on each hook call.
**Pre-conditions**:
- [ ] All code leaves are integrated
- [ ] The reviewer implemented none of them
**Success Gates**:
- ⬜ `[static]` Each attack below has a result
- ⬜ `[static]` Every finding is fixed or answered with a reason
**References**: [R03 §4, §5, §6](../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Attack and close
**Goal**: Find code that should not exist or should not run on each hook call.
**Implementation Logic**:
Read the whole diff against `origin/main`: duplicate helpers and a second parser, price function or caller of the binary; leftovers of failed attempts; unused code; committed probe or confirm code; logic left in both Python and Rust; files read, parsed or written on each hook call without need; comments and docs that describe the old behaviour.

Findings: pending.
**Deliverables**: this file, findings with evidence and outcome above
**Consistency Checks**: `! grep -q '^Findings: pending' __roadmap__/usage_metering_c1/budgets/readers/review/review_reuse_and_cost.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): close the review of reuse and hook work`
