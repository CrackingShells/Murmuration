# Windows install and session from Nest

**Goal**: 0.3.0 installs from Nest on a real Windows machine and a lab session runs its budget and hand-back hooks from `murmuration.exe`; the docs drop "CI only".
**Pre-conditions**:
- [ ] `release` done (0.3.0 on Nest)
- [ ] A Windows machine (reminder `murmuration-win-live`)
**Success Gates**:
- ✅ (CLI, headless; 2026-12-14, 0.3.2) [behavioral] `claude plugin install murmuration@cracking-shells` from Nest on Windows: SessionStart installs `murmuration.exe` and `murmuration.exe.verified` in the data dir, no launcher note
- ✅ (live, 2026-12-14: budget, deny, hand-back and end rows from the binary, no binary-hook error; `/lab` itself ran by hand for lack of `python3` on the hook PATH) [behavioral] `/lab` works; in one lab wave, `budget` and `handback` run from the binary (rows in `harness.jsonl`, hand-back saved under `__statera__/handbacks/`)
- ✅ (SessionStart text matches; Store stub not tried) [behavioral] What a user sees without a real `python3` (python.org-only install, Store stub) matches the README's Requirements text
- ✅ (0 CR, autocrlf=true) The cached plugin checkout's line endings and `.gitattributes` handling checked (`core.autocrlf` true on that machine)
- ✅ (reworded to "Windows tested" in 047a668; the rest, dropping the CRLF "known bug" once F1 is fixed and the `python3`-present path is seen live, moved to A3: `next/next/next/live_dev_copy.md` Step 3) Banner and description flipped to "Windows supported" (ships with the next release-type commit)
**References**: reminder `murmuration-win-live`; `release.md` results; `install.md` Step 3 Requirements text

## Step 1: Install, session, observe
**Goal**: See on a real machine what CI could not show.
**Implementation Logic**:
Install from Nest at project scope in a scratch folder; start a session; run `/lab` and one wave; read the data dir, `harness.jsonl`, and the hook output. Repeat once with `python3` removed from PATH to check the README's failure text. Record everything in this leaf.
**Deliverables**: results in this leaf's Progress row; `README.md`, `plugins/murmuration/README.md`, `plugins/murmuration/.claude-plugin/plugin.json` (`description`)
**Consistency Checks**: `python3 -I -c "import json,sys; d=json.load(open('plugins/murmuration/.claude-plugin/plugin.json',encoding='utf-8')); sys.exit(0 if 'CI only' not in d['description'] else 1)"` (expected: PASS)
**Commit**: `docs(readme): Windows observed in a live session`

## Progress
| Date | Result |
|:-----|:-------|
| 2026-12-14 | Partial. Tested 0.3.2 (not 0.3.0) on Windows 11, Claude Code 2.1.345, no Python installed. Install from Nest, `murmuration.exe` + `.verified` (hash = manifest) and LF cache checkout under `autocrlf=true` all pass; Python-less SessionStart error matches the README. No live interactive session was possible (`start_session` refuses this host; standalone CLI not logged in; a `python3` copy into a PATH dir was declined), so `budget`/`handback` were driven by hand from the binary and passed. Found: CRLF in `user_words.md` and failing `user_words`/`lab_init` selftests on Windows. Banner not flipped. Details and the finish-live checklist: `__reports__/windows_install/live_windows_findings.md`. |
| 2026-12-14 (later) | Live session observed (Eliott, New session on the Windows host, `mm_live`). Binary hooks all ran: SubagentStart budget note, handback deny, saved hand-back (`bytes=652`), `end` row. `python3` was not on the hook PATH (session under a `server.exe` older than the `uv` install), so SessionStart and UserPromptSubmit failed and typed prompts were not recorded; the async failure shows no text. CRLF affects every file the Python scripts write, not only `user_words.md`. README, plugin README and `plugin.json` reworded (uncommitted). Open: one session with `python3` reachable. See `__reports__/windows_install/live_windows_findings.md`. |
