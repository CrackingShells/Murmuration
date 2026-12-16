# Newline rule on every script

**Goal**: `check_text_io.py` flags a text-mode write without `newline=` in any script, not only the hashed three.
**Pre-conditions**:
- [ ] `lab_files`, `lab_status_paths`, `budget_fixes`, `version_stamp` done (each fixed its own writes)
**Success Gates**:
- ✅ [run] `python3 -I plugins/murmuration/scripts/check_text_io.py` is clean and its `--selftest` passes: clean over 80 writes; selftest PASS (cc1ae02)
- ✅ [run] Mutation: removing one `newline=` from `lab_init.py` is flagged: flagged at lab_init.py:292
**References**: findings F1; `check_text_io.py` `_newline_findings`, `HASHED`

## Step 1: Widen the rule
**Goal**: A future script that writes CRLF on Windows fails the check, which CI's Windows row runs.
**Implementation Logic**:
Apply `_newline_findings` to every script; update the docstring and the self-test (today it asserts `lab_init.py` is not flagged). `HASHED` stays only if something else still needs it.
**Deliverables**: `plugins/murmuration/scripts/check_text_io.py` (`check_source`, `selftest`)
**Consistency Checks**: `python3 -I plugins/murmuration/scripts/check_text_io.py` (expected: PASS)
**Commit**: `test(check_text_io): the newline rule covers every script`
