# A newer binary installs at the next prompt

**Goal**: After a plugin update inside a running session, the next prompt installs the shipped binary, so budgets and the git guard stay on.
**Pre-conditions**:
- [ ] The two measurements of `token_records` are done
- [ ] A 0.5.0 package and a higher-versioned test package exist for macOS and Windows, made with `build_manifest.py --version`
**Success Gates**:
- ⬜ `[run]` `python3 -I plugins/murmuration-research/scripts/install_binary.py --selftest` passes with guard G6, which was seen failing on each injected bug
- ⬜ `[behavioral]` One prompt after the update, the installed binary reports the shipped version, on macOS and on Windows; budgets and git guard work
- ⬜ `[static]` It never installs an older version, and a refusal is told once
**References**: [R03 §4 C1, §5](../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Add the version rule
**Goal**: An installed binary only moves upwards, with one attempt per shipped version.
**Implementation Logic**:
- Versions compare as numbers. The version becomes part of the `.verified` stamp, also after a refusal (POSIX leaves no stamp today, Windows one without a version).
- A stamp without a version is tried once per shipped version. This also repairs what a 0.5.0 session puts back, since 0.5.0 rewrites the stamp without a version. The gap until the next prompt is a stated limit.
- The existing `--if-missing` hook row makes the check at each prompt; it stays cheap when nothing changed. A manifest without a version changes nothing.

Reuses `untried`, `put_binary`, `install`. Guard G6, extending the self-test: downgrade, no upgrade, a message at each prompt. Cases: older, equal, newer, no version, refused, 0.10.0 against 0.9.0. Injected bugs: versions compared as text; the refused version is dropped.
**Deliverables**: `core/python/install_binary.py` (`untried`, `put_binary`, self-test)
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/install_binary.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(install): install a newer shipped binary at the next prompt`

## Step 2: Free the self-test from the user's setup
**Goal**: A gateway or an own price file cannot make the installer refuse a good binary.
**Implementation Logic**:
`hook_selftest` sets endpoint and home for its child process. Today it inherits both, and later price rules would make its expected USD wrong on a gateway.

Guard G6 also covers: budgets off behind a gateway. Injected bug: the environment is passed on as it is.
**Deliverables**: `core/python/install_binary.py` (`hook_selftest`, self-test)
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/install_binary.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `fix(install): run the binary's self-test without the user's endpoint and prices`

## Step 3: Prove the update in a running session
**Goal**: The rule works in the real host, before anything is built on it.
**Implementation Logic**:
Confirm, live, on macOS and on Windows (`ssh bic-msi`, `Documents/scratch`): start a session with the 0.5.0 package, replace the package, send one prompt. Check the version, a budget note, the git guard, that no message repeats, that a running 0.5.0 executable on Windows does not block the replacement, and the repair after a 0.5.0 session starts again. Remove packages and scratch data afterwards.

Result 3: pending.
**Deliverables**: this file, results per system above
**Consistency Checks**: `! grep -q '^Result 3: pending' __roadmap__/usage_metering_c1/installer_update.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the live update from 0.5.0`
