# Attack the totals

**Goal**: An independent count finds the sessions where the new figures are wrong.
**Pre-conditions**:
- [x] `lab_status_and_boundary` is merged
**Success Gates**:
- ✅ `[behavioral]` Final and live totals equal an independent count, or each difference is explained
- ✅ `[static]` Every finding is fixed or answered with evidence
**References**: [R03 §5, §8](../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Count independently and attack
**Goal**: Errors are found by someone who does not trust the code.
**Implementation Logic**:
Write a counter from the host's files alone, without reading `metering/` first. Then attack: final against live, sessions copied or forked, resumed (also under another endpoint), open, with requests after the last final record, unknown shown as zero, records in another worktree's store, no store, a store read by 0.6.0. The counter is not committed.

Result 1: done, at `73e4323`, by a reviewer who wrote a counter before reading the code. Of 3343 local sessions, 2994 of 2994 final ones equal the independent count in tokens and USD, and 315 live ones in input, cache and number of requests. 24 live ones differ: in 23 a shared request was given to another session, in 1 the counter missed a request with a zero total. 5 were running, and 15 lie in folders the query cannot be asked for.

| Finding | Severity | Answer |
|:--|:--|:--|
| A fork's record holds its parent's cost, and both were added (also in 0.6.0) | high | Fixed: a final record stands only while it covers the requests counted for its session |
| A record of a later run only is shown as final: 18 sessions at 0.00 USD although they have requests (also in 0.6.0) | high | Fixed by the same rule |
| The session id decided whether a parent or its fork keeps a shared request | medium | Fixed: the parent is the one whose first prompt was queued first |
| A gateway session that moves to another worktree loses its endpoint note and shows a public price | medium | Fixed: notes are read from the stores of all folders |
| A session with an unreadable transcript vanishes | low | Fixed: counted in `skipped_files` |
| Sessions of a removed worktree are not listed | low | Said in the report and the skill |
| Token sums carry no mark when an agent is unread | low | Left: a warning line says so |
| A final session on another endpoint is priced from its transcripts only | low | Left: R03 section 8, decision 2 |

Nothing found in: requests or a compaction after the record, cut lines, files that grew, four queries at once on one store, `usage --store` against 0.6.0 in both directions. Figures before and after the fixes: `final_totals.md`. Not tested: a real `hasUnknownModelCost` record or a real final session on another endpoint (none exists here), Windows.
**Deliverables**: this file
**Consistency Checks**: `! grep -q '^Result 1: pending' __roadmap__/usage_metering_c2/reports/review/review_totals.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c2): record the review of the totals`
