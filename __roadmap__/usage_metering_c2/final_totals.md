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

Live count against final totals, compaction calls included, at the public prices from a temporary file (a `*` row per model): over 894 ended sessions the live count is 2.4 % of USD above Claude Code's figure (11376 against 11107), the median session 4.1 % above; over the 95 of them begun since 20 December, 6.4 % and 2.8 %. Left out: 7 whose total starts more than an hour before their transcript, 44 with a request no price applies to, 30 with a total of zero. This is not the 1.8 % missing that R03 section 2 measured over 134 sessions. With recorded counts only, 6.6 % would be missing; the output estimate (1.3 characters a token) puts 219.7 M output tokens against 181.1 M in the final records and 153.6 M recorded, so it overshoots by about as much as it makes up. The 228 main-thread compaction calls among them are 50 USD, 0.45 %.

**Deliverables**: `core/rust/src/usage.rs`, `core/rust/src/metering/`
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(usage): answer for the sessions of a project`
