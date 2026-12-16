# Running a development copy of the plugin — Observation (v0)

Date: 2026-12-15

---
type: observation
topic: windows_install
spotted-during: A3, live_dev_copy Step 1: building a copy of the 0.3.3 branch to run live on Windows before anything is pushed
date: 2026-12-15
domain: code
confidence: confirmed
urgency: medium
deferred-because: the fix is tooling for the development cycle, not a Windows finding; Eliott asked for it to be written down and folded into a later release or interlude
---

## What Was Noticed

- Running the plugin as edited in a branch takes six manual steps:
  1. build the binary;
  2. copy the plugin without the other targets;
  3. regenerate the manifest;
  4. write a marketplace;
  5. add it;
  6. install it.
  
  No script in the repo does this.
- The in-repo dev copy that the README's Maintainers notes describe (a root `marketplace.json` pointing at `./plugins/murmuration`) runs the branch's scripts with `bin/` from `main`. Once a hashed source changes (`budget.py`, `handback.py`, `run_hook.py`, `rust/**`), the install refuses that binary. On Windows the budget and hand-back hooks then fail, without blocking, for the whole session. The model gets a note saying so (`install_binary.py:463`), but nothing points at the stale `bin/` as the cause, and there is no launcher fallback there.
- Claude Code caches an installed plugin under the `version` in `plugin.json`. A dev copy of 0.3.3 is cached as `0.3.2`. Per the README, an update arrives only when that number changes, so rebuilding the copy does not reach an installed session unless it is reinstalled.
- A headless `claude -p` started from an agent's shell inside an app session does not act like one started from a person's terminal. It inherits the session's whole environment, including `CLAUDE_CODE_ENTRYPOINT=claude-desktop`, the child-session flags and the app's messaging socket. Its transcript then records the prompt as `turnOrigin: sdk` with `entrypoint: claude-desktop`, the mark of a session started by another session. `user_words.py` drops such prompts, as designed (`record_mark`; selftest cases for `claude-desktop` and `sdk-cli`), so a live check driven that way loses every typed prompt after `/lab`, and nothing reports it. With every `CLAUDE*` variable cleared, the record says `entrypoint: sdk-cli` and the prompt is kept. A resumed session keeps the entrypoint each prompt was sent with, so the cleared runs can resume the inherited one.
- The tools the playbook assumes did not run as shipped on this Windows host:
  - `dirtree-rdm` has no Windows binary;
  - `actionlint` hangs when it pipes scripts to `shellcheck`;
  - the MSVC linker fails on cargo target paths under a worktree or scratchpad.

## Context

A3 fixes F1–F9 of 0.3.2 on Windows. `live_dev_copy` needs one binary with every fix, run live in a fresh lab before the push, and this machine has no GitHub credentials, so CI cannot build it. The dev copy was built by hand. This report records what that took, for a scripted dev install later.

## Location Map

- `README.md` → Maintainers → "Dev copy beside the published one"
- `plugins/murmuration/scripts/install_binary.py`: hash check against `bin/manifest.json`, then `hook_selftest`
- `plugins/murmuration/scripts/build_manifest.py`: `--root`, `--expect-targets`, `--version`
- `plugins/murmuration/rust/src/main.rs`: `--version` reads `MURMURATION_VERSION` at compile time
- `plugins/murmuration/hooks/hooks.json`: the budget and hand-back rows exec `${CLAUDE_PLUGIN_DATA}/bin/murmuration.exe`
- `~/Documents/scratch/mm_dev/`: the copy built here (`.claude-plugin/marketplace.json`, `plugin/`, `lab/`)
- `~/.claude/plugins/cache/murmuration-local/murmuration/0.3.2/`: where Claude Code cached it
- `__roadmap__/windows_install/next/next/next/next/next/next/next/next/next/live_dev_copy.md`

## Evidence

| Step | Command (essence) | Cost here |
|:--|:--|--:|
| Build | `MURMURATION_VERSION=0.3.3-dev cargo build --release --target x86_64-pc-windows-msvc` (`CARGO_TARGET_DIR` short) | 20 s cold; 15–16 s when only the version changes |
| Copy | the plugin without `rust/target`, `bin/` and `__pycache__`, plus the one exe | <1 s, 1.2 MB |
| Manifest | `build_manifest.py --root <copy> --expect-targets x86_64-pc-windows-msvc --version 0.3.3-dev` | <1 s |
| Marketplace | `.claude-plugin/marketplace.json`, `{"name": "murmuration-local", "plugins": [{"source": "./plugin"}]}` | by hand |
| Register | `claude plugin marketplace add <dir>` (written to user settings) | ~2 s |
| Install | `claude plugin install murmuration@murmuration-local --scope project`, from the lab | ~2 s; `plugin list` shows `Version: 0.3.2` |
| Trial install | `install_binary.py` with a temporary `CLAUDE_PLUGIN_DATA` | 1 s, silent, `murmuration 0.3.3-dev` |
| Live check | `claude -p --session-id`/`--resume <id> --output-format stream-json --verbose --include-hook-events --max-budget-usd 3`, prompt on stdin, from the lab, with `CLAUDE*` unset | 5 calls, USD 0.75 in all; 98 s for 3 explorers |

Tool gaps on this host:

| Tool | Failure | Workaround used |
|:--|:--|:--|
| `dirtree-rdm` | "unsupported platform MINGW64" | built from source into `~/.cache/dirtree-rdm` |
| `dirtree-rdm validate` | rejects leaf `**Commit**` lines of type `rdm`, `reports` and `merge` (pre-existing in this repo) | accepted; noted in A3's gotchas |
| cargo / MSVC `link.exe` | LNK1104 with a target dir under the worktree's or scratchpad's long path | `CARGO_TARGET_DIR` under `~/.cache` |
| `actionlint -shellcheck` | hangs with no `shellcheck` child process | each `run:` block piped to `shellcheck` by a short script; a planted SC2086 is caught |
| Python `subprocess(..., text=True)` | sends `\r\n` to a child's stdin on Windows (F1 in a test harness) | pass bytes |

## Re-observation Steps

1. On Windows, edit `plugins/murmuration/scripts/budget.py` in a worktree and load the worktree through the in-repo dev marketplace.
2. Start a session. `install_binary.py` refuses `bin/`, whose hashes are those of `main`. The session's context says the hooks are off, and the budget and hand-back hooks error on every event.
3. Rebuild the copy from `~/Documents/scratch/mm_dev` after a change: the installed session keeps the cached copy until it is reinstalled.
4. From an agent's shell in an app session, run `/lab <question>` and then a typed prompt with `claude -p` in a fresh lab: `__statera__/user_words.md` holds only the question. Run the same prompt again with every `CLAUDE*` variable unset: it is stored.

## Hand-off Questions

Working theory: one script, `scripts/dev_install.py` or a cargo `xtask`, could do the build-copy-manifest-install chain for the host target. It would stamp a dev version, for example `<last tag>+dev.<short sha>`, which also gives the cache a fresh key on every rebuild.

- Should the dev copy live in the repo (the Maintainers notes) or outside it (as here)? In the repo, `bin/` would have to hold a local build that git must ignore.
- Can the cache key change without touching `plugin.json`, which CI owns? Or must the script uninstall and reinstall?
- Should the note `install_binary.py` writes when it refuses a binary name the likely cause for a developer (sources edited since `bin/` was built) and the dev-install command?
- Should the dev-install script also run the live check, headless with `CLAUDE*` cleared, so that an agent can drive it without losing the user-words path?
- Should the playbook ship `dirtree-rdm` for Windows, and accept the commit types this repo declares in `.cz.toml`?

## Scope Boundary

This report authorizes no change to the release pipeline, `plugin.json`'s version, or the A3 branch; a dev-install script belongs to a later release or interlude.
