# Gap analysis: windows_install — the 0.3.3 Windows fixes (A3)

## Problem statement
The live Windows check of 0.3.2 found nine defects (F1–F9). None of the campaign's leaves owns them: `live_session` was written to observe a working install, not to repair one. Its last gate (the README banner) cannot close while F1 is open, so the campaign needs a node that fixes F1–F9 and closes that gate. Reminder: `reminder_murmuration-win-0.3.3.md`.

## Evidence
- `live_windows_findings.md` (2026-12-14) holds F1–F9 and the raw runs.
- Re-run on 2026-12-15, on this Windows host (Python 3.13.18, 0.3.2 sources at 0e11106):

  | Self-test | Result | Time |
  |:--|:--|--:|
  | `user_words` | fails: a typed `\r\n` comes back CRLF-mangled | 0.9 s |
  | `lab_init` | fails: the fake `colgrep` is a `#!/bin/sh` file | 0.1 s |
  | `lab_status` | fails: paths come back with `\` | 0.1 s |
  | `budget` | fails: two blocks where one is due, and `WinError 32`/`WinError 2` on `os.replace` in the in-process parallel case; both come from the missing lock | 2.4 s |
  | `handback` | passes | 1.4 s |
  | `resume_brief` | passes | 1.7 s |
  | `build_manifest` | passes | 0.4 s |
  | `check_text_io` | passes | 0.1 s |

- CI's Windows row runs only `check_text_io` and `cargo test` (`guard-binaries.yml:106-110`).

## Root cause
- The scripts were written and tested on macOS and Linux. On Windows, text-mode writes without `newline=` turn every `\n` into `\r\n`. `os.path.relpath` returns `\`. `fcntl` is absent, so `budget.py` takes no lock. Test fakes were shell scripts.
- CI could not show any of it, because the Windows row runs none of the self-tests.
- `--version` comes from `Cargo.toml`, which no release touches. Release bumps run after the build.

## Impact assessment
- **Scope.**
  - In: F1–F9, the Windows CI row, one live session on a local dev copy, and the banner.
  - Out: retiring the Python fallback, a `python3`/`python` launcher (both decided below), and `install_binary --selftest` on Windows: its stand-in is the POSIX-only launcher.
- **Dependencies.**
  - `budget.py`, `budget.rs` and `main.rs` are hashed, so CI's `build(bin)` must land on `main` before 0.3.3 is cut.
  - `.gitattributes` in labs and the `version` key in `bin/manifest.json` change persisted contracts, which puts the change in the Reviewed PR lane.
- **Risk.**
  - Without the fix, every Windows lab mixes CRLF and LF.
  - `/lab-status` shows `\` paths.
  - The Python fallback can send two ceiling blocks or crash on `os.replace`.
  - The binary's version never matches the release.

## Proposed solution
`W/next/`: four parallel leaves on disjoint files, then an integration level, verification, a live check, and the push. Decisions with Eliott on 2026-12-15:
- **F3.** Python is needed for now, as a transient state. The rows stay `python3`: A2 holds, and a `python`/`py` fallback was weighed and left out.
- **F5.** Lockstep: CI stamps the next release's version into the binary, and `release` fails closed if it differs.
- **F1.** Labs also pin their own files to LF in `.gitattributes`.
- **F2.** A seam for colgrep, not a per-OS stand-in.

## Recommendations
1. Implement as in the A3 nodes. Agents own disjoint files, and a fresh verifier runs mutation checks.
2. Keep the Python-retirement decision for the next cycle. F8's lock fix keeps the fallback correct until then.
3. Make dev copies of the plugin easy to run (observation report to follow, in `live_dev_copy`).
