# Prove live, prepare the pull request

**Goal**: Show each promised behaviour in the real host and hand over a branch that can be reviewed and pushed.
**Pre-conditions**:
- [x] No review finding is open
- [x] The timing method of `token_records` step 2 is written down
**Success Gates**:
- ✅ `[static]` Each step below has its result noted, and a gate is marked as met only once it has happened
- ✅ `[static]` Worktrees, Cargo targets, test packages and scratch data of this campaign are removed, also on the Windows host
**References**: [R03 §6](../../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Run all automated checks
**Goal**: The tip passes everything CI would run and what it does not.
**Implementation Logic**:
Confirm (existing): cargo tests, goldens, vendor check, the self-test of each changed Python script, both e2e scripts with `MURMURATION_EXE` on the local build, and commitizen on `origin/main..HEAD`.

Result 1: done on macOS, on `9124330`; the merge `0e0fecd` has the same tree outside the roadmap. All exit 0: 18 cargo tests, release build, goldens, vendor check, self-tests of `ledger.py`, `mcp_server.py` and `install_binary.py` in both plugins and of `lab_status.py`, `e2e_handoff.py`, `e2e_family.py` with the local build, commitizen on `origin/main..HEAD`. `core/python/` without `install_binary.py` has 9536 lines, below the 9677 it started from. Clippy, which CI does not run, reports five errors, all already on `origin/main`. Run again on `8a5e207`, the tip with the `parent` fix, the notes and the hand-over: all pass, 9536 lines. Not run: CI itself, and the suite on Windows and Linux.
**Deliverables**: this file, results above
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the full automated checks`

## Step 2: Compare a live session with an independent count
**Goal**: Counts and unknown prices are right in the real host.
**Implementation Logic**:
Confirm, development copy of the plugin, small session in a scratch lab: nested agents and one compaction. A one-off script that shares no code with the hook counts transcripts and compaction log; both read the same finished files, so the match is exact. The accepted 1 % applies only to Claude Code's own totals. A model without a price shows tokens and "cost unknown" in budget note, status and ledger.

Result 2: done on macOS, all agents on Haiku, with the binary of `0e0fecd`; one defect found, fixed in `ceb5e19` and confirmed live with that build. One agent of each session was continued, one was nested and compacted four times.

| Session | Agent | Requests, own count and query | USD, own count and query |
|:--|:--|:--|:--|
| 2.1.316 | reader, continued | 4, 4 | 0.003204, 0.003229 |
| | lead | 3, 3 | 0.004046, 0.004094 |
| | nested | 15, 15 | 0.029200, 0.029261 |
| 2.1.358 | reader, continued | 5, 5 | 0.003965, 0.004076 |
| | lead | 3, 3 | 0.004149, 0.004209 |
| | nested, with its 4 compaction calls | 19, 19 | 0.040368, 0.040477 |

- Input and cache tokens agree exactly, request by request. The whole difference is the output estimate, which the design charges where it is above the recorded count. The query gives the same read-only, writing, read-only again and with the transcripts gone.
- Claude Code's total on 2.1.358: 0.054129; own count of all threads the same; query plus main thread 0.054408 (+0.5 %). On 2.1.316 the own count is 19.5 % below the total: that host writes no compaction log. Hosts before 2.1.345 practically never do (local transcripts), which is now a stated limit.
- Three budget notes in the 2.1.358 session lacked exactly the newest request (about USD 0.002). It fits the late transcript write; the cause was not proven.
- Unknown price (Haiku 4.5, not in the shipped table, no gateway): notes read `Spent 28619 tokens, cost unknown, of USD 0.01; 0.7 of 1 min (75%)`. `harness.jsonl`, `usage` and `status` give null for the USD with the tokens beside it. The ledger close gives `actual_usd` null and "not wholly known: no verdict and no drift notice". The time limit stopped an agent at 200 % after one long call; the stop after a row of short calls was not seen, agents handed back before.
- Defect: the record file's first line kept `parent` null, because the host writes `.meta.json` after the hook's first call. Fixed: completed at the first read of the transcript, 2 to 3 s later in the live run. Guard G1 extended, seen failing without the fix.
- Agents below `subagents/workflows/` name their transcript only at the stop. Counted correctly then; now a stated limit, as in 0.5.0.
- Not shown: a compaction of the main thread, which C1 does not count for an agent; this step on Windows.
**Deliverables**: this file, results above
**Consistency Checks**: `! grep -q '^Result 2: pending' __roadmap__/usage_metering_c1/budgets/readers/review/land/prove_live_and_land.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the live count`

## Step 3: Carry a 0.5.0 agent and session over
**Goal**: The update is safe for work in progress.
**Implementation Logic**:
Confirm, macOS and Windows: an agent started under 0.5.0 keeps limits, raises and spend after the update; budgets and git guard stay on in the running session.

The update takes the path users take. `installer_update` step 3 replaced the package in place; `claude plugin update` puts the new version in a new folder, so a running session may call the hooks of the old one until `/reload-plugins`, with 0.5.0's own hook rows. In a temporary Claude configuration folder (the user's installed plugins stay untouched), install 0.5.0 from a local marketplace, start a session with a budgeted agent, then run the real update command to a C1 package. Check budgets and git guard at three moments: after the update and before `/reload-plugins`; after it; and with a second session still on the old folder while the first uses the new one, prompts of both in turn. Note which version is installed after each. A step that cannot be done headless is named in the result and stays open.

Result 3: done on macOS (2.1.316) and Windows (2.1.347), no defect. Real `claude plugin update` from 0.5.0 to the binary of `0e0fecd` packaged as 0.5.99 (before the later `parent` fix), from a local marketplace into a new folder, headless, haiku. An own plugin cache folder with local scope stood in for the temporary configuration folder, which would have had no sign-in; checksums show the user's plugins and settings unchanged.

| Moment | Installed binary | Hooks from | Budgets, git guard |
|:--|:--|:--|:--|
| Updated, before `/reload-plugins` | 0.5.0 | old folder | on, on |
| Reloaded | 0.5.0 until the next prompt, then 0.5.99 | new folder | on, on |
| Second session on the old folder, prompts in turn | 0.5.99 | each its own | on, on (Windows: the agent skipped the forbidden command in the new session) |
| Old session starts again (`/compact`) | 0.5.0 put back | old folder | on, on |
| Next prompt of the new session | 0.5.99 again | new folder | on |

- The agent started under 0.5.0 (USD 0.30, 30 min, raised to 0.50 and 40) keeps limits, raise and spend: macOS 0.002154 before the update, 0.002501 resumed under C1, 0.002836 after 0.5.0 was put back and C1 returned; Windows 0.002312, 0.002683, 0.003057. The old state file stays byte-identical.
- No session showed an error or warning. `usage` and `status` list all 12 agents once; the five that ran under 0.5.0 have a cost and no tokens, as designed.
- Three small macOS agents were not stopped. Each made a single request, under both binaries; it fits the late transcript line of 2.1.316.
- Limit: after `/reload-plugins` the running session keeps the MCP server of 0.5.0. Its `status` shows agents started under C1 without role and limits until a new session starts.
- Open: the interactive `/plugin` screen, the update at start-up, the real GitHub source, how messages look on screen; the carried agent was not resumed while 0.5.0 was back.
**Deliverables**: this file, results per system above
**Consistency Checks**: `! grep -q '^Result 3: pending' __roadmap__/usage_metering_c1/budgets/readers/review/land/prove_live_and_land.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the update from 0.5.0 with a running agent`

## Step 4: Time the hook again
**Goal**: The hook is not noticeably slower.
**Implementation Logic**:
Confirm: same transcript and method as the baseline, cold and resumed. Fails if a median is above 0.5.0 by more than 20 % and more than 2 ms.

Result 4: within the gate. Method of `token_records` step 2, 0.5.0 and the build of `ceb5e19` in turn, 40 runs each per pass, 8 passes (the last 4 with the new build first), load 4.6 to 7.0. Medians in ms:

| Pass | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | Median |
|:--|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| resumed, 0.5.0 | 16.2 | 16.3 | 17.2 | 11.8 | 16.2 | 17.2 | 16.0 | 16.1 | 16.2 |
| resumed, C1 | 16.6 | 16.9 | 17.6 | 16.4 | 14.2 | 16.3 | 17.9 | 16.7 | 16.7 |
| cold, 0.5.0 | 95.9 | 95.9 | 91.0 | 96.3 | 96.4 | 90.9 | 95.9 | 95.8 | 95.9 |
| cold, C1 | 108.6 | 107.6 | 102.9 | 108.8 | 107.7 | 108.4 | 102.7 | 107.9 | 107.8 |

Resumed +3 %, cold +12 %. Pass 4 alone is above the gate for resumed calls (+4.6 ms); in it the bare start of the process differed by 3.0 ms, and pass 5 shows C1 faster by 2.0 ms. The last four passes were added because of it. A cold read happens once per agent, or after a lost resume point.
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
