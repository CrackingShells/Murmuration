# Land and close

**Goal**: The release is out, its test suite holds only guards, and release C can start.
**Pre-conditions**:
- [x] `remove_python_hook` is done
- [x] Eliott has agreed to the push and the pull request
**Success Gates**:
- ✅ Live sessions on macOS and Windows show the start note, a budget note and a stop; one without a usable binary runs and shows the message
- ✅ A last fit review of the whole diff, by an agent that wrote none of it, finds no duplicate or leftover
- ✅ Each recorded budget scenario that stays names its behaviour and the bug it was seen failing on; the `binary` halves are byte-identical, except `notes_ceiling_halt`, recorded again with its calls in another order: same notes, blocks and stops
- ✅ CI is green on the final commit, Eliott has agreed to the merge, and the release exists: v0.5.0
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

## Update inside a running session

Run on macOS with Claude Code 2.1.316: 0.4.5 of both plugins installed through a git marketplace, the update to this branch while a session runs, then an agent dispatch, `git push` from the agent and `git stash` over changes. A local stand-in answered for the model.

| State of the session | Before the fix | After the fix |
|:--|:--|:--|
| Updated on disk, not reloaded | Budgets and git guard work: the session keeps the 0.4.5 rows and `murmuration.exe` | Same |
| After `/reload-plugins` | Every row that runs the binary fails (`ENOENT`, not blocking): no budget, no git guard, until the next session start | The next prompt installs the binary; budgets and git guard work, no hook error |
| After `/reload-plugins`, binary refused | Not run | The next prompt says once that budgets are off and why; the git guard works through the launcher |

Fix: a UserPromptSubmit row runs `install_binary.py --if-missing` (about 30 ms when there is nothing to do). Left open: agents already running in the background have no budget and no git guard from the reload until the next prompt. Not run on Windows. For release C: only the first install under this name is covered. After a later update and `/reload-plugins`, the earlier version's binary stays until the next session start, so a hook row that needs a newer binary must not rely on it.
