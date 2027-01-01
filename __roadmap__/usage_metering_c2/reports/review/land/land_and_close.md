# Prove live and close

**Goal**: Every check of the release has a stated result, and the branch is ready for a pull request.
**Pre-conditions**:
- [x] Both reviews are closed
**Success Gates**:
- ⬜ `[run]` All automated checks of the campaign README pass on the branch's tip
- ⬜ `[behavioral]` The live checks below have a result, or are named as not done
- ⬜ `[static]` The hand-over note for release D is in the index; the pull request draft is in the shared notes folder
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
