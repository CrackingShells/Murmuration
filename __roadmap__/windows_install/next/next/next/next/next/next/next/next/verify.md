# Verify the 0.3.3 diff

**Goal**: An agent that wrote none of it confirms each F-line against the code, by running it.
**Pre-conditions**:
- [ ] Level 2 done
**Success Gates**:
- ⬜ [run] All script self-tests pass on Windows; `cargo test` and clippy clean
- ⬜ [run] Mutations caught: a removed `newline=` flagged; the lock disabled gives 2 blocks; `--version` unstamped says unreleased; the seam test passes with no colgrep on PATH
- ⬜ [static] No duplicated helper; code idiomatic of its file (Grit conventions in the Rust)
- ⬜ [static] Every CONFIRMED finding fixed (as a `--fixup` of its step) or recorded as declined with a reason
**References**: A3 report; each level-1 and level-2 leaf

## Step 1: Review, mutate, record
**Goal**: Findings with verdicts, fixed in the owning leaf.
**Implementation Logic**:
A fresh verifier gets the diff and the "Done when" lines, not the implementers' reports; the Rust conventions reviewer reads `budget.rs` and `main.rs`. The lead relays CONFIRMED findings to the owning implementer and commits each fix with `--fixup`. Verdicts go in this leaf's Progress row.
**Deliverables**: Progress row of `__roadmap__/windows_install/next/next/next/next/next/next/next/next/README.md`
**Consistency Checks**: `python3 -I plugins/murmuration/scripts/check_text_io.py` (expected: PASS)
**Commit**: `rdm(windows_install): record the 0.3.3 verification`
