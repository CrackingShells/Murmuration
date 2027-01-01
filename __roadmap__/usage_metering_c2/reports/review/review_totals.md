# Attack the totals

**Goal**: An independent count finds the sessions where the new figures are wrong.
**Pre-conditions**:
- [ ] `lab_status_and_boundary` is merged
**Success Gates**:
- ⬜ `[behavioral]` Final and live totals equal an independent count, or each difference is explained
- ⬜ `[static]` Every finding is fixed or answered with evidence
**References**: [R03 §5, §8](../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Count independently and attack
**Goal**: Errors are found by someone who does not trust the code.
**Implementation Logic**:
Write a counter from the host's files alone, without reading `metering/` first. Then attack: final against live, sessions copied or forked, resumed (also under another endpoint), open, with requests after the last final record, unknown shown as zero, records in another worktree's store, no store, a store read by 0.6.0. The counter is not committed.

Result 1: pending
**Deliverables**: this file
**Consistency Checks**: `! grep -q '^Result 1: pending' __roadmap__/usage_metering_c2/reports/review/review_totals.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c2): record the review of the totals`
