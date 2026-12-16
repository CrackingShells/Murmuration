# Push, merge and release 0.3.3

**Goal**: The branch reaches `main` through a reviewed PR and CI cuts 0.3.3 after its `build(bin)` commit.
**Pre-conditions**:
- [x] `live_dev_copy` done (merged in #5)
- [x] A machine with GitHub credentials (Eliott's Mac pushed and opened #6; bic-msi pushed nothing)
**Success Gates**:
- ✅ [run] No `fixup!` subject in the pushed range; `cz check --rev-range main..HEAD` passes (#5 `commits` job passed, run 49720495273; #6 `commits` passed too)
- ✅ [run] PR green on 5 targets; `preview` prints 0.3.3 (#5: 5 `build` rows, 3 `install_smoke` rows, `preview`, `title`, `commits` all pass, run 49720495273; the log shows `murmuration 0.3.3` on every target)
- ✅ [run] After the merge: `build(bin)` with all 5 targets, binaries print `murmuration 0.3.3`, `chore(release): murmuration 0.3.3`, tag `v0.3.3`, GitHub Release (#5 merged as 423afe1, `build(bin)` c828864 with 5 targets, manifest 0.3.3; its push run 49722950917 failed in `release` at step 2, exit 141, `git log | head -20` under pipefail, nothing bumped; fixed by #6, df8d3c1; push run 49727505422 then passed: `build(bin)` c99f68c, `chore(release): murmuration 0.3.3 [skip ci]` 5367f10, annotated tag `v0.3.3` 9de2901, Release https://github.com/CrackingShells/Murmuration/releases/tag/v0.3.3)
- ✅ [behavioral] Installed from Nest on Windows: data `murmuration.exe --version` prints 0.3.3 (bic-msi, `claude plugin marketplace update cracking-shells`, then `claude plugin update murmuration@cracking-shells --scope project` in `mm_live`: 0.3.2 to 0.3.3; one headless `claude -p` turn ran SessionStart; the data dir's `murmuration.exe --version` printed `murmuration 0.3.3`)
**References**: CONTRIBUTING lanes (Reviewed PR); writing-release

## Step 1: Autosquash, push, PR
**Goal**: A clean range, reviewed.
**Implementation Logic**:
`git fetch`, then `GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash main` (local `main`: it holds 0e11106, the unpushed merge of `live_session`, and a rebase onto `origin/main` would flatten that merge into the branch); push `main` first if its lane allows, else the PR carries 0e11106 too. Checked on 2026-12-15 in a throwaway worktree: the autosquash leaves no `fixup!`, the tree is unchanged and `cz check` passes; rename the branch to `fix/windows-0-3-3`; if the rebase rewrote commits, update the short SHAs cited in `__reports__/windows_install/live_windows_findings.md` ("0.3.3 decisions") and in the A3 leaves' gate evidence, matching each by its subject (`git log --format='%h %s' origin/main..HEAD`), in a `fixup!` of the commit that wrote them, autosquashed again; `git push --force-with-lease`; open the PR titled `merge(windows_install): fix the Windows findings of 0.3.2 (F1-F9)` with the body saying why; Eliott merges once green.
**Deliverables**: the PR; the merge commit on `main`
**Consistency Checks**: `git log --format=%s main..HEAD | grep -c "^fixup!"` (expected: FAIL)
**Commit**: `merge(windows_install): fix the Windows findings of 0.3.2 (F1-F9)`

## Step 2: Release and install check
**Goal**: 0.3.3 released and seen installed.
**Implementation Logic**:
Watch the push run (no polling), check the bot commits, tag and Release, install from Nest on Windows, record it.
**Deliverables**: Progress rows of this campaign's READMEs
**Consistency Checks**: `git rev-parse -q --verify refs/tags/v0.3.3` (expected: PASS)
**Commit**: `rdm(windows_install): record the 0.3.3 release and the install from Nest`
