# Attack counts and stored formats

**Goal**: Find an input for which counts, costs or stored state are wrong.
**Pre-conditions**:
- [x] All code leaves are integrated
- [x] The reviewer implemented none of them
**Success Gates**:
- ⬜ `[static]` Each attack below has a result
- ⬜ `[static]` Every finding is fixed or answered with a reason
**References**: [R03 §4, §5, §6](../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Attack and close
**Goal**: Find an input for which counts, costs or stored state are wrong.
**Implementation Logic**:
Probe, with constructed cases on a local build: double or missing requests; compactions, also unanswered ones; late lines; resumed against cold reads in any growth order; a transcript that is deleted or becomes shorter; 0.5.0 state, with either key list; the 0.5.0 binary put back while agents with a new state run, for new, running and continued agents, and the return to the newer binary (old and new state side by side, log lines of both); spend below zero; an unknown cost shown or summed as zero; start dates of prices; endpoint strings with user part, path or key.

Findings: pending.
**Deliverables**: this file, findings with evidence and outcome above
**Consistency Checks**: `! grep -q '^Findings: pending' __roadmap__/usage_metering_c1/budgets/readers/review/review_counting_and_state.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): close the review of counts and state`
