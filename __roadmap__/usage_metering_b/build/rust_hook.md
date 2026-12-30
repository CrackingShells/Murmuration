# Rust hook

**Goal**: The budget hook never needs Python, and its counting code is a module of its own.
**Pre-conditions**:
- [x] The implementer's short plan (reused, moved, added and why) is accepted
**Success Gates**:
- ✅ `core/rust/src/metering/` has the three entry points of the design and uses nothing of `budget`, `handback` or `registry`
- ✅ No delegate variant is reachable from the budget code, by type
- ✅ `cargo test` passes and `golden_hooks.py --check` reports 0 differences with unedited recorded files
- ✅ Time per check and binary size are no worse than the baseline, within noise. Time: yes. Size: 669,888 bytes against 636,720 (5% more), accepted: about half is the `usage` command
- ✅ The report gives lines added and removed outside tests, new functions, and failed attempts removed
**References**: [R01 §10.B](../../../__reports__/usage_metering/00-architecture_v1.md) — the brief; [design](../design_and_baseline.md) — interface, delegated cases, inventory

## Step 1: Move the counting code
**Goal**: A pure move behind the entry points, still with the old behaviour.
**Implementation Logic**:
Move price, reader, resume point and context size. Coordinator messages come back as picked messages; `budget.rs` interprets them. The resume format number goes up. The reader test moves with the code.
**Deliverables**: `core/rust/src/metering/mod.rs` (`agent_usage`, `context_size`, `Usage`), `core/rust/src/metering/price.rs`, `core/rust/src/metering/transcript.rs`, `core/rust/src/metering/resume.rs`, `core/rust/src/budget.rs`
**Consistency Checks**: `cargo test --quiet --manifest-path core/rust/Cargo.toml` (expected: PASS)
**Commit**: `refactor(metering): move usage counting out of the budget hook`

## Step 2: Give every delegated case a result
**Goal**: The binary answers every budget event itself.
**Implementation Logic**:
Follow the table of the design. Check each row against what the Python hook does today and report a row that would change a normal case instead of implementing it. Panic and thread failure end silently for `budget` only.
**Deliverables**: `core/rust/src/budget.rs`, `core/rust/src/hook.rs`, `core/rust/src/main.rs` (`run_hook`), `core/rust/src/metering/`
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(budget): answer every event in Rust, without the Python hook`

## Step 3: Print usage as JSON
**Goal**: A Python tool can ask for the cost the hook charges.
**Implementation Logic**:
Same reader, whole file, totals per model. No second way to count.
**Deliverables**: `core/rust/src/main.rs` (`usage` subcommand), `core/rust/src/metering/mod.rs` (`transcript_usage`)
**Consistency Checks**: `cargo test --quiet --manifest-path core/rust/Cargo.toml` (expected: PASS)
**Commit**: `feat(metering): print a transcript's usage as JSON`

## Step 4: Bring the tests in line with the inventory
**Goal**: The guards of the inventory, each seen failing once.
**Implementation Logic**:
Extend and cut the existing reader test; `unreadable_values` takes the place of `malformed_stdin_budget`. Inject one plausible bug per guard, note the message in the inventory, remove the bug.
**Deliverables**: `core/rust/src/metering/transcript.rs` (tests), `scripts/golden_hooks.py`, `core/tests/golden/profile_states.json`, `core/tests/golden/budget.json`
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `test(metering): keep one guard per behaviour of the reader`
