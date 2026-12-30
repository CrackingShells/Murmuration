# Remove the Python hook

**Goal**: `budget.py` is deleted, and what only it guarded is guarded elsewhere first.
**Pre-conditions**:
- [x] Both reviews are accepted
**Success Gates**:
- ✅ Every row of the inventory for this leaf is done and was seen failing on its bug before the deletion
- ✅ `git grep -l "budget\.py" -- core scripts plugins .github '*.md' ':!__reports__' ':!__roadmap__' ':!__instrumenta__'` prints only `plugins/*/bin/manifest.json`, which CI rewrites when it builds the binaries (`CHANGELOG.md` and `__pondus__` are history too)
- ✅ Every script self-test, the recorded scenarios and the vendoring check pass
**References**: [R01 §7](../../../../../__reports__/usage_metering/00-architecture_v1.md) — the references to change; [design](../../../design_and_baseline.md) — inventory

## Step 1: Move the checks that only budget.py holds
**Goal**: No guard disappears with the file.
**Implementation Logic**:
The three Python rows of the inventory. The comparison of `/lab-status` with the hook needs a binary with `usage`: CI passes its own through `MURMURATION_EXE`, a checkout can do the same, and otherwise the shipped one is used.
**Deliverables**: `core/python/profile.py` (`selftest`), `core/python/handback.py` (`selftest`), `plugins/murmuration-research/scripts/lab_status.py` (`selftest`), `.github/workflows/guard-binaries.yml`
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/profile.py --selftest` (expected: PASS)
**Commit**: `test(profile): compare the readers that stay, not the Python budget hook`

## Step 2: Delete the Python hook
**Goal**: One implementation.
**Implementation Logic**:
Delete the file and every reference. `golden_hooks.py` runs a scenario with a budget step on the binary only; recorded files stay unedited.
**Deliverables**: `core/python/budget.py` (deleted), `core/python/run_hook.py`, `core/python/install_binary.py` (`SCRIPTS`), `core/python/build_manifest.py`, `scripts/vendor_core.py`, `scripts/golden_hooks.py`, `scripts/e2e_handoff.py`, `.github/workflows/guard-binaries.yml`, comments in `core/rust/src/`
**Consistency Checks**: `test ! -e core/python/budget.py` (expected: PASS)
**Commit**: `feat(budget): remove the Python budget hook`

## Step 3: Update the documentation
**Goal**: Users and maintainers read what is true.
**Implementation Logic**:
Budgets need the binary; the message where there is none; the binary's name; development with a local binary.
**Deliverables**: `CONTRIBUTING.md`, `README.md`, `plugins/murmuration-research/README.md`, `plugins/murmuration-software/README.md`
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `docs(budget): budgets run only from the Rust binary`
