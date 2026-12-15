# Budget note separator and Windows lock

**Goal**: The budget note's colgrep path has one separator, and parallel hooks take turns on Windows in the Python fallback as in the binary.
**Pre-conditions**:
- [x] A3 approved (Eliott, 2026-12-15)
**Success Gates**:
- ✅ [run] `python3 -I plugins/murmuration/scripts/budget.py --selftest` passes on Windows (4 concurrent hooks at the ceiling: one block): PASS 3/3, about 6 s (b4d501a)
- ✅ [run] With `MURMURATION_EXE` set to a Windows build, the same 4-way case against the binary gives one block: PASS 3/3; without `lock.lock()?` 3/5 runs fail
- ✅ [run] `cargo test` passes; the Python and Rust notes agree byte for byte for `C:\lab` and `/lab`: cargo test 7/7; notes compared for `C:\lab`, `C:\` and `/lab` (39a9427)
- ✅ [static] Lock timing measured (4 concurrent fallback hooks; sleep chosen from it), recorded in Progress: 4 hooks per batch, median: no lock 91-167 ms with 2-4 blocks in 30-48% of rounds; poll 1/5/20 ms 0.18-0.25 s, one block; `LK_LOCK` 3.3 s; binary 0.1 s; uncontended hook 70.4 against 71.2 ms. Chose 5 ms
**References**: findings F6, F8; `budget.rs` `handle` (`File::lock`)

## Step 1: One separator in the start note
**Goal**: `…\lab\__instrumenta__` on Windows, `…/lab/__instrumenta__` elsewhere.
**Implementation Logic**:
One small function per language, mirrored: the root's own separator (`\` when the root holds one, else `/`), trailing `/` and `\` stripped, then `__instrumenta__`. Self-test and Rust unit test for `C:\lab`, `C:\`, `/a/lab`, `/`.
**Deliverables**: `plugins/murmuration/scripts/budget.py` (`start_note`), `plugins/murmuration/rust/src/budget.rs` (`start_note`)
**Consistency Checks**: `cargo test --manifest-path plugins/murmuration/rust/Cargo.toml` (expected: PASS)
**Commit**: `fix(budget): one path separator in the start note`

## Step 2: Lock the agent state on Windows
**Goal**: The Python fallback serialises hooks on Windows, as `fcntl.flock` does elsewhere and `File::lock` does in the binary.
**Implementation Logic**:
In `locked`, when `fcntl` is missing use `msvcrt.locking` on byte 0 (non-blocking in a short sleep loop, so it blocks like `File::lock` without `LK_LOCK`'s one-second retries), `seek(0)` and unlock before close. The selftest's 4-way ceiling case takes the program as a parameter and runs again against `MURMURATION_EXE` (with `CLAUDE_PLUGIN_ROOT`) when set.
**Deliverables**: `plugins/murmuration/scripts/budget.py` (`locked`, `selftest`)
**Consistency Checks**: `python3 -I plugins/murmuration/scripts/budget.py --selftest` (expected: PASS)
**Commit**: `fix(budget): lock the agent state on Windows too`
