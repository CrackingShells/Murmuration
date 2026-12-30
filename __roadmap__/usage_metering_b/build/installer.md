# Installer

**Goal**: The new binary is installed under its own name, checked without Python's hook, and its absence is announced.
**Pre-conditions**:
- [ ] The implementer's short plan (reused, moved, added and why) is accepted
**Success Gates**:
- ⬜ Installing beside a 0.4.5 install leaves `murmuration.exe` and its stamp byte-identical, and the reverse
- ⬜ The expected results were taken from today's Python hook and read against the design, not produced by the binary
- ⬜ `install_binary.py --selftest` passes from both vendored plugins
- ⬜ Without a usable binary `budget` exits 0 without output, the other hooks still run, and the message says that budgets are off, why, and that agents run without limits
**References**: [R01 §6](../../../__reports__/usage_metering/00-architecture_v1.md) — new name, no fallback; [design](../design_and_baseline.md) — installer, inventory

## Step 1: Install under a new name
**Goal**: An older session cannot put back a binary that calls the deleted hook.
**Implementation Logic**:
The name appears once in the installer. Everything that starts or checks the installed file follows. The old file belongs to older sessions.
**Deliverables**: `core/python/install_binary.py` (`install`), `plugins/murmuration-research/hooks/hooks.json`, `plugins/murmuration-software/hooks/hooks.json`, `CONTRIBUTING.md`, `scripts/e2e_family.py`, `.github/workflows/guard-binaries.yml` (`install_smoke`), `plugins/murmuration-software/README.md`
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/install_binary.py --selftest` (expected: PASS)
**Commit**: `feat(install): install the hook binary as murmuration-hooks.exe`

## Step 2: Check the binary against fixed results
**Goal**: The check outlives the Python hook.
**Implementation Logic**:
The same six events. Expected output, log kinds and hand-back file are data in the installer. A binary that cannot start gives a reason a person understands, for example on Alpine.
**Deliverables**: `core/python/install_binary.py` (`hook_selftest`, `selftest`)
**Consistency Checks**: `python3 -I plugins/murmuration-software/scripts/install_binary.py --selftest` (expected: PASS)
**Commit**: `refactor(install): compare the binary with fixed results`

## Step 3: Run without budgets where no binary runs
**Goal**: Agents work and the user knows that there are no limits.
**Implementation Logic**:
The launcher answers `budget` itself. The session start message covers macOS, Linux and Windows.
**Deliverables**: `core/python/install_binary.py` (`launcher_body`, the message in `main`)
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/install_binary.py --selftest` (expected: PASS)
**Commit**: `feat(install): run agents without budgets where no binary runs, and say so`

## Step 4: Bring the installation tests in line with the inventory
**Goal**: The guards of the inventory, each seen failing once.
**Implementation Logic**:
Continue the dispatch step of `install_smoke` to the ceiling with parallel calls, and run the install row once more with a damaged binary. Run the job's script locally on macOS with a local binary.
**Deliverables**: `.github/workflows/guard-binaries.yml` (`install_smoke`)
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `ci(guard-binaries): show one stop, and agents running without a binary`
