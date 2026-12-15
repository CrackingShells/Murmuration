# Live session on a local dev copy

**Goal**: Murmuration from this branch runs live on Windows with `python3` reachable; the banner drops "known bug".
**Pre-conditions**:
- [ ] `verify` done
- [ ] Eliott restarted the Claude app (and its remote server) so `python3` is on the hooks' PATH
**Success Gates**:
- ⬜ [behavioral] SessionStart installs `murmuration.exe` silently; `murmuration.exe --version` prints the dev version
- ⬜ [behavioral] `/lab <question>` runs unaided; a typed prompt lands in `__statera__/user_words.md` with LF endings
- ⬜ [behavioral] Two or more parallel explorers with a small budget reach the ceiling: one block per batch, no hook error
- ⬜ [behavioral] `/lab-status` shows `/` paths; a resumed session shows the resume brief
- ⬜ [static] Observation report on running dev copies written
**References**: findings checklist; A3 report

## Step 1: Dev copy and the live checklist
**Goal**: The branch's code seen working, before anything is pushed.
**Implementation Logic**:
Build `murmuration.exe` with `MURMURATION_VERSION=0.3.3-dev`; copy the plugin to `~/Documents/scratch/mm_dev/plugin` with only that binary in `bin/` and a manifest from `build_manifest.py --expect-targets x86_64-pc-windows-msvc --version 0.3.3-dev`; a local marketplace; install at project scope in a fresh lab. Eliott runs the session; the results and hook durations go in Progress.
**Deliverables**: Progress row of this level's README
**Consistency Checks**: `test -f ~/Documents/scratch/mm_dev/plugin/bin/manifest.json` (expected: PASS)
**Commit**: `rdm(windows_install): record the live check of the 0.3.3 dev copy`

## Step 2: Observation report on dev copies
**Goal**: The friction of running a development version written down, for a later interlude.
**Implementation Logic**:
writing-reports, observation: what a dev copy takes (local marketplace, local binary, regenerated manifest), what breaks silently (Windows: a stale `bin/` means no budget or hand-back hooks; Python missing from the app's PATH), costs measured here, and a proposed scripted dev install.
**Deliverables**: `__reports__/windows_install/dev_copy_observation.md`
**Consistency Checks**: `test -f __reports__/windows_install/dev_copy_observation.md` (expected: PASS)
**Commit**: `reports(windows_install): what running a dev copy of the plugin takes`

## Step 3: Drop "known bug" from the banner
**Goal**: The banner says what is true after F1.
**Implementation Logic**:
Only if Step 1's gates pass: remove the CRLF "known bug" sentence from the root `README.md` banner; keep "Windows tested".
**Deliverables**: `README.md` (banner)
**Consistency Checks**: `! grep -q "known bug" README.md` (expected: PASS)
**Commit**: `docs(readme): drop the CRLF known bug from the banner`
