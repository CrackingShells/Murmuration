# A newer binary installs at the next prompt

**Goal**: After a plugin update inside a running session, the next prompt installs the shipped binary, so budgets and the git guard stay on.
**Pre-conditions**:
- [x] The two measurements of `token_records` are done
- [x] A 0.5.0 package and a higher-versioned test package exist for macOS and Windows, made with `build_manifest.py --version`
**Success Gates**:
- ✅ `[run]` `python3 -I plugins/murmuration-research/scripts/install_binary.py --selftest` passes with guard G6, which was seen failing on each injected bug
- ✅ `[behavioral]` One prompt after the update, the installed binary reports the shipped version, on macOS and on Windows; budgets and git guard work
- ✅ `[static]` It never installs an older version, and a refusal is told once (a file that is held, or a Windows folder that denies writing, is no refusal: it is tried and told at each prompt)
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

Result 1: done. G6 failed on both injected bugs ("0.10.0 is above 0.9.0"; "a refused version is tried and told once"). Run once with the 0.5.0 package and test packages 0.6.0 and 0.7.0 (corrupted) on macOS: the prompt installs 0.6.0 and repairs what a 0.5.0 session start puts back; 0.7.0 is told once and the binary in place stays; with MURMURATION_EXE nothing changes. Nothing to do at a prompt, 20 alternating runs each, load average 33: median 59 ms before, 51 ms after (no measurable difference). Limit: once a version is refused, a session with an older one does not repair a 0.5.0 binary before its own session start, which keeps each refused version from being retried at every prompt.

## Step 2: Free the self-test from the user's setup
**Goal**: A gateway or an own price file cannot make the installer refuse a good binary.
**Implementation Logic**:
`hook_selftest` sets endpoint and home for its child process. Today it inherits both, and later price rules would make its expected USD wrong on a gateway.

Guard G6 also covers: budgets off behind a gateway. Injected bug: the environment is passed on as it is.
**Deliverables**: `core/python/install_binary.py` (`hook_selftest`, self-test)
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/install_binary.py --selftest` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `fix(install): run the binary's self-test without the user's endpoint and prices`

Result 2: done. G6 failed with the environment passed on as it is. A binary built from these sources passes the self-test under the new environment, also with an empty PATH, so no step needs a Python that a changed HOME could break.

## Step 3: Prove the update in a running session
**Goal**: The rule works in the real host, before anything is built on it.
**Implementation Logic**:
Confirm, live, on macOS and on Windows (`ssh bic-msi`, `Documents/scratch`): start a session with the 0.5.0 package, replace the package, send one prompt. Check the version, a budget note, the git guard, that no message repeats, that a running 0.5.0 executable on Windows does not block the replacement, and the repair after a 0.5.0 session starts again. Remove packages and scratch data afterwards.

Result 3: done, with one expectation not met on Windows. One headless `claude` session per system (`-p` with stream-json input, haiku, both plugins through `--plugin-dir`, own data folder), started on the 0.5.0 package, which was then replaced in place by a 0.5.99 build of this branch, followed by `/reload-plugins`. `claude plugin update`, with its new cache folder, and the interactive screen were not tried.
- macOS (Claude Code 2.1.316), live: the reload alone leaves 0.5.0; one prompt installs 0.5.99 without a message. Budget notes, the stop at 150 % and the git guard work before and after, also for a background agent started under 0.5.0. Two more prompts add no message and no reinstall. A 0.5.0 session start puts 0.5.0 back and the new session's next prompt repairs it. A 0.5.100 with a wrong hash is told once by each plugin, 0.5.99 stays, budgets and guard on.
- Windows (2.1.347, built on the host), live: the same results, the plain one-prompt case in a second session. Not met: a running 0.5.0 executable does block the replacement. While a process held the installed `.exe`, each of two prompts showed a `PermissionError` message from each plugin and 0.5.0 stayed; the prompt after the process ended installed 0.5.99. The message said that a later session replaces the file, though the next prompt does; the wording was corrected after this test. A hook process normally ends within its own event, so this takes a hook running at that instant or a stuck one.
- Data folder that cannot be written, not live (the hook command of hooks.json run directly): on macOS an installed 0.5.0 stays silently; on Windows (write denied by ACL, which `os.access` does not see) the message returns at each of three prompts. With nothing installed, both tell at each prompt.
- Seen on Windows: the start note of one background agent under 0.5.0 gave the default limit, later notes and the stop its own. This needs no update: the 0.5.0 binary alone gives the default in a start note when the brief is not in the transcript yet, and the brief's limit when it is. That the brief was late in the live run was not observed directly.
- Nothing to do at a prompt, not live, 20 alternating runs each, median old and new: Windows 182 and 179 ms, repeated 192 and 185 ms; macOS 33 and 35 ms.
**Deliverables**: this file, results per system above
**Consistency Checks**: `! grep -q '^Result 3: pending' __roadmap__/usage_metering_c1/installer_update.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the live update from 0.5.0`
