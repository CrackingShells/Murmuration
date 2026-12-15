# Lab files: LF endings, .gitattributes, colgrep seam

**Goal**: The lab files the Python scripts write are LF on every OS and stay LF through a Windows clone; `lab_init`'s self-test runs on Windows.
**Pre-conditions**:
- [x] A3 approved (Eliott, 2026-12-15)
**Success Gates**:
- ✅ [run] `python3 -I plugins/murmuration/scripts/user_words.py --selftest` passes on Windows, including a typed `\r\n` stored as `\r\n`: PASS, 51 s (6deb71d)
- ✅ [run] `python3 -I plugins/murmuration/scripts/lab_init.py --selftest` passes on Windows; a lab it writes has 0 CR bytes: PASS in 0.75-0.88 s, 0 CR bytes across the lab (6deb71d, bffe4f4)
- ✅ [run] A lab committed with `core.autocrlf=true` and cloned again checks `__statera__/user_words.md` out LF: checked by hand: 0 CR with the block, 8 CR without (4ceb8b7)
**References**: `__reports__/windows_install/live_windows_findings.md` F1, F2; A3 report

## Step 1: LF writers
**Goal**: Every text-mode write in `user_words.py`, `lab_init.py` and `install_binary.py` (self-test transcript) writes `\n` as `\n`.
**Implementation Logic**:
Pass `newline="\n"` to each text-mode `open(..., "w"|"a")`, self-test writes included: `user_words.append_words` (also lab_init's question), `lab_init` `.ignore`, framing, wave note, settings. Python then stores a typed `\r\n` verbatim instead of `\r\r\n`. Self-test: a prompt with `\r\n` round-trips byte for byte, and a fresh lab has 0 CR bytes.
**Deliverables**: `plugins/murmuration/scripts/user_words.py` (`append_words`), `plugins/murmuration/scripts/lab_init.py` (`ensure_ignore`, `initialize`, `restore_settings`), `plugins/murmuration/scripts/install_binary.py` (`hook_selftest`)
**Consistency Checks**: `python3 -I plugins/murmuration/scripts/user_words.py --selftest` (expected: PASS)
**Commit**: `fix(scripts): write lab files with LF endings on every OS`

## Step 2: The lab pins its own files to LF
**Goal**: A lab cloned on Windows with `core.autocrlf=true` checks out LF, so appends never mix endings.
**Implementation Logic**:
One `ensure_block(path, mark, block)` (write the file, or append the marked block once, never again once the mark is there); `ensure_ignore` becomes a thin call to it and `ensure_gitattributes(root)` the other. The block (`# Murmuration lab: line endings`): `<store>/** text=auto eol=lf` for each of `STORES` and `__reports__`, and `.ignore` and `.gitattributes` themselves (`text eol=lf`). Runs on init and on the append path (`run`), so 0.3.2 labs get it. Self-test: fresh write, append to an existing `.gitattributes`, idempotent, 0 CR bytes.
**Deliverables**: `plugins/murmuration/scripts/lab_init.py` (`ensure_block`, `ensure_gitattributes`, `GITATTRIBUTES_MARK`, `GITATTRIBUTES_BLOCK`)
**Consistency Checks**: `python3 -I plugins/murmuration/scripts/lab_init.py --selftest` (expected: PASS)
**Commit**: `fix(lab_init): pin the lab's own files to LF in .gitattributes`

## Step 3: colgrep through one seam
**Goal**: The non-UTF-8 colgrep case runs on every OS without a shell-script stand-in on PATH.
**Implementation Logic**:
`colgrep_argv()` wraps `shutil.which` (returns `[path]` or `None`); `build_index` runs `colgrep_argv() + [...]`. The self-test swaps the seam for `[sys.executable, <fake_colgrep.py>]` (writes `b"\xff\xfe odd"` to stderr) and for `None` (absent), with no PATH changes. The colgrep-present cases normalise `relpath` to `/`.
**Deliverables**: `plugins/murmuration/scripts/lab_init.py` (`colgrep_argv`, `build_index`, `selftest`)
**Consistency Checks**: `python3 -I plugins/murmuration/scripts/lab_init.py --selftest` (expected: PASS)
**Commit**: `test(lab_init): fake colgrep through one seam, on every OS`
