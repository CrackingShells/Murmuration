# Lab status on the query, boundary check in CI

**Goal**: `/lab-status` reads only `murmuration usage`, its own reader is gone, and CI keeps it from coming back.
**Pre-conditions**:
- [ ] `final_totals` and `policy_layer` are merged
**Success Gates**:
- ⬜ `[static]` `lab_status.py` has none of the functions listed in R03 section 4 (C2), Delete; its old cache file is no longer read or written
- ⬜ `[run]` `--selftest` of `lab_status.py`, `ledger.py` and `profile.py` pass
- ⬜ `[behavioral]` The boundary check fails on an injected violation in Rust and in Python, and the `vendored` CI job runs it
**References**: [R03 §4 C2, §8 decisions 1 to 4](../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Print the query's answer
**Goal**: The report comes from `ledger.query_usage`, which gains the new question.
**Implementation Logic**:
- The layout stays; each session line says whether it is final or live and whose USD figure it shows. An unknown cost says so, and a sum with an unknown part says that it is incomplete.
- The agent table says that it is a live count and need not add up to the final totals.
- Delete the old reader, its prices, its cache and its variable. `profile.py --selftest` loses the import of `lab_status.PRICES`.
- A missing or old binary gives a plain reason, not zeros.

Result 1: pending
**Deliverables**: `plugins/murmuration-research/scripts/lab_status.py`, `core/python/ledger.py`, `core/python/profile.py`
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/lab_status.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(lab-status): show final and live totals from the usage query`

## Step 2: Check the boundary in CI
**Goal**: A second reader or price table cannot return unseen.
**Implementation Logic**:
- Forbidden and allowed: R03 section 8, decision 4. An exemption names the function, not the file, and an exemption that no longer matches anything fails too.
- Reuse the scan and the exemption of tests in `scripts/check_core_generic.py`. Run it in the `vendored` job.
- Guard: its `--selftest` with one violation in Rust and one in Python.

Result 2: pending
**Deliverables**: `scripts/check_core_generic.py` or a file beside it, `.github/workflows/guard-binaries.yml`
**Consistency Checks**: `python3 -I scripts/check_core_generic.py` and its `--selftest` (expected: PASS)
**Commit**: `ci(metering): fail when code outside the module reads usage or holds a price`

## Step 3: Update what users read
**Goal**: Skills and READMEs describe what the command now shows.
**Implementation Logic**:
The `lab-status` skill, `murmuration-guide`, the READMEs and the persisted contracts in `CONTRIBUTING.md`. Say that an older session without a final total shows an unknown cost, and how a `*` row in `prices.json` changes that.

Result 3: pending
**Deliverables**: those files
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `docs(lab-status): describe final and live totals`
