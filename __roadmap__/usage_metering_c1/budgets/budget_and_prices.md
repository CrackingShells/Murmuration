# Dated prices, unknown cost, versioned state

**Goal**: Derive each cost from a dated price or call it unknown, and keep limits, raises and spend of running agents through the update.
**Pre-conditions**:
- [x] Record files hold tokens, model, time and endpoint
- [x] The runners and the installer's self-test are isolated from the user's endpoint and home
**Success Gates**:
- ✅ `[run]` `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` pass with guards G2, G3 and G4, each seen failing on its injected bugs
- ✅ `[static]` One function returns USD or unknown, with source and date; unknown never appears as 0
- ✅ `[static]` Limits, raises, timers and spend of a 0.5.0 agent survive the update
- ✅ `[static]` Attacked before the merge by an agent that did not write it
**References**: [R03 §3 decisions 2 and 4; §4 C1; §5](../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: One price function
**Goal**: A missing price is visible instead of guessed.
**Implementation Logic**:
`price(tokens, endpoint, time)` returns USD or unknown, with source and date. A request takes the newest row whose `from` is not after its time; a row without `from` applies where no dated row does; none means unknown. A request without a time gets undated rows only. An unknown endpoint is priced only by a `*` row.

Deletes the Opus 5.5 fallback and the `LONG_HAIKU` special case, which becomes an ordinary `above` row. Reuses `PRICES`, `price_row`, `cache_write_5m`.

Guard G2, replacing the price block of the existing test: a guessed or wrongly chosen price; more than the host name stored as endpoint. Cases: the day of `from`, the day before, no row, no time. Injected bugs: the fallback restored; `<` for `<=` on `from`; the URL's path kept.
**Deliverables**: `core/rust/src/metering/price.rs` (`price`)
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(metering): price requests by date and leave unknown models unpriced`

## Step 2: Read prices.json, local then global
**Goal**: A user can price a gateway or correct a price without a release.
**Implementation Logic**:
`.murmuration/prices.json`, then `~/.config/murmuration/prices.json`, then the shipped table; the nearer file wins per endpoint and model. Both are optional. An unreadable file or row is skipped and reported, and never silences the hook. Read once per call.

Guard G2 also covers precedence. Injected bug: global before local.
**Deliverables**: `core/rust/src/metering/price.rs`; a documented example of the file format in the design note
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(metering): read prices from a local and a global prices.json`

## Step 3: Version the state, replace the USD baseline
**Goal**: A price change cannot move what an agent has spent, and an update cannot reset it.
**Implementation Logic**:
The state gets a version and a baseline that is a point in the transcript: number of requests before the start, and its time. Compaction calls compare by time. For an agent with a 0.5.0 state, only calls after its first event on the new binary count: 0.5.0 never charged the earlier ones, and charging them at once took an agent from 0 to 132 % without new work. A state without a version keeps limits, raises, timers and its USD offset until the agent ends; both 0.5.0 key lists are accepted. The new state goes into a place of its own, for example `.harness/state/<agent>.json`, and the old `<agent>.json` stays as it is. A 0.5.0 session that starts again puts its binary back until the next prompt of a newer session, and that binary is silent about a state it cannot read. Probed on the 0.5.0 binary: with one key added to `<agent>.json`, an agent at 220 % of its budget is neither told nor stopped, and the file is left unchanged. With the new state elsewhere, 0.5.0 stops it: from the old state of an agent it started, or from brief and transcript of an agent C1 started. The new state wins where both exist, and an old state counts only where there is no new one. Limit: an agent that is continued while 0.5.0 is back gets its whole budget again from that point, until the newer binary returns.

Spend is never below zero, because a 0.5.0 offset can contain fallback prices. A baseline beyond the end of the transcript is treated as its end.

Reuses `parse_state`, `dump_state`, `handle_locked`, `Picked.n`. Guard G4, two new golden scenarios: an update resets or silences a running agent; the baseline is kept in USD again. The first scenario also holds an old state beside a newer one, as 0.5.0 leaves it. It also holds a compaction call from before the update, which is not charged. Injected bugs: the version key is required; the earlier compaction call is charged; the amount at the start is stored; the old state wins over the new one.

Confirm, once: start an agent on the new binary, answer some events with the 0.5.0 binary, then return to the new one. 0.5.0 stops the agent at its limit, the new state is byte for byte the same, and limits, raises and spend go on from it.

Confirm result (2026-12-31, temporary home and lab, the released 0.5.0 macOS binary): an agent started on the new binary was at 0.60 of USD 1.00. The 0.5.0 binary made a state of its own, counted the whole transcript and stopped the agent at 1.70 of USD 1.00. The new state was byte for byte the same. Back on the new binary, a raise given while 0.5.0 ran was applied to the 1.70 spent (limit USD 3.70), from the same start point. The script is deleted.
**Deliverables**: `core/rust/src/budget.rs` (`St`, `parse_state`, `dump_state`); two scenarios in `scripts/golden_hooks.py`
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(budget): keep the baseline as a point in the transcript`

## Step 4: Show and enforce with an unknown cost
**Goal**: An agent and its lead see what is known, and limits act on that.
**Implementation Logic**:
Notes show tokens and "cost unknown". The USD limit applies to the priced part; time and request limits are unchanged. Every sum over costs has an explicit unknown result.

Reuses `fields` and the notice schedule. Guard G3, new golden scenario with its own price file in the scenario's temporary home: unknown shown or enforced as zero. Injected bug: unknown added as 0.
**Deliverables**: `core/rust/src/budget.rs` (`fields`, notes); one scenario in `scripts/golden_hooks.py`
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(budget): show tokens and an unknown cost in budget notes`

## Step 5: Review the replaced scenarios
**Goal**: No behaviour changed without a named cause.
**Implementation Logic**:
Confirm: compare old and new results of every scenario replaced in this release and name the cause of each difference below. The diff against `db11949` edits no recorded result, it only removes and adds whole scenarios.

Result 5 (2026-12-31). Compared with the recorded results at `db11949`, and at `6cbb5c9` for the three `token_records` scenarios, which the leaf before this one added. Every replaced scenario has the suffix `_v1`. The comparison script is deleted.

| Replaced scenario | Difference | Cause |
|---|---|---|
| `notes_ceiling_halt`, `role_defaults`, `dispatch_raise`, `concurrent_dispatch`, `time_budget_crossing`, `token_records_running`, `token_records_compaction`, `profile_missing`, `profile_is_a_folder`, `profile_bom`, `profile_other_plugin`, `profile_aliases_other_plugin` | State file only: the place, the version and the baseline keys. The other values are equal | Step 3 |
| `token_records` | State file, and `used` 0.005126 is now 0.004666, so `which` is `time` | Step 3; step 1: a `<synthetic>` record without tokens was charged USD 0.00046 (23 estimated output tokens at the Opus 5.5 fallback) and now costs nothing |
| `unreadable_values` | State file, and `used` 0.602008 is now 0.600008, in `used_at` of the raise too | Step 3; step 1: the request with an unreadable model name was charged USD 0.002 at the fallback and is now unpriced |

New scenarios: `state_of_0_5_goes_on` and `baseline_is_a_point` (G4), `unknown_is_not_zero` (G3).

Guards as seen failing: G2 on the restored fallback, on `<` for `<=` at `from`, on a kept URL path and on global before local; G3 on an unknown cost added as 0; G4 on a required version key, on the earlier compaction call charged, on the amount stored as baseline and on the old state winning.
**Deliverables**: this file, table of replaced scenarios and causes above
**Consistency Checks**: `! grep -q '^Result 5: pending' __roadmap__/usage_metering_c1/budgets/budget_and_prices.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): name the cause of each replaced scenario`

## Attack before the merge

Another agent attacked the stored formats and sums (2026-12-31): 705 price comparisons, 120 random event sequences, 120 updates from 0.5.0 during a run and 90 races gave no wrong figure. The `null` figures in `harness.jsonl` stay. Fixed afterwards: one short read of a transcript lowered the saved start point for good, so everything before the start was charged (2.20 of USD 1.00 instead of 0.20); `baseline_is_a_point` now holds that case and was seen failing with the line back. A `prices.json` row whose `endpoint` is not a host name or `*` never matched in silence; it is now skipped, and the `end` record names the file and row of everything left out. The user documentation now shows the note with an unknown cost and says how to price an endpoint.

Hook time after the fixes, quietest pair on a transcript of about 1,000 requests: resumed 7.2 ms for 0.5.0 and 8.2 ms now, cold 91.7 and 103.9 ms. A resumed call is mostly process start (about 6 ms); reading the resume point takes 0.55 ms, pricing every request 0.14 ms and reading the price files 0.005 ms, so no price cache was added.
