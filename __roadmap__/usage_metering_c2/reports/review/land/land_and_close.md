# Prove live and close

**Goal**: Every check of the release has a stated result, and the branch is ready for a pull request.
**Pre-conditions**:
- [x] Both reviews are closed
**Success Gates**:
- ✅ `[run]` All automated checks of the campaign README pass on the branch's tip
- ✅ `[behavioral]` The live checks below have a result, or are named as not done
- ✅ `[static]` The hand-over note for release D is in the index; the pull request draft is in the shared notes folder
**References**: [R03 §6](../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract; [R04](../../../../../__reports__/usage_metering/04-knowledge_transfer_v0.md) — how C1 tested live

## Step 1: Update a running session
**Goal**: Budgets and git guard survive the update a user will make.
**Implementation Logic**:
From 0.5.0 to the published 0.6.0, from the real GitHub source, in an isolated configuration. This part runs early, beside the first level. Then from 0.6.0 to this branch, on macOS and on Windows. Remove packages and scratch data afterwards.

Result 1, 0.5.0 to the published 0.6.0: done on macOS, 2027-01-01 (Claude Code 2.1.316, headless, haiku, one long session with both plugins, own plugin cache folder and local scope). No defect seen.
- Source: this repository on GitHub, through a marketplace of the test's own, because the public one pins no version and so can only install the latest. Its entries named the tag `v0.5.0`; removing that stands in for publishing the release. `claude plugin marketplace update` and `claude plugin update` then fetched 0.6.0 at `5beb988`.
- The git guard refused, and the time limit stopped agents, before the update, after it without a reload, and after the reload. The binary was 0.5.0 until the first prompt after `/reload-plugins`, then 0.6.0. No message at any prompt.
- An agent started under 0.5.0 and continued under 0.6.0 kept its limits and its spend; an independent count of its transcript gives the same input and cache tokens.
- Not tested: the public marketplace, the `/plugin` screen, a second or restarted session, a stop by USD, a raise, Windows.

Result 1, 0.6.0 to this branch: done on macOS (Claude Code 2.1.316) and Windows (2.1.347), 2027-01-01, headless, haiku, both plugins, own plugin cache folder and local scope. No defect seen. 0.6.0 came from GitHub at tag `v0.6.0`; the branch is not pushed, so its side was a local package of `2f6fc52`, versioned 0.6.99, with a binary built from it on each system.

| Check | macOS | Windows |
|:--|:--|:--|
| Budgets and git guard before the update, after it without a reload, after `/reload-plugins` | on | on |
| Binary, by checksum | 0.6.0 until the first prompt after the reload, then new | the same |
| Second session on the old folder, prompts in turn | budgets on in both; the old binary did not come back | not tested |
| Agent started under 0.6.0 and continued | keeps limits and spend; input and cache tokens equal an independent count | the same, with a raise |
| Endpoint of the main thread | one line per session and store; later batches add none | the same |
| Global policy below the project's, `policy_show` names the file | yes, by direct calls with an isolated home | the same |
| `/lab-status` lists the session and its basis | yes | yes |
| `cargo test` | 21 passed | 21 passed |

- User settings and plugin lists are unchanged by checksum. `~/.claude.json` gained use counters: `skillUsage` for the lab-status skill on macOS, two `pluginUsage` keys of the test marketplace on Windows. They were left there.
- On Windows `murmuration usage --folder`, called by hand, finds no session when the path is spelled otherwise than Claude Code spelled it (lower-case drive, 8.3 short name, trailing backslash). `/lab-status` passes real paths and found the session in the three spellings tried.
- Not tested: the public marketplace, a GitHub source for the new version, the `/plugin` screen, a restarted session, a stop by USD, the global policy inside a live session.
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
  Needs Claude Code 2.1.345 or later, as older ones practically never write the log; `claude` on PATH is 2.1.316. The desktop app's 2.1.358 starts headless, but with an empty `CLAUDE_CONFIG_DIR` it answers "Not logged in" (tried on 2027-01-01; `~/.claude.json`, settings and plugin lists unchanged). Without a sign-in made for that folder, the test counts as not done.

Result 2: done on macOS, on `2f6fc52`. No defect found.

Live counts against final totals: in `final_totals.md`. On the 2930 records that stand, USD median 0.00 %, total +3.29 %, over 2855 sessions; 75 without a cost above zero or a full price are left out. Sessions whose total starts over an hour before their transcript were not taken out of this figure.

`/lab-status`, 0.6.0 against this branch, on two real projects, 78 sessions: 68 show the same figure.

| The other 10 | 0.6.0, USD | Now | Why |
|:--|--:|:--|:--|
| 4 forks, one of them itself forked | 986.63 | 1 at 0.00, 3 unknown | Their records hold requests that count in the parent |
| 2 with requests after their final record (one the parent of a fork, still open) | 82.40 | unknown | The record no longer covers them |
| 1 with a record below its transcript | 190.53 | unknown | 2.3 % fewer cache writes than counted |
| 3 open, without a record | 107.69 | unknown | No endpoint on record |

- Totals: 563.00 "at least" is now 368.68 "incomplete", and 1822.61 "exact" is now 649.78 "incomplete". Each new total is the sum of its known rows. No session with requests is at zero.
- In both projects the whole USD column of the agent table reads `unknown`: it is a live count, and older sessions have no endpoint on record. 0.6.0 priced it at public prices.
- Behind an endpoint without a price: no real session exists, so synthetic ones in a scratch lab. 0.6.0 showed 1.23 and 0.026; now unknown, and priced once `prices.json` has a row.
- `status`, `usage --store` and a ledger close: no differing field on three real stores (27, 13 and 15 agents) and on one the new hook wrote to. Main threads and unbudgeted agents do not appear. The real stores hold no ledger, so the close was made for the test, and no store written by the 0.6.0 hook was among them.
- Compaction of a main thread, live: **not done.** It needs a sign-in for a separate configuration folder. Covered only by recorded logs.
**Deliverables**: this file
**Consistency Checks**: `! grep -q '^Result 2: pending' __roadmap__/usage_metering_c2/reports/review/land/land_and_close.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c2): record the comparison of the figures`

## Step 3: Time it
**Goal**: The release does not slow every tool call.
**Implementation Logic**:
Budget hook on the main thread and on an agent, old and new in turn, several passes, medians. `/lab-status`: first run and later runs, against 0.6.0.

Result 3: within the gate. Apple M3 Pro, load 2.5 to 3.7, 40 runs each per pass in turn, 8 passes, order swapped for the last 4. Medians in ms:

| Budget hook | 0.6.0 | C2 | Repeat without the agent cases, 0.6.0 and C2 |
|:--|--:|--:|:--|
| Agent, resumed | 16.10 | 15.35 | |
| Agent, cold, 18.9 MB | 110.52 | 106.00 | |
| Main thread, endpoint noted | 6.30 | 8.80 | 5.78, 5.46 |
| Main thread, first batch | 6.34 | 6.38 | 5.81, 5.74 |
| Main thread, endpoint noted, global policy | 5.97 | 5.88 | 5.71, 5.49 |
| Main thread, first batch, global policy | 6.21 | 6.24 | 5.76, 5.75 |

The third row is above the gate in the first measurement (+2.5 ms, +40 %). It ran straight after the agent's case, and C2 was slow only in the passes where it went first. Repeated without the agent cases, the difference is gone.

`/lab-status`, time and peak memory, medians of 3 first and 9 later runs:

| Sessions, transcripts | 0.6.0, first | later | C2, first | later |
|:--|:--|:--|:--|:--|
| 52, 421 MB | 1.08 s, 49 MB | 0.14 s, 41 MB | 1.64 s, 218 MB | 0.29 s, 34 MB |
| 26, 757 MB | 2.05 s, 64 MB | 0.21 s, 69 MB | 3.14 s, 576 MB | 0.41 s, 34 MB |
| 17, 1073 MB | 3.02 s, 96 MB | 0.31 s, 108 MB | 5.08 s, 588 MB | 0.55 s, 40 MB |

A first run takes 1.5 to 1.7 times as long and up to 9 times the memory; a later one takes twice as long and less memory. A folder without a store keeps nothing, so each run there is a first run; 0.6.0 kept no cache there either. Not measured: a cold file cache, the hook's memory, Windows.
**Deliverables**: this file
**Consistency Checks**: `! grep -q '^Result 3: pending' __roadmap__/usage_metering_c2/reports/review/land/land_and_close.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c2): record the times of C2`

## Step 4: Close
**Goal**: Release D and the reader of the pull request find what they need.
**Implementation Logic**:
The hand-over note for release D, the index and R03 where it was wrong. The pull request draft tells users about the sessions that now show an unknown cost. No push.

Result 4: done. Hand-over note R05, index and R03 updated; the pull request draft is in the shared notes folder. All automated checks of the campaign README pass on macOS at `2f6fc52`, after which only the roadmap and the reports change: 21 cargo tests, goldens, vendor check, core check, the self-tests of the changed scripts in both plugins, both e2e scripts with the local build, commitizen. Not run: CI, and everything but `cargo test` on Windows. Nothing is pushed.

Added on 2027-01-01, after Eliott's decision on finished replies: the output count changed (R05, "Decided"). Rerun on macOS with that change: all of the above, with one new golden scenario, plus every script self-test of both plugins. An agent started by the 0.6.0 program and continued by this build keeps its limit, raise and timers, and its spend is corrected. Live figures of step 2 and the times of step 3 were measured before this change and not again.
**Deliverables**: `__reports__/usage_metering/`, the draft in the shared notes folder
**Consistency Checks**: `uvx --from commitizen==4.19.2 cz check --rev-range origin/main..HEAD` (expected: PASS)
**Commit**: `reports(usage_metering): hand over to release D`
