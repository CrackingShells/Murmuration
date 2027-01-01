# Prove live and close

**Goal**: Every check of the release has a stated result, and the branch is ready for a pull request.
**Pre-conditions**:
- [ ] Both reviews are closed
**Success Gates**:
- ⬜ `[run]` All automated checks of the campaign README pass on the branch's tip
- ⬜ `[behavioral]` The live checks below have a result, or are named as not done
- ⬜ `[static]` The hand-over note for release D is in the index; the pull request draft is in the shared notes folder
**References**: [R03 §6](../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract; [R04](../../../../../__reports__/usage_metering/04-knowledge_transfer_v0.md) — how C1 tested live

## Step 1: Update a running session
**Goal**: Budgets and git guard survive the update a user will make.
**Implementation Logic**:
From 0.5.0 to the published 0.6.0, from the real GitHub source, in an isolated configuration. This part runs early, beside the first level. Then from 0.6.0 to this branch, on macOS and on Windows. Remove packages and scratch data afterwards.

Result 1: pending
**Deliverables**: this file
**Consistency Checks**: `! grep -q '^Result 1: pending' __roadmap__/usage_metering_c2/reports/review/land/land_and_close.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c2): record the live updates`

## Step 2: Compare the figures
**Goal**: The new figures are known to be right, or their distance is known.
**Implementation Logic**:
- Live counts against final totals, once. Sessions whose total starts more than an hour before their transcript are left out of averages and counted. Reference: 1.8 % of USD missing over 134 sessions, median 0.6 %.
- `/lab-status` on a real project against 0.6.0, every difference explained: an ended, a resumed, a copied, an open session, one behind an endpoint without a price.
- `status` and the ledger against 0.6.0: equal.
- Compaction of a main thread, if a session can be made to compact.

Result 2: pending
**Deliverables**: this file
**Consistency Checks**: `! grep -q '^Result 2: pending' __roadmap__/usage_metering_c2/reports/review/land/land_and_close.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c2): record the comparison of the figures`

## Step 3: Time it
**Goal**: The release does not slow every tool call.
**Implementation Logic**:
Budget hook on the main thread and on an agent, old and new in turn, several passes, medians. `/lab-status`: first run and later runs, against 0.6.0.

Result 3: pending
**Deliverables**: this file
**Consistency Checks**: `! grep -q '^Result 3: pending' __roadmap__/usage_metering_c2/reports/review/land/land_and_close.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c2): record the times of C2`

## Step 4: Close
**Goal**: Release D and the reader of the pull request find what they need.
**Implementation Logic**:
The hand-over note for release D, the index and R03 where it was wrong. The pull request draft tells users about the sessions that now show an unknown cost. No push.

Result 4: pending
**Deliverables**: `__reports__/usage_metering/`, the draft in the shared notes folder
**Consistency Checks**: `uvx --from commitizen==4.19.2 cz check --rev-range origin/main..HEAD` (expected: PASS)
**Commit**: `reports(usage_metering): hand over to release D`
