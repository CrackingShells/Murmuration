# Lab status and resume brief paths

**Goal**: `/lab-status` and the resume brief show lab paths with `/` on every OS, and the two scripts write LF.
**Pre-conditions**:
- [x] A3 approved (Eliott, 2026-12-15)
**Success Gates**:
- ✅ [run] `python3 -I plugins/murmuration/scripts/lab_status.py --selftest` and `resume_brief.py --selftest` pass on Windows: PASS, lab_status 2-5 s, resume_brief 1-2 s (0b8fa8c)
- ✅ [static] F9's cause recorded: `os.path.relpath` gives `\` on Windows; the puzzle "listed twice" is the self-test's own duplicate id in one file, by design: in the 0b8fa8c commit message
**References**: findings F9; A3 report

## Step 1: One path form in the reports
**Goal**: Every path the two scripts print is relative with `/`.
**Implementation Logic**:
`_shown(path, root)` in `lab_status.py` (relpath with `os.sep` replaced by `/`), used wherever a path reaches output (`scan_puzzles`, the claims scan, `report`'s wave note); `resume_brief.py` imports it for its wave-note line. Their text-mode writes (cache, `.gitignore`, self-test fixtures) get `newline="\n"`.
**Deliverables**: `plugins/murmuration/scripts/lab_status.py` (`_shown`, `scan_puzzles`, `report`), `plugins/murmuration/scripts/resume_brief.py` (`brief`)
**Consistency Checks**: `python3 -I plugins/murmuration/scripts/lab_status.py --selftest` (expected: PASS)
**Commit**: `fix(lab_status): show lab paths with / on every OS`
