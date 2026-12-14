# Reminder: murmuration-win-0.3.3 (fix F1–F9 from the live Windows check)

Paste into macOS Reminders, list Murmuration. Filed 2026-12-15 by Claude on Eliott's request; no Reminders or `/scheduling-work` access from the Windows host, so it is a file. Source: `__reports__/windows_install/live_windows_findings.md`.

**Title:** murmuration-win-0.3.3: fix F1–F9 (Windows findings)
**After:** the Windows roadmap leaf `live_session` (its findings are the source)
**Ships as:** 0.3.3 (CI cuts it; no hand bump). Hashed files (`budget.py`, `handback.py`, `run_hook.py`, `rust/**`) need CI's `build(bin)` commit on `main` before the release.

## Fixes
| # | What | Done when |
|:--|:--|:--|
| F1 | Every file the Python scripts write is CRLF on Windows (`user_words.md`, `.ignore`, `settings.local.json`, `framing.md`, `wave-01.md`); a typed `\r\n` is stored as `\r\r\n` | Writers in `user_words.py`, `lab_init.py`, `lab_status.py`, `resume_brief.py` pass `newline="\n"` (or write bytes); `check_text_io.py`'s `newline` rule covers every script that writes, not only the hashed three; a typed `\r\n` round-trips |
| F2 | `lab_init.py --selftest` builds a `#!/bin/sh` fake `colgrep`; fails on Windows | Case skipped on `win32` or uses a `.cmd`/`.exe` stand-in |
| F3 | Without `python3` the binary never installs, so no budget or hand-back hooks | A decision, written down: exec the shipped `bin/x86_64-pc-windows-msvc/murmuration.exe` directly on Windows, or keep the Python install step and document it |
| F4 | An async UserPromptSubmit failure (no `python3`) shows no text; README should also name `py.exe` present with no Python installed | The README Requirements text covers it; the failure is not silent if the platform allows |
| F5 | `murmuration.exe --version` prints `0.1.0`, plugin is 0.3.x | The version string follows the release, or the README stops implying it does |
| F6 | Budget note mixes `\` and `/` in the colgrep path | One separator per path |
| F7 | README says budget and hand-back hooks error without `python3`; they run fine once the binary is installed | Text says so |
| F8 | `budget.py --selftest` fails on Windows: 4 concurrent hooks at the ceiling send 2 blocks (no lock in the Python fallback) | Fixed, or moot because the Python fallback is retired (`budget.py` and `handback.py` are due to retire; see the decision on the fallback); the binary's lock (`budget.rs:1027`) tested with parallel subagents on Windows |
| F9 | `lab_status.py --selftest` fails on Windows: puzzle paths use `\`, one puzzle looks listed twice | Cause found (test or product); `/lab-status` output checked on Windows |

## Also, in the same release
- Windows CI row runs `user_words`, `lab_init`, `lab_status`, `budget` and `handback` `--selftest` (not `install_binary`, which is POSIX-only).
- One more live session with `python3` reachable: SessionStart installs silently, a typed prompt lands in `user_words.md` with LF endings, `/lab` runs unaided, `/lab-status` works, a resumed session shows the resume brief.
- Then drop "known bug" from the README banner.
