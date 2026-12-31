# Prove live, prepare the pull request

**Goal**: Show each promised behaviour in the real host and hand over a branch that can be reviewed and pushed.
**Pre-conditions**:
- [x] No review finding is open
- [x] The timing method of `token_records` step 2 is written down
**Success Gates**:
- ⬜ `[static]` Each step below has its result noted, and a gate is marked as met only once it has happened
- ⬜ `[static]` Worktrees, Cargo targets, test packages and scratch data of this campaign are removed, also on the Windows host
**References**: [R03 §6](../../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Run all automated checks
**Goal**: The tip passes everything CI would run and what it does not.
**Implementation Logic**:
Confirm (existing): cargo tests, goldens, vendor check, the self-test of each changed Python script, both e2e scripts with `MURMURATION_EXE` on the local build, and commitizen on `origin/main..HEAD`.

Result 1: done on macOS, on `9124330`; the merge `0e0fecd` has the same tree outside the roadmap. All exit 0: 18 cargo tests, release build, goldens, vendor check, self-tests of `ledger.py`, `mcp_server.py` and `install_binary.py` in both plugins and of `lab_status.py`, `e2e_handoff.py`, `e2e_family.py` with the local build, commitizen on `origin/main..HEAD`. `core/python/` without `install_binary.py` has 9536 lines, below the 9677 it started from. Clippy, which CI does not run, reports five errors, all already on `origin/main`. Not run: CI itself, and the suite on Windows and Linux.
**Deliverables**: this file, results above
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the full automated checks`

## Step 2: Compare a live session with an independent count
**Goal**: Counts and unknown prices are right in the real host.
**Implementation Logic**:
Confirm, development copy of the plugin, small session in a scratch lab: nested agents and one compaction. A one-off script that shares no code with the hook counts transcripts and compaction log; both read the same finished files, so the match is exact. The accepted 1 % applies only to Claude Code's own totals. A model without a price shows tokens and "cost unknown" in budget note, status and ledger.

Result 2: pending.
**Deliverables**: this file, results above
**Consistency Checks**: `! grep -q '^Result 2: pending' __roadmap__/usage_metering_c1/budgets/readers/review/land/prove_live_and_land.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the live count`

## Step 3: Carry a 0.5.0 agent and session over
**Goal**: The update is safe for work in progress.
**Implementation Logic**:
Confirm, macOS and Windows: an agent started under 0.5.0 keeps limits, raises and spend after the update; budgets and git guard stay on in the running session.

The update takes the path users take. `installer_update` step 3 replaced the package in place; `claude plugin update` puts the new version in a new folder, so a running session may call the hooks of the old one until `/reload-plugins`, with 0.5.0's own hook rows. In a temporary Claude configuration folder (the user's installed plugins stay untouched), install 0.5.0 from a local marketplace, start a session with a budgeted agent, then run the real update command to a C1 package. Check budgets and git guard at three moments: after the update and before `/reload-plugins`; after it; and with a second session still on the old folder while the first uses the new one, prompts of both in turn. Note which version is installed after each. A step that cannot be done headless is named in the result and stays open.

Result 3: pending.
**Deliverables**: this file, results per system above
**Consistency Checks**: `! grep -q '^Result 3: pending' __roadmap__/usage_metering_c1/budgets/readers/review/land/prove_live_and_land.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the update from 0.5.0 with a running agent`

## Step 4: Time the hook again
**Goal**: The hook is not noticeably slower.
**Implementation Logic**:
Confirm: same transcript and method as the baseline, cold and resumed. Fails if a median is above 0.5.0 by more than 20 % and more than 2 ms.

Result 4: pending.
**Deliverables**: this file, table of times before and after above
**Consistency Checks**: `! grep -q '^Result 4: pending' __roadmap__/usage_metering_c1/budgets/readers/review/land/prove_live_and_land.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the hook times of C1`

## Step 5: Write the hand-over
**Goal**: C2, release D and Eliott can start from what is written.
**Implementation Logic**:
Pull request title and body (draft), and a knowledge-transfer note with: where the map was left and why, Python layers that remain and what blocks each, limits, open points for C2.
**Deliverables**: `__reports__/usage_metering/04-knowledge_transfer_v0.md`; draft pull request text in the shared notes folder
**Consistency Checks**: `test -f __reports__/usage_metering/04-knowledge_transfer_v0.md` (expected: PASS)
**Commit**: `reports(usage_metering): hand release C1 over`
