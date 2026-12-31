# murmuration usage, status and ledger

**Goal**: One query of the binary lists agents, runs, tokens and cost; status and ledger use it, and their own readers are deleted.
**Pre-conditions**:
- [x] The price function and the record files are integrated
- [x] `[run]` `python3 -I scripts/golden_hooks.py --check` passes on the tip
**Success Gates**:
- ⬜ `[run]` `cargo test --manifest-path core/rust/Cargo.toml`, the self-tests of `ledger.py`, `mcp_server.py` and `lab_status.py`, `scripts/e2e_handoff.py` and `scripts/e2e_family.py` pass; guards G5, G7 and G8 were each seen failing on their injected bugs
- ⬜ `[static]` `read_log`, `role_of`, `leaves_of`, `actuals` in `ledger.py` and `read_states`, `read_log` in `status.py` are gone
- ⬜ `[static]` Exactly one Python function calls `murmuration usage`
- ⬜ `[run]` The Python line count is below 9677
- ⬜ `[static]` Output format 1 is gone
**References**: [R03 §3 decision 3; §4 C1; §5](../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Query the store from Rust
**Goal**: One place knows which agents exist, what they ran and what they spent.
**Implementation Logic**:
`murmuration usage` for a store and a start time, output format 2: per agent name, type, role, leaf, limits, runs, running or not, tokens, cost; and totals with what they leave out (main threads, other plugins' agents, compaction calls without an agent, requests without a time in a window). `--transcript` stays, in format 2.

- A run is a time window; one start time per agent is enough.
- Late requests get the agent's last recorded endpoint, never that of the process asking.
- It takes the agent's lock when it writes. A read-only switch keeps `status` free of writes.
- In `harness.jsonl`, `used` and `frac` are null where nothing has a price, and with `unpriced` above 0 `used` is a lower bound. The Python readers take the first as USD 0 or keep the last known figure, and the second as exact (seen in the attack on the budget leaf). The query must not.
- A request id counts once over the whole store: a copied session puts the same request into two record files.
- The last request of an agent, written after its stop hook had read, and the open requests of an agent that was killed come from the transcript here.
- Read limits and the refusal of files outside the lab move here from `status.py`, with `plain_open`.
- Agents that ended before the update show the USD of `harness.jsonl`, marked as such, tokens unknown.

An agent can have a new and an old state (0.5.0 put back): it is listed once, from the new one, and a second `start` line that 0.5.0 logged does not make a second agent.

Reuses `print_usage`, `usage_json`, `parse_state`. Confirm: compare the old Python `actuals` with the query on real local stores; result noted here, code deleted. Guard G7, a new Rust test that replaces the matching checks of `ledger.py`: wrong agents, runs or tokens. Injected bug: the start time is ignored.
**Deliverables**: `core/rust/src/main.rs`, `core/rust/src/metering/`; one Rust test
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` (expected: PASS)
**Commit**: `feat(metering): list agents, runs, tokens and cost of a store`

**Notes** (done):
- The query is `core/rust/src/usage.rs`; `main.rs` only dispatches to it. `--transcript` keeps format 1 until step 5, because `lab_status.py` reads it until then.
- A read-only query takes no lock and writes nothing. A hook replaces the state and resume files by rename, so the query sees the old file or the new one. A record file it appends to can end in half a line, which is ignored. A record file whose length differs from the one in its resume point makes the query read that transcript from the start.
- Compaction calls of an agent whose budget state is from 0.5.0 are counted by the query, not by that agent's budget. The query has no agent filter: the caller filters by id.
- Probe on copies of three real stores (27 to 30 agents, 27 to 30 MB of transcripts each): a lab file that is not a state, over the state size limit, was counted as a skipped state. Only names without a dot are now read as states.
- Confirm against the old `actuals`, same stores: agents, runs, running, name, leaf and role are equal. Without record files the USD is the log's, equal for all 85 agents. With record files built from the transcripts: in two stores the query gives half the logged USD for all 58 agents, which the release before 0.4.5 had charged at the fallback price (their model had no row); in the third, 4 agents are equal and 23 hold one request more (the one after the stop hook), 1 to 12 % above. No compaction call in these stores.
- Times, release build: 30 agents and 29 MB of transcripts, 0.16 to 0.23 s with no resume point and 0.02 to 0.16 s with one; 390 agents with resume points, 0.18 s.

## Step 2: Call the binary from one place
**Goal**: A second caller, or a second way to fail, cannot appear unnoticed.
**Implementation Logic**:
One shared function finds the binary with `build_manifest.host_binary`, runs the query once per tool call and returns its JSON, or "unavailable" with the reason. Confirm: missing binary, error exit and timeout give "unavailable". Result noted, code deleted.
**Deliverables**: one function in `core/python/`, named in the leaf's report
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/mcp_server.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `refactor(core): call murmuration usage from one function`

**Notes** (done): the function is `query_usage` of `core/python/ledger.py`, which both callers import; on failure it returns `{"unavailable": <reason>}`. Confirm, on the vendored copy: a missing binary, exit 2, a timeout, an answer in another format and one that is not JSON each gave "unavailable" with its reason.

## Step 3: Move status onto the query
**Goal**: Status shows the same agents with tokens, and never a zero it does not know.
**Implementation Logic**:
Deletes `read_states` and `read_log` of `status.py`. Status uses the read-only switch, so its `readOnlyHint` stays true. Without a usable binary it says so.

Guard G8, extending `mcp_server.py --selftest`: "no binary" reads as "nothing spent". Injected bug: an empty list on failure.
**Deliverables**: `core/python/mcp_tools/status.py`, `core/python/mcp_server.py` (self-test)
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/mcp_server.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(core): show tokens and unknown costs in status`

**Notes** (done): `status` passes the query's answer on, keeps the latest 200 agents to start and adds `unavailable` with `agents: null` when there are no figures. Its keys changed: `spent_usd`, `budget_usd`, `time_min`, `total_spent_usd` and `skipped_outside_lab` are now the query's `usd`, `limit_usd`, `limit_min`, `totals` and `skipped_files`. An unreadable log is "unavailable", no longer a tool error. A state file is read by `parse_state`, so one that is not whole gives no role and no limits. G8 in `mcp_server.py --selftest`: with `pass` in place of the line that sets `agents` to null, the self-test failed at "status without the binary says it has no figures".

**Notes** (found by `e2e_family.py` after step 5): a request without a time was left out of a window while the agent's `usd` stayed a number, so a close judged 0.00 for an agent whose transcript lines carried no time. In a window such an agent now has `usd` null; G7 holds the case (seen failing with the filter removed: `usd=0.0`). The fixtures of `e2e_family.py` now stamp their transcript lines, as the host does. `untimed_requests` was 0 on copies of three real stores. `e2e_handoff.py` called the deleted `read_log`; it now asks `query_usage` on the same log, and keeps `MURMURATION_EXE`.

## Step 4: Move the ledger onto the query
**Goal**: A close with an unknown cost says so instead of judging a wrong number.
**Implementation Logic**:
Deletes `read_log`, `role_of`, `leaves_of`, `actuals` and their self-test cases. A compared agent with an unknown cost: `usd` is null, priced part, tokens and price source stand beside it, no verdict and no drift notice. This reaches `validate`, `evaluate`, `coverage_text`, `notice_text`, `close_level` and `unpredicted_usd`. Closed records stay valid and are never rewritten. Limit: a 0.5.0 session that shares the ledger counts such a close as a bad line; check that it does not close the level twice.

Guard G5, extending `ledger.py --selftest`: unknown becomes a number or a notice. Injected bug: None becomes 0 in `evaluate`. CI runs neither this self-test nor that of `mcp_server.py`: add both to the self-test step of `guard-binaries.yml` (confirmed only by the first CI run after a push).
**Deliverables**: `core/python/ledger.py`, `core/python/mcp_tools/ledger_close.py`, `.github/workflows/guard-binaries.yml`
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/ledger.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(ledger): close levels with tokens and unknown costs`

**Notes** (done): the close asks `query_usage` in write mode, so record files are brought up to date; without an answer it is refused and the level stays open. `per_agent` now carries `tokens`, `usd_priced`, the unpriced counts, `cost_from` and `prices`, and `actual` carries `usd_priced`. `unpredicted_usd` is null when one of those agents has an unknown cost. The close's notes count skipped files, untimed requests and price file problems. The 0.5.0 limit does not hold: confirmed with the v0.5.0 scripts on a shared ledger, 0.5.0 counts the close with a null cost as a bad line and closes the level a second time (with a number, and a verdict of its own). 0.5.0 cannot be changed, and a close it could read would need a number where the cost is unknown. What this version does: its reader keeps the first close of a level and counts a later one as a bad line. The self-test step of `guard-binaries.yml` is the Windows one; no other row runs self-tests.

G5, confirm: with `evaluate` reading None as 0.0, the self-test failed (`actual.usd` 0.0 instead of null); restored, it passed.

## Step 5: Delete format 1
**Goal**: No reader of the old output is left behind.
**Implementation Logic**:
The self-test of `lab_status.py` reads format 2, a change in the test only, in an isolated home and endpoint; its report and price table wait for C2. Then format 1 goes. Confirm (existing): the self-test passes, and a search finds no reader of format 1.
**Deliverables**: `core/rust/src/main.rs` (`usage_json`), `lab_status.py` (`prices_match_the_hook`)
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/lab_status.py --selftest` and `cargo test --manifest-path core/rust/Cargo.toml` (expected: PASS)
**Commit**: `refactor(metering): remove usage output format 1`

**Notes** (done): `usage_json` had moved to `of_transcript` in `core/rust/src/usage.rs` at step 1; `main.rs` only changes its module doc. `--transcript` stays, in format 2: `format`, `models` and `totals`, each model and the totals with `requests`, `tokens`, `usd`, `usd_priced`, `unpriced_requests` and `unpriced_tokens`, USD unrounded. It reports price file problems on stderr. Confirm: the self-test of `lab_status.py` passed against the release build, and a search found no reader of format 1.

**Notes** (gate check, fixed): `usd` is null whenever an agent's requests cannot all be known: a record file of it is not read, or its transcript is there and cannot be read, or is gone and no record stands. A transcript that is gone leaves the records' figure (design decision 6); a `used` from the log stands where there is no request. A `harness.jsonl` that resolves outside the lab fails the query, as an unreadable one does, so status says unavailable and a close is refused. G7 also holds a log-only agent (`used` over a resume and a `base_usd` start, `running`) and two header-only ones, and was seen failing with: unknown requests ignored (0.0 for the gone transcript), a readable empty transcript taken as unknown (null), every start beginning a new count (1.75 for 0.75), `base_usd` not resetting (0.25), any line but `end` meaning running, and `running` never set. The mcp_server self-test was seen failing with a refused log read as none, and `e2e_handoff.py` with every log line ignored. Confirm, through the hook and the binary: null for a gone transcript with no record, an unreadable one and a skipped second record file, 0 for a readable empty one, the records' figure for a gone transcript.
