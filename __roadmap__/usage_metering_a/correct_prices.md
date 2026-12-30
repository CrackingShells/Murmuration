# Correct prices

**Goal**: Charge the three current models at list price, and make CI notice a wrong price.
**Pre-conditions**:
- [x] `python3 -I scripts/golden_hooks.py --check` passes on the untouched tree
**Success Gates**:
- ✅ The end records of the three `price_of_*` scenarios hold USD 1.10, 0.55 and 2.14 with `unpriced: 0`, from Python and from the binary. Removed after the release: they pinned the price table, see the knowledge-transfer note
- ✅ No recorded scenario of `core/tests/golden/` changed
- ✅ The `golden` job is red on a throwaway branch with Sonnet 5.6 output at 11, while `vendored` is green (CI run 52492607960)
- 🚫 A live agent's logged cost equals a separate sum over its transcript. Not met: the prices match, but the end record left out the last request (USD 0.0409 of 0.0440). Not a pricing fault, left to release C: see the knowledge-transfer note, point 1
**References**: [R01 §10.A](../../__reports__/usage_metering/00-architecture_v1.md) — prices and done-criteria

## Step 1: Give the recorded scenarios a temporary home
**Goal**: A developer's own configuration cannot change a scenario's result.
**Implementation Logic**:
Later releases read `~/.config/murmuration/`. Each scenario gets an empty home folder beside its temporary lab, outside the recorded files. The cargo build keeps the real home.
**Deliverables**: `scripts/golden_hooks.py` (`child_env`, `fire`, `run_scenario`)
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `test(golden): give the hooks of a scenario a temporary home folder`

## Step 2: Add the three models' prices and scenarios
**Goal**: The hook and `/lab-status` know the current models.
**Implementation Logic**:
Add one row per model to the three tables and keep the others. In Rust, one sorted table replaces the `match` of `row` and the list in `scan_sig`, so a model is written once. Each scenario has a different token count per rate, so any wrong rate changes the cost.
**Deliverables**: `core/python/budget.py` and `lab_status.py` (`PRICES`), `core/rust/src/budget.rs` (`PRICES`, `row`, `scan_sig`), `scripts/golden_hooks.py` and `core/tests/golden/budget.json` (`price_of_claude-opus-5-6`, `price_of_claude-sonnet-5-6`, `price_of_claude-fable-5-2`)
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `fix(budget): charge Opus 5.6, Sonnet 5.6 and Fable 5.2 at their own prices`

## Step 3: Run the scenarios in CI and require them for a release
**Goal**: A changed hook output stops the release.
**Implementation Logic**:
A `golden` job on every event, because `changes` does not look at `scripts/`. `commit_back` and `release` need it to succeed.
**Deliverables**: `.github/workflows/guard-binaries.yml` (`golden`), `CONTRIBUTING.md`
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `ci(guard-binaries): replay the recorded hook scenarios before a release`

## Step 4: Write the knowledge-transfer note
**Goal**: Release B starts with what this one learned.
**Implementation Logic**:
What differed from the brief, the results, and what release B must keep.
**Deliverables**: `__reports__/usage_metering/01-knowledge_transfer_v0.md`, `__reports__/usage_metering/README.md`
**Consistency Checks**: `test -f __reports__/usage_metering/01-knowledge_transfer_v0.md` (expected: PASS)
**Commit**: `reports(usage_metering): hand release A over to release B`
