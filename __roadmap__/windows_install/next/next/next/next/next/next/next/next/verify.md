# Verify the 0.3.3 diff

**Goal**: An agent that wrote none of it confirms each F-line against the code, by running it.
**Pre-conditions**:
- [ ] Level 2 done
**Success Gates**:
- ✅ [run] All script self-tests pass on Windows; `cargo test` and clippy clean: 7 script self-tests PASS in 63 s, `cargo test` 7/7, check_text_io clean (fixed-up HEAD). Clippy is not clean: 4 errors from before this branch (3 `unnecessary_sort_by`, 1 no-op `replace` in handback.rs:236); the Rust reviewer found no bug in them, declined here as unrelated to the Windows fixes
- ✅ [run] Mutations caught: a removed `newline=` flagged; the lock disabled gives 2 blocks; `--version` unstamped says unreleased; the seam test passes with no colgrep on PATH: all caught: `newline=` dropped is flagged; msvcrt lock off fails 14/17 runs, binary without `lock.lock()` 12/15 (races); unstamped prints `(unreleased build)`; the seam test passes with no colgrep and fails when the seam is bypassed; `.gitattributes` dropped from the append path fails
- ✅ [static] No duplicated helper; code idiomatic of its file (Grit conventions in the Rust): the verifier found no helper the new ones should reuse; the private `_shown` imported by resume_brief was renamed `shown_path`
- ✅ [static] Every CONFIRMED finding fixed (as a `--fixup` of its step) or recorded as declined with a reason: 8 findings: 6 fixed as fixups (`.gitattributes` not UTF-8, the LF pin stripping a typed `\r\n`, docs naming `.gitattributes`, check_text_io's write_text/fdopen/newline=None gaps, README's "with or without Python", CONTRIBUTING's rebuild case), 2 declined: a mixed-separator root keeps its separators (normalising would break POSIX names with `\`), and bare `open()` in budget's self-test matches that self-test
**References**: A3 report; each level-1 and level-2 leaf

## Step 1: Review, mutate, record
**Goal**: Findings with verdicts, fixed in the owning leaf.
**Implementation Logic**:
A fresh verifier gets the diff and the "Done when" lines, not the implementers' reports; the Rust conventions reviewer reads `budget.rs` and `main.rs`. The lead relays CONFIRMED findings to the owning implementer and commits each fix with `--fixup`. Verdicts go in this leaf's Progress row.
**Deliverables**: Progress row of `__roadmap__/windows_install/next/next/next/next/next/next/next/next/README.md`
**Consistency Checks**: `python3 -I plugins/murmuration/scripts/check_text_io.py` (expected: PASS)
**Commit**: `rdm(windows_install): record the 0.3.3 verification`
