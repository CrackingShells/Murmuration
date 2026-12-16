# Requirements and versioning docs

**Goal**: The READMEs say which Python name the plugin needs and what happens without it, and the maintainer docs describe the lockstep version.
**Pre-conditions**:
- [ ] Level 1 done
**Success Gates**:
- ✅ [static] Both READMEs' Requirements: `python3` is the name; how to get it per OS; `py.exe` with no Python and the Store stub count as none; restart the app (and a remote server) after installing; the async user-words failure is silent; budget and hand-back hooks run from `murmuration.exe` once installed: both READMEs (ac5c51b)
- ✅ [static] CONTRIBUTING Versioning and the README Maintainers bullet describe the stamped version: ac5c51b
- ✅ [static] F3's decision and F9's cause appended to the findings report: "0.3.3 decisions" (42bb3fe)
**References**: findings F3, F4, F7, F9; A3 report

## Step 1: Requirements and maintainer docs
**Goal**: A user knows what to install; a maintainer knows where the version comes from.
**Implementation Logic**:
Rewrite the Python paragraph of `README.md` and `plugins/murmuration/README.md` (no permanent-requirement wording, no talk of removal); fix the "budget and hand-back hooks error" sentence (F7); update CONTRIBUTING "Versioning" and README "Maintainers".
**Deliverables**: `README.md`, `plugins/murmuration/README.md`, `CONTRIBUTING.md`
**Consistency Checks**: `grep -n "known bug" README.md` (expected: PASS)
**Commit**: `docs(readme): say what needs python3 and what does not`

## Step 2: Decisions in the findings report
**Goal**: The record says what was decided and why.
**Implementation Logic**:
Append a "0.3.3 decisions" section to the findings report: F3 (Python needed for now, rows stay `python3`, why), F9's cause, F5 lockstep.
**Deliverables**: `__reports__/windows_install/live_windows_findings.md` (section "0.3.3 decisions")
**Consistency Checks**: `grep -n "0.3.3 decisions" __reports__/windows_install/live_windows_findings.md` (expected: PASS)
**Commit**: `reports(windows_install): record the 0.3.3 decisions`
