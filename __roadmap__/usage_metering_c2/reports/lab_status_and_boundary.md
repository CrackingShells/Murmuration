# Lab status on the query, boundary check in CI

**Goal**: `/lab-status` reads only `murmuration usage`, its own reader is gone, and CI keeps it from coming back.
**Pre-conditions**:
- [x] `final_totals` and `policy_layer` are merged
**Success Gates**:
- ✅ `[static]` `lab_status.py` has none of the functions listed in R03 section 4 (C2), Delete; its old cache file is no longer read or written
- ✅ `[run]` `--selftest` of `lab_status.py`, `ledger.py` and `profile.py` pass
- ✅ `[behavioral]` The boundary check fails on an injected violation in Rust and in Python, and the `vendored` CI job runs it
**References**: [R03 §4 C2, §8 decisions 1 to 4](../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Print the query's answer
**Goal**: The report comes from `ledger.query_usage`, which gains the new question.
**Implementation Logic**:
- The layout stays; each session line says whether it is final or live and whose USD figure it shows. An unknown cost says so, and a sum with an unknown part says that it is incomplete.
- The agent table says that it is a live count and need not add up to the final totals.
- Delete the old reader, its prices, its cache and its variable. `profile.py --selftest` loses the import of `lab_status.PRICES`.
- A missing or old binary gives a plain reason, not zeros.

Result 1: done. `lab_status.py` asks `ledger.query_usage`, which takes the folders, and holds no reader, price or cache (147 lines added, 629 removed). The report keeps its groups and agent table, gains one line per session (`final` or `live`, whose USD) and the totals' tokens, shows `unknown` or `incomplete` instead of the `+` mark, and gives the reason when the program cannot run. `profile.py --selftest` reads the Sonnet row from `metering/price.rs` for its `price_ratios` check. The self-test failed on each of six injected bugs (unknown shown as 0, an unmarked incomplete cost, an unmarked incomplete sum, worktrees not asked for, an unavailable program not handled, the below-the-folder mark lost), and the ratio check on a moved price. Compared once with 0.6.0 on one real project of 52 sessions, on this branch after the late-compaction fix, in temporary stores: the same sessions, groups and agent files. Every final session shows Claude Code's USD, as 0.6.0 did for a session with a record; the output tokens of the 47 final sessions equal their records' exactly. Two sessions with requests after their last record, which 0.6.0 showed at that record's USD, are now live and unknown; so are the three still open, which 0.6.0 priced at public prices. No endpoint is on record for any of them and there is no `*` row, so no agent row has a USD. By-agent output is higher than 0.6.0's (the live count estimates output where 0.6.0 took the recorded count) and above the final records' for final sessions. First run 1.9 s and 217 MB against 1.2 s and 48 MB; a later run 0.27 s and 33 MB against 0.14 s and 41 MB.
**Deliverables**: `plugins/murmuration-research/scripts/lab_status.py`, `core/python/ledger.py`, `core/python/profile.py`
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/lab_status.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(lab-status): show final and live totals from the usage query`

## Step 2: Check the boundary in CI
**Goal**: A second reader or price table cannot return unseen.
**Implementation Logic**:
- Forbidden and allowed: R03 section 8, decision 4. An exemption names the function, not the file, and an exemption that no longer matches anything fails too.
- Reuse the scan and the exemption of tests in `scripts/check_core_generic.py`. Run it in the `vendored` job.
- Guard: its `--selftest` with one violation in Rust and one in Python.

Result 2: done. `check_core_generic.py` runs both gates over `core/` and the plugins' own scripts and hooks, and the `vendored` job runs it with its `--selftest`. No function needed an exemption, so `EXEMPT` is empty; the self-test covers an exemption and a stale one. One violation injected into `usage.rs` and one into `lab_status.py` each failed the check, and both files were restored. Limit: it matches names and the shape of a price row in the text, so a name built at run time or a table written another way passes.
**Deliverables**: `scripts/check_core_generic.py` or a file beside it, `.github/workflows/guard-binaries.yml`
**Consistency Checks**: `python3 -I scripts/check_core_generic.py` and its `--selftest` (expected: PASS)
**Commit**: `ci(metering): fail when code outside the module reads usage or holds a price`

## Step 3: Update what users read
**Goal**: Skills and READMEs describe what the command now shows.
**Implementation Logic**:
The `lab-status` skill, `murmuration-guide`, the READMEs and the persisted contracts in `CONTRIBUTING.md`. Say that an older session without a final total shows an unknown cost, and how a `*` row in `prices.json` changes that.

Result 3: done. The `lab-status` skill, both plugins' `murmuration-guide`, the research README and `research-loop` skill, `core/README.md` and `CONTRIBUTING.md` (persisted contracts, the boundary rule). The skill says that a final record can hold calls no transcript has and may miss a compaction after it; so does the report.
**Deliverables**: those files
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `docs(lab-status): describe final and live totals`
