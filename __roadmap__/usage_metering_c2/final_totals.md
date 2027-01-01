# Final totals and the sessions query

**Goal**: `murmuration usage` answers for the sessions of some folders: final totals where Claude Code recorded them, live counts elsewhere, each marked.
**Pre-conditions**:
- [x] C1 is released; R03 section 8 is decided
**Success Gates**:
- ✅ `[run]` The Rust tests and the recorded scenarios pass; new guards were seen failing on their injected bugs
- ✅ `[behavioral]` On real local data, every session shows the figure the table of R03 section 8 asks for, and a copied final record counts only for the session it names
- ✅ `[behavioral]` `murmuration usage --store` of a store with main-thread records lists the same agents and figures as before, also when 0.6.0 reads that store
- ✅ `[static]` Outside `metering/`, no Rust code names `cost-state`, the compaction log, a host usage field or the layout of the record folder, except the reads R03 section 8 allows
**References**: [R03 §4 C2, §5, §8](../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract; [R01 §5, §7](../../__reports__/usage_metering/00-architecture_v1.md) — invariants

## Step 1: Draw the boundary in Rust
**Goal**: What knows usage is inside `metering/`, what does not is outside.
**Implementation Logic**:
- `usage.rs` stops knowing where records lie and how their folder is laid out; `metering/` lists and reads them.
- The plain file helpers of `resume.rs` (`plain_open`, `plain_file`, `replace`) move out of `metering/`.
- No behaviour changes: the recorded scenarios and the output of `usage` stay byte for byte.

Result 1: done. Record paths are now built in `metering/` only (`metering::record_files` lists them, `kept_requests` is handed a reader instead of bytes); `plain_file`, `plain_open`, `replace` and `names` are in `platform.rs`. Checked once: over a store of 400 real agent transcripts older than a day, `usage --store` printed the same bytes before and after, reading only and writing; 18 Rust tests and the recorded scenarios pass.
**Deliverables**: `core/rust/src/usage.rs`, `core/rust/src/metering/`, one home for the plain file helpers
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `refactor(metering): keep the record layout inside the module`

## Step 2: Note the main thread's endpoint
**Goal**: From now on a session's own record says which endpoint its main thread used.
**Implementation Logic**:
- The budget hook notes it at the first tool batch of a session, once. Later batches must cost close to nothing.
- Main-thread records stay out of the agents' list: `main` is not an agent, for this version and for 0.6.0 reading the same store. A subfolder of the session's record folder is not listed by either.
- No store: nothing is written. An unknown endpoint is stored as unknown, never guessed.
- To settle and write down: what a session resumed under another endpoint shows.

Result 2: done. The note is `usage/<session>/endpoints`, one line `{ts, endpoint}` at the first tool batch and one more at each batch that finds another endpoint; later batches only read it. It is not a `.jsonl` file, so no version lists it as an agent. A lab without its store folder gets none. A session resumed under another endpoint keeps both lines, and a request takes the endpoint in force in its run of Claude Code, runs being told apart by the final records between them. What cannot be told: a run that ended without writing a final record and was resumed elsewhere gives its last requests before the first new note the older endpoint. New scenario `the_endpoint_of_the_main_thread_is_noted_v1`; it and the Rust test of the note failed on a line per batch, the test on a first-note-only rule, the scenario on an unwired call. Timed over 400 batches after the first, the budget hook has a median of 8.41 ms both with and without the note.
**Deliverables**: `core/rust/src/budget.rs`, `core/rust/src/metering/`, a new recorded scenario under its own name
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(metering): note the endpoint of the main thread`

## Step 3: Read final totals
**Goal**: Claude Code's own final record gives a session's tokens and, where R03 allows it, its USD.
**Implementation Logic**:
- The record belongs to the session it names, whichever file holds it. The last one counts.
- The rule for each case is the table in R03 section 8. Requests after the last final record, or none, give the live count marked `live`. `hasUnknownModelCost` gives no Claude Code figure.
- A total is never split among agents.

Result 3: done. A main thread's transcript is read for its `cost-state` lines: each belongs to the session it names, the last one by time and USD counts, and the ends of the earlier ones are kept to tell runs apart. They are stored with the resume state, so a second read finds them without the old bytes. The figure is `metering/figure.rs`, one function of a session's requests, its record and its noted endpoints. A session with no note on record has an unknown endpoint: its final record gives Claude Code's USD, and a session counted live has a USD only where a price applies to requests of no known endpoint. The live count is no lower bound any more, so the `+` mark of `/lab-status` has no counterpart: output is the larger of what is recorded and what the content is worth. Checked once on real local data (1325 sessions): a script of its own reading of the transcripts found all 988 sessions with a standing final record at that record's tokens and USD; 10 had later requests and were live; 17 of 1542 final records name another session than the file holding them and counted for the one named. Its live count of the others agreed to 0.9 % of tokens, the differences lying in sessions with compaction calls of agents, which the script does not count, and in two that share 166 request ids, which it gives to the other one. No session of the local data has another endpoint on record or a final record with the `hasUnknownModelCost` flag (a live session may well have no USD: that is a price that does not apply), so those two rows of the table are covered by the Rust test only; it and the test of the run rule failed on each of eleven injected bugs (an earlier record counting, later requests ignored, any endpoint taken as public, an unknown cost ignored, another session's record, a fork read first, records not resumed, a main thread listed as an agent, a note taken from a later run, a copied agent not set aside, a budgeted agent read twice). 476 of 894 final records with a Claude Code figure give cache writes without the 1-hour split. The split is not guessed: a session's and the totals' `tokens` give `cache_write`, always the sum, and `cache_write_5m` and `cache_write_1h` are null where a final record with writes does not say (a total is null when one of its sessions is). No writes at all is a known 0 and 0. `by_agent` is a live count and keeps its split; `usage --store` keeps its shape. The sessions test failed on the code before the change.
**Deliverables**: `core/rust/src/metering/`
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(metering): read the final total of a session`

## Step 4: Answer for the sessions of some folders
**Goal**: One query gives Python everything `/lab-status` prints, so that Python only lays it out.
**Implementation Logic**:
- Input: the folders (checkout, worktrees), a start date, the store. Python keeps `git_worktrees` and `lab_roots`. Rust finds the sessions.
- Output: `format: 2` as today, with the sessions (place, start, `final` or `live`, tokens, USD or null, whose figure the USD is, number of agents), the live table by agent and model, and what could not be read.
- Main threads and all agents, budgeted or not, through the existing `transcript.rs`, `resume.rs` and `records.rs`, read incrementally. Each request id counts once. `kept_requests` expects a transcript below `subagents/`; a main thread's is not there.
- Existing records of budgeted agents are reused, not read a second time into a second record.
- A folder without a store: same answer, nothing written. Records missing because they lie in another worktree's store are unknown, not zero.
- Web searches are priced by `/lab-status` today and not by the price function. Say what the new answer does and why.

Result 4: done. `murmuration usage --folder <dir>... [--store <dir>] [--since <time>] [--read-only]`, the first folder being the lab (its prices, its store). It answers `format: 2` with `sessions` (id, folder, cwd, start, basis, agents, agents_missing, requests, tokens, usd, usd_priced, usd_source, prices, unpriced_requests, unpriced_tokens, endpoint), `by_agent` (the live count by agent and model), `totals`, `copied_requests`, `not_counted`, `price_problems` and `skipped_files`. Python can group a session's place from `folder` and `cwd`. A partly unknown cost has `usd` null beside `usd_priced`. Records of main threads and of agents without a budget are kept in `usage/<session>/unlisted/` of `--store`; a budgeted agent is read through its one record. A session's endpoint notes and budgeted records are read from the store the hook wrote for it: the store lies in a folder where `--store` lies in the first one, and the nearest such folder from the session's `cwd` up to the folder it matched counts (`hook::lab_root` does the same, so a lab below a folder keeps its own). A session with no such store is read from `--store`. Only `--store` is written. Web searches: the price table has no search price, so a live count prices tokens only and the answer says so in `not_counted`; Claude Code's final figure includes them. On the local data 119 of 3498 final records name searches, 794 in all, 0.021 % of the recorded USD at 0.01 USD each. A main thread's compaction calls (those of the log that name no agent) count in its live figure and its `by_agent` row, once; `usage --store`, `status` and the ledger stay without them. `not_counted` also says that the calls of a host that wrote no log are left out (Claude Code before 2.1.345 practically never writes one). Checked once: over all sessions of one machine, a cold read-only query took about 45 to 65 s and 1 GB of memory, and a second query over a filled store took 10 s and gave the same figures; a folder without a store got nothing written; for the local project with the most sessions (97, 192 agents), a query without a store took 1.8 to 2.4 s and 119 MB at its peak, the query that filled an empty temporary store 2.1 s and 117 MB, and later ones 0.25 s and 15 MB (files already in the system's cache); over a copy of a store with 400 real agent records, `usage --store` listed the same agents with the same figures before and after a query filled it with 1325 main-thread records, from this binary and from 0.6.0.

Live count against final totals, compaction calls included, measured once and read-only over the sessions of one machine. The three rules for a request's output are the recorded count, the released one (the larger of the recorded count and 1.3 characters a token), and the recorded count where the request has a `stop_reason`, the larger of the two elsewhere. Of 3342 sessions, 2870 are used: left out are 334 with no final total, 68 with a total of zero, 29 with a model the shipped prices lack, 27 with requests after the total, 9 holding records copied from another session and 5 whose total starts more than an hour before their transcript. They are grouped by the highest Claude Code version in their transcripts. A figure is live against final, negative meaning missing; the median is that of the sessions.

| Sessions (highest version), final | Rule | Output tokens, total / median | USD, total / median |
|---|---|---|---|
| 126 at 2.1.347 and later; 2141 USD, 33.80 M output | recorded | -1.27 % / -0.03 % | -1.87 % / -0.15 % |
| | larger of the two (released) | +27.97 % / +28.09 % | +5.68 % / +3.79 % |
| | recorded when complete | -1.27 % / -0.03 % | -1.87 % / -0.15 % |
| 2744 older; 8980 USD, 150.92 M output | recorded | -18.98 % / 0.00 % | -7.72 % / 0.00 % |
| | larger of the two (released) | +19.23 % / +1.78 % | +1.60 % / 0.00 % |
| | recorded when complete | -8.51 % / 0.00 % | -5.80 % / 0.00 % |

`stop_reason` does mark a complete count: where every request of a session has one and its input and cache tokens equal the final record's for each model, the recorded output equals the final one exactly in 58 of 58 newer sessions and 1511 of 1512 older ones. On the newer group the first rule gives what R03 section 2 measured (1.8 % of USD missing, 1.2 % of output): the 94 of these sessions last changed up to 28 December miss 1.94 % (median 0.55 %), the 32 since 0.81 %. The 2.4 % that the live count is above the final total over all 2870 sessions is the released rule's estimate exceeding complete counts, set against what is really missing. Where every request is in the transcripts, the released rule is above the final USD by 10.4 % (58 newer sessions) and 6.8 % (2175 older ones), and the third rule is within 0.1 %. Where some are not, the third rule misses 2.25 % (newer) and 6.38 % (older), and the released rule is above by 4.71 % and 1.07 %: its excess hides the gap. The prices are the shipped table's; rates derived from each session's `costUSD` give the same newer figures and move the older ones by under a point (-7.04 %, +2.46 %, -4.95 %). Web search fees are 4 USD of the 11121. On 136 real agents with a budget the third rule would take 7.4 % off the USD of the released one (151.14 to 139.92, median agent 5.1 %, at most 27.4 %). The estimate is unchanged here; changing it would change budgets and the recorded scenarios. Calls that final totals hold and no transcript does are not covered: no live count has them.

Changed after the merge: a compaction call logged after a final record no longer turns the session live (13 local sessions, 184 USD, one call each 5 s to 55 min later); on the real data those 13 are final again, and no other figure differs except in two sessions that were running.

Changed after the branch reviews, 2027-01-01. A final record stands only while it covers the transcript requests counted for its session: none is newer than it, none of the session's requests is counted in another session, and its input, cache read and cache write tokens are at least theirs (the table of R03 section 8). Of sessions that share requests, the parent counts them. A session's endpoint notes are read from the stores of all its folders, a transcript that cannot be opened counts in `skipped_files`, `usage --folder` no longer takes `--since`, and the sessions no longer give `requests`, `unpriced_requests`, `unpriced_tokens` and `endpoint`. The sessions of a removed worktree are not listed.

Measured read-only over all sessions of one machine, before and after:

| | Before | After |
|---|---|---|
| Sessions: final / live / of them unknown cost | 2995 / 348 / 331 | 2930 / 413 / 393 |
| USD priced | 13372.57 | 11610.48 |
| Input / output tokens, millions | 39.8 / 320.7 | 34.0 / 317.1 |
| Cache read / cache write tokens, millions | 49915 / 1632 | 48492 / 1605 |
| Final at 0.00 USD, of them with requests | 69, 18 | 50, 0 |

65 sessions went from final to live and none back. By cause, of the 3009 sessions with a record: later requests 14 (1757 USD by their records), of them only this one 4; shared requests 38 (2851 USD), only this one 37; a shortfall 37 (655 USD), only this one 28 (311 USD). No test makes another redundant. Of the 28 that only fall short, by their largest relative shortfall: none below 1 %, 2 between 1 and 5 % (192 USD), 1 up to 20 % (1 USD), 2 up to 50 % (44 USD), 23 above 50 % (75 USD). So the comparison is exact. 63 sessions went from a known cost to an unknown one (1658 USD), being live with no endpoint note, and 1 the other way; one fork with no request of its own is now a known 0 where its record said 104 USD. Of the other sessions whose figure differs, 22 are live sessions whose shared requests moved to the parent and 1 was running.

Who the parent is: no local transcript has a `forkedFrom` field (0 of 3360). 37 groups hold 100 sessions that share requests, in 157 pairs. The time of the first queued prompt decides 138 pairs, the number of lines naming another session 15, a final record 2, and 2 are undecided (forks of one parent, whose shared requests an earlier session holds, so no figure depends on it). On the 27 pairs where a line names the other member, the parent comes first in all 27. What cannot be decided: a fork whose parent's transcript is deleted, or lies outside the asked folders, keeps the shared requests.

Live count against final totals on the 2930 records that still stand, the live count priced at the shipped public prices: USD median +0.00 %, total +3.29 % (over the 2855 with a cost above zero that is fully priced; record 10648 USD); tokens median 0.00 %, total -3.00 %.

**Deliverables**: `core/rust/src/usage.rs`, `core/rust/src/metering/`
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(usage): answer for the sessions of a project`
