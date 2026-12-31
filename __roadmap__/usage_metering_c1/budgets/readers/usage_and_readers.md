# murmuration usage, status and ledger

**Goal**: One query of the binary lists agents, runs, tokens and cost; status and ledger use it, and their own readers are deleted.
**Pre-conditions**:
- [ ] The price function and the record files are integrated
- [ ] `[run]` `python3 -I scripts/golden_hooks.py --check` passes on the tip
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

## Step 2: Call the binary from one place
**Goal**: A second caller, or a second way to fail, cannot appear unnoticed.
**Implementation Logic**:
One shared function finds the binary with `build_manifest.host_binary`, runs the query once per tool call and returns its JSON, or "unavailable" with the reason. Confirm: missing binary, error exit and timeout give "unavailable". Result noted, code deleted.
**Deliverables**: one function in `core/python/`, named in the leaf's report
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/mcp_server.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `refactor(core): call murmuration usage from one function`

## Step 3: Move status onto the query
**Goal**: Status shows the same agents with tokens, and never a zero it does not know.
**Implementation Logic**:
Deletes `read_states` and `read_log` of `status.py`. Status uses the read-only switch, so its `readOnlyHint` stays true. Without a usable binary it says so.

Guard G8, extending `mcp_server.py --selftest`: "no binary" reads as "nothing spent". Injected bug: an empty list on failure.
**Deliverables**: `core/python/mcp_tools/status.py`, `core/python/mcp_server.py` (self-test)
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/mcp_server.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(core): show tokens and unknown costs in status`

## Step 4: Move the ledger onto the query
**Goal**: A close with an unknown cost says so instead of judging a wrong number.
**Implementation Logic**:
Deletes `read_log`, `role_of`, `leaves_of`, `actuals` and their self-test cases. A compared agent with an unknown cost: `usd` is null, priced part, tokens and price source stand beside it, no verdict and no drift notice. This reaches `validate`, `evaluate`, `coverage_text`, `notice_text`, `close_level` and `unpredicted_usd`. Closed records stay valid and are never rewritten. Limit: a 0.5.0 session that shares the ledger counts such a close as a bad line; check that it does not close the level twice.

Guard G5, extending `ledger.py --selftest`: unknown becomes a number or a notice. Injected bug: None becomes 0 in `evaluate`. CI runs neither this self-test nor that of `mcp_server.py`: add both to the self-test step of `guard-binaries.yml` (confirmed only by the first CI run after a push).
**Deliverables**: `core/python/ledger.py`, `core/python/mcp_tools/ledger_close.py`, `.github/workflows/guard-binaries.yml`
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/ledger.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(ledger): close levels with tokens and unknown costs`

## Step 5: Delete format 1
**Goal**: No reader of the old output is left behind.
**Implementation Logic**:
The self-test of `lab_status.py` reads format 2, a change in the test only, in an isolated home and endpoint; its report and price table wait for C2. Then format 1 goes. Confirm (existing): the self-test passes, and a search finds no reader of format 1.
**Deliverables**: `core/rust/src/main.rs` (`usage_json`), `lab_status.py` (`prices_match_the_hook`)
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/lab_status.py --selftest` and `cargo test --manifest-path core/rust/Cargo.toml` (expected: PASS)
**Commit**: `refactor(metering): remove usage output format 1`
