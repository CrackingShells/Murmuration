# Live Windows check of Murmuration 0.3.2: findings (2026-12-14)

Leaf: `__roadmap__/windows_install/next/next/next/next/next/live_session.md`. The reminder named 0.3.0; Nest now serves 0.3.2 (commit 1baf803), so that is what was tested.

## Verdict
**Partial.** The install, the binary and the Rust hooks work on Windows. A full interactive session (`/lab`, a real subagent dispatch, a typed prompt) was **not** observed, so the README banner is **not** flipped. Two real bugs were found (F1, F2) and one gap in the Python-less experience (F3).

## Machine
Windows 11 Pro 10.0.26300, reached through the Claude desktop app's remote host. Claude Code 2.1.345 (the app's `ccd-cli`). `core.autocrlf=true` from `C:/Program Files/Git/etc/gitconfig`. **No Python at all**: no `python3`, no `python`, and `py.exe` exists but `py --list` reports "No installed Pythons found". No Store stub in `WindowsApps`. This is the README's "no real `python3`" case, and it is probably what a plain work PC looks like.

## What was observed
Scratch folders under the session scratchpad: `lab1`, `lab2`. Raw event logs: `run1_nopython.jsonl`, `run2_py.jsonl` there.

| Gate | Result | How |
|:--|:--|:--|
| Install from Nest | **Pass.** `claude plugin marketplace add https://github.com/CrackingShells/Nest.git`, `claude plugin install murmuration@cracking-shells --scope project`: cache `0.3.2`, `gitCommitSha 1baf803` | CLI |
| Cached tree line endings (`autocrlf=true`) | **Pass.** 0 CR bytes in 8 sampled files (`budget.py`, `handback.py`, `run_hook.py`, `main.rs`, `hooks.json`, `explorer.md`, `lab/SKILL.md`, `manifest.json`); `.gitattributes` `eol=lf` held | `tr -cd '\r'` |
| SessionStart installs the binary, no launcher note | **Pass, with a real `python3` on PATH.** `bin/murmuration.exe` (540672 bytes, sha256 `26b421d6…8447d`, equal to `manifest.json` for `x86_64-pc-windows-msvc`) and `bin/murmuration.exe.verified` (stamp records python 3.14.11 and the three script hashes). Hook outcome `success`, no output | headless `-p` run (hooks fire before the model call) |
| Without a real `python3` | **Matches the README.** SessionStart: `Error occurred while executing hook command: Executable not found in $PATH: "python3"`, outcome `error`, exit 1, session continues. UserPromptSubmit: outcome `error`, exit 1, **empty output**. No `bin/` is created. The Store-stub case (exit 9009) could not be tried: the stub is absent here | headless run |
| `budget` from the binary | **Pass.** SubagentStart for `murmuration:explorer` printed the budget note (USD 3.00 / 20 min role default), wrote `.harness/a1.json` and a `start` row in `harness.jsonl` | `murmuration.exe budget`, event JSON on stdin, as Claude Code spawns it |
| `handback` from the binary | **Pass.** SubagentStop saved `__statera__/handbacks/murmuration-explorer-a1.md`, text verbatim incl. `épiplexité — 日本語` (`bytes=39`), exit 0, LF endings | same |
| `/lab` init | **Pass** by hand-running `lab_init.py` with the heredoc `/lab` uses (all stores, `.ignore`, `user_words.md`, `wave-01.md`, deny rules) | portable Python |
| Typed prompt lands in `user_words.md` | **Lands, but with CRLF: F1** | `user_words.py` with a UserPromptSubmit event |

## What was not observed, and why
- **No live interactive session.** `start_session` refuses this host ("this is a Windows host; start_session cannot place a session there yet"). The standalone `ccd-cli` is "Not logged in": the app injects auth, a child process cannot use it. So `/lab` as a slash command, a real `Agent` dispatch, PostToolUse / PostToolBatch / PreToolUse(Agent) hooks and the live handback were driven by hand with synthetic events, not by Claude Code.
- **A live session with `python3` on the app's PATH.** Settings `env.PATH` does not help (hook command lookup uses the launching process's PATH; tried in `lab2`), and a copy of a portable Python into `~\.cargo\bin` (a directory already on PATH) was declined, so no session could pass `/lab` or `user_words` here. To finish: install Python 3 (Store or python.org plus a `python3` alias), restart the app, then run the checklist below.

## Findings
**F1 (medium). `user_words.py` writes CRLF on Windows; "verbatim" does not hold.** `append_words` opens the file `"a", encoding="utf-8"` with no `newline=`, so every `\n` becomes `\r\n`. A one-line prompt gets CRLF around it; a typed `\r\n` is stored as `\r\r\n` (observed: `crlf one\r\r\ncrlf two`). `lab_init.py` writes the first question through the same path. The `check_text_io` `newline` rule only covers `budget.py`, `handback.py`, `run_hook.py`. `python3 scripts/user_words.py --selftest` **fails on Windows** (`typed words\r` is not `typed words`), and the Windows CI row does not run it. Fix: `newline=""` or `"\n"` on every write of lab files in `user_words.py` (and check `lab_init.py`, `lab_status.py`, `resume_brief.py`); extend the `newline` rule of `check_text_io.py` to all scripts that write; run `user_words.py --selftest` and `lab_init.py --selftest` in the Windows CI row.

**F2 (low). `lab_init.py --selftest` fails on Windows.** The "colgrep output that is not UTF-8" case builds a fake `colgrep` as a `#!/bin/sh` file with no extension; on Windows `shutil.which` does not find it, so the assertion at `lab_init.py:449` reads `colgrep is not installed`. A test problem, not a product bug. Fix: skip the case on `win32` or write a `.cmd`/`.exe` stand-in.

**F3 (medium, design). Without `python3` there is no way for the binary to install, and so no budget or hand-back hooks.** Observed: the SessionStart failure, and that `bin/` is never created. Predicted, not observed: the eight `murmuration.exe` hook rows then exec a missing file on every Agent dispatch and tool batch. The README says the hooks "stay off", and the real behaviour needs a live check. Consider on Windows execing `${CLAUDE_PLUGIN_ROOT}/bin/x86_64-pc-windows-msvc/murmuration.exe` directly (it ships in the plugin), so budget and hand-back need no Python; keep the data-dir copy for the hash check.

**F4 (low). Python-less UserPromptSubmit error is empty.** SessionStart names `python3`; UserPromptSubmit shows a bare failure. The README's Requirements text could also mention the third case seen here: `py.exe` present with no Python installed.

**F5 (low). `murmuration.exe --version` prints `murmuration 0.1.0`** while the plugin is 0.3.2. The version string is not tied to the release.

**F6 (nit). Mixed separators in the budget note:** `…\lab1/__instrumenta__` in the suggested colgrep path. Harmless on Windows.

**Not a finding but worth knowing:** Settings `env.PATH` does not reach hook command lookup.

## Fix reminder for the next patch (0.3.3)
- F1 (CRLF in `user_words.md`) and its CI coverage: the one that changes behaviour.
- F2 (selftest skip), F4 (README Requirements wording), F5 (version string), F6 (separator).
- Decide F3.
- The hardening list in `kt_windows_install.md` (Open Questions) is still open from the 0.3.1 reminder; this note found no evidence either way.

## Checklist to finish live (needs `python3` on PATH, app restarted)
1. New project folder; `claude plugin install murmuration@cracking-shells --scope project`; start a session; `/lab <question>`.
2. `~/.claude/plugins/data/murmuration-cracking-shells/bin/` holds `murmuration.exe` and `murmuration.exe.verified`.
3. Dispatch one `murmuration:explorer` with `Budget: USD 0.30`; check a file under `__statera__/handbacks/`, a `start` and a `stop`/check row in `__statera__/harness.jsonl`, and no hook errors in the transcript.
4. Type a prompt: it lands in `__statera__/user_words.md` (with LF endings once F1 is fixed).
5. Then flip the README banner, `plugins/murmuration/README.md` and `plugin.json` `description`.

## Addendum (2026-12-14, after Eliott authorized `uv`)
- Installed `uv` 0.13.15 (`~\.local\bin\uv.exe`) and `uv python install 3.13 --default`: CPython 3.13.18 with `python3.exe` shims in `~\.local\bin`, added to the user PATH by `uv tool update-shell`. Running apps keep the old PATH until restarted.
- With that Python (not the embeddable build), after deleting `bin/murmuration.exe` and its stamp, a fresh SessionStart reinstalled both silently: hook `success`, stamp records python 3.13.18, binary sha256 still `26b421d6…8447d`.
- F1 and F2 reproduce unchanged on 3.13.18 (`user_words.py --selftest`, `lab_init.py --selftest` both exit 1).
- The live checklist above now only needs the Claude desktop app restarted, so that new sessions see `python3`.

## Live session result (2026-12-14, 23:35 JST; session 05f9cc5f, folder `~/Documents/scratch/mm_live`)
Started by Eliott from the app's New session on this host. Full report written by that session: `mm_live/__reports__/live_report.md` (not copied here). **`python3` was again not on the hook PATH**, so SessionStart and UserPromptSubmit failed; `murmuration.exe` was already in the data dir from the headless run at 23:14, so every binary hook ran.

| Hook | Live result |
|:--|:--|
| SessionStart `install_binary.py` | error, non-blocking: `Executable not found in $PATH: "python3"` (exact text matches the headless run) |
| UserPromptSubmit `user_words.py` (async) | error, exit 1 on all 3 prompts, **no text at all** (async path drops it): the typed prompts did not land in `user_words.md` |
| SubagentStart `budget` | ok, 179 ms, note with `Budget: USD 0.30`, `Time: min 3` read from the brief; `start` and `named` rows |
| PreToolUse `SubagentHandback` `handback` | ok: denied the first hand-back as designed (`deny` row, `.denied` marker) |
| PostToolUse `SubagentHandback` `handback` | ok: `handbacks/murmuration-explorer-a0be31eb.md`, `status=delivered`, `bytes=652` |
| SubagentStop `budget` | ok: `end` row (USD 0.07163 of 0.30, 16 s of 3 min) |
| PostToolUse / PostToolBatch | no error; silent (no transcript record) |

So the second gate of `live_session.md` is observed live: budget and hand-back ran from the binary on Windows, no binary-hook error. The `user_words` gate failed live for lack of `python3`.

### Why `python3` was missing again
The session ran under the app's remote `server.exe` pid 3592, started 14:40, before `uv` put `~\.local\bin` on the user PATH (about 23:10). A newer `server.exe` (pid 7652, 23:30) existed but the session's CLI (pid 12752) is a child of 3592. Probably that stale process environment; not proven. To fix: end the old remote server (disconnect the app fully, or sign out and in), then start a new session. I did not stop it: this working session runs under it.

### New or sharpened findings
- **F1 widens.** All files the Python scripts write are CRLF on Windows, not only `user_words.md`: `.ignore`, `.claude/settings.local.json`, `__design__/framing.md`, `__statera__/wave-01.md` (41 CR = 41 LF). Files written by the binary or by agents (`harness.jsonl`, hand-backs, reports) are LF, so one lab has mixed endings. Whether `.ignore` with CRLF is read correctly by colgrep, ripgrep and fd was not checked.
- **F4 sharpened.** An async UserPromptSubmit failure is invisible: exit 1, empty stdout and stderr, no message in the transcript. A Windows user without `python3` gets no hint that their words are not being recorded.
- **F7 (doc, low).** The README Requirements text says that without a real `python3` "the budget and hand-back hooks error". Observed: they run fine once `murmuration.exe` is installed, since they exec it directly. They fail only if it was never installed (predicted, still not observed).
- **Not Windows-specific:**
  - With no `name` on the dispatch the hook asks for `__reports__/<agent-name>/00-findings_v0.md`, while the docstring and README say `__reports__/wave-NN/<name>/…`. The explorer wrote its report where the brief said, was denied once, and wrote a second copy.
  - Claude Code's own helper subagents (a prompt-suggestion agent) were recorded as hand-backs: `agent-ac351270.md` (`status=draft`), `agent-a813ae87.md` (`status=missing`).
- Cosmetic: the explorer's report says it created an empty `__scrupuli__/` folder; it wrote `wave-01-win-probe.md` there (a puzzle about its own lock file).

### Docs changed (uncommitted)
Banner, Requirements line and `plugin.json` `description` now say "Windows tested", with the CRLF bug named in the root banner. I did not write "Windows supported": the Python-present live path (hook-written `user_words`) has not been run live, and F1 is open. The `CI only` consistency check passes.

### Still to do live
Restart so `python3` reaches the session, run one session to see SessionStart install silently, a typed prompt land in `user_words.md`, and `/lab` run unaided.

## Self-tests on Windows (Python 3.13.18, 0.3.2 cache), run after the live session
Pass: `handback`, `resume_brief`, `build_manifest`, `check_text_io`. No `--selftest`: `run_hook`. **Fail: `budget`, `install_binary`, `lab_status`, `user_words`, `lab_init`.** CI's Windows row runs none of them (its comment: the `install_binary` one is POSIX-only; only `check_text_io` and `cargo test` run there).
- **F8 `budget.py --selftest` (real, Python fallback only).** Four concurrent hook processes at the 150% ceiling should yield one block; on Windows two blocks come out. This is the known "no lock in `budget.py` on Windows". The binary does lock (`budget.rs:1027`, `File::lock`), but its concurrent behaviour on Windows was not tested (the live session had one subagent).
- **F9 `lab_status.py --selftest` (path separators).** Puzzle paths come back as `__scrupuli__\wave-01-…` where the test expects `/`; also seems to list one puzzle twice. Test-only or a visible `/lab-status` difference: not checked.
- **`install_binary.py --selftest`** fails at "step 1 (budget: OSError)": its stand-in binary is a shell script, so it cannot run on Windows (documented in CI). The real install path was exercised live instead.
- F1 and F2 as above.

## 0.3.3 decisions
Taken with Eliott on 2026-12-15 (A3); commits on `fix/windows-0-3-3`.

**F1.** Every text-mode write in the scripts passes `newline="\n"` (6deb71d, 0b8fa8c). The `newline` rule of `check_text_io` now covers every script, not only the three the binary is hashed with (03f560f). A lab also writes a `.gitattributes` block, `# Murmuration lab: line endings`, that pins its stores, `__reports__`, `.ignore` and `.gitattributes` itself to LF; a lab made before 0.3.3 gets it on its next `/lab` (4ceb8b7). Checked by hand: a clone with `autocrlf=true` gives `user_words.md` with 0 CR bytes, against 8 without the block.

**F2.** `lab_init` finds colgrep through one seam, `colgrep_argv()`; the self-test swaps in a Python stand-in, so the same cases run on every OS (bffe4f4).

**F3 (decided by Eliott).** `python3` stays required for now, under that name. Rejected:
- exec'ing `bin/x86_64-pc-windows-msvc/murmuration.exe` directly: the `hooks.json` rows are shared by every OS, and the install is what checks the binary against the Python hooks;
- a `python3`, then `python`, then `py` fallback: it needs shell-form rows, which were not probed on Windows.

The READMEs say how to get `python3` on each OS (d379652).

**F4, F7.** README Requirements text (d379652): what counts as no Python, the restart, the silent user-words failure, and that the budget and hand-back hooks need no Python once the binary is installed.

**F5.** Lockstep: CI stamps the version the push would cut into each binary (`MURMURATION_VERSION`), the manifest records it, and `release` pushes no tag whose binaries print another (1b96c2e, 6bef5a2). A push that releases rebuilds even if the hashed sources did not change; one that releases nothing rebuilds only when they did.

**F6.** The start note joins the `__instrumenta__` path with the root's own separator, in `budget.py` and `budget.rs` alike (39a9427).

**F8.** Cause: no `fcntl` on Windows, so the Python fallback took no lock; 4 parallel hooks at the ceiling sent 2 to 4 blocks in 30–48% of rounds. Fix (b4d501a): `msvcrt.LK_NBLCK`, polled every 5 ms. A batch of 4 hooks:

| Lock | Time |
|:--|--:|
| `LK_NBLCK`, polled every 1, 5 or 20 ms | about 0.2 s each |
| `LK_LOCK` (retries once a second) | 3.3 s |
| the binary | about 0.1 s |

An uncontended Python hook is no slower: 70.4 ms against 71.2 ms. With `MURMURATION_EXE` set, the self-test's 4-way ceiling case also runs against the binary. The mutation that drops the lock fails about 60% of runs: it is a race.

**F9.** Cause: `os.path.relpath` gives `\` on Windows. One helper, `_shown`, prints every lab path with `/`, and `resume_brief` imports it (0b8fa8c). The puzzle "listed twice" is by design: the self-test raises the same puzzle twice in one file.

**CI.** `install_smoke`'s Windows row now runs seven self-tests: `user_words`, `lab_init`, `lab_status`, `budget`, `handback`, `resume_brief`, `build_manifest` (affede9). They take 64 s on a local Windows machine, 51 s of it `user_words`, whose fallback cases wait by design.

**Still open.**
- The live session with `python3` on the hook PATH (A3, `live_dev_copy`).
- The Store stub (exit 9009) has still not been observed.
- That the remote server must be restarted is inferred from one stale `server.exe`, not proven.
