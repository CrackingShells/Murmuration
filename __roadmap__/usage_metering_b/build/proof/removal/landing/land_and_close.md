# Land and close

**Goal**: The release is out, its test suite holds only guards, and release C can start.
**Pre-conditions**:
- [ ] `remove_python_hook` is done
- [ ] Eliott has agreed to the push and the pull request
**Success Gates**:
- ⬜ Live sessions on macOS and Windows show the start note, a budget note and a stop; one without a usable binary runs and shows the message
- ⬜ A last fit review of the whole diff, by an agent that wrote none of it, finds no duplicate or leftover
- ⬜ Each recorded budget scenario that stays names its behaviour and the bug it was seen failing on; the `binary` halves are byte-identical
- ⬜ CI is green on the final commit, Eliott has agreed to the merge, and the release exists
**References**: [R01 §8](../../../../../../__reports__/usage_metering/00-architecture_v1.md) — what stays after release B

## Step 1: Review the recorded budget scenarios
**Goal**: No scenario stays that only confirms this work.
**Implementation Logic**:
After CI is green. Read each expected output against the design. Merge overlaps, remove the rest and the unused `python` halves, list the removals in the pull request.
**Deliverables**: `scripts/golden_hooks.py`, `core/tests/golden/budget.json`, `core/tests/golden/profile_states.json`, `core/tests/golden/handoff.json`
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `test(golden): keep the budget scenarios that catch a future mistake`

## Step 2: Hand over to release C
**Goal**: Release C starts with what this one learned.
**Implementation Logic**:
What differed from the brief, the probe's answer, the replay totals, what release C must change first.
**Deliverables**: `__reports__/usage_metering/02-knowledge_transfer_v0.md`, `__reports__/usage_metering/README.md`
**Consistency Checks**: `test -f __reports__/usage_metering/02-knowledge_transfer_v0.md` (expected: PASS)
**Commit**: `reports(usage_metering): hand release B over to release C`
