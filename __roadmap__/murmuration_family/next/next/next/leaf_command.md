# Leaf command

**Goal**: `/leaf` creates and cleans a leaf's worktree, branch and bounded build directory, so the lead never does it by hand and nothing is left behind.
**Pre-conditions**:
- [ ] software_scaffold merged
**Success Gates**:
- ⬜ [run] `leaf.py new <campaign>/<leaf>` creates a worktree beside the repository, branch `task/<slug>` from the integration branch, and a per-worktree `CARGO_TARGET_DIR`, recorded in `__statera__/leaves.jsonl`; it refuses an existing branch or path
- ⬜ [run] `leaf.py done <slug>` refuses an unmerged branch, otherwise removes the worktree, the branch and the target directory and records it; `leaf.py list` shows open leaves and their disk use
- ⬜ [run] The selftest runs the whole lifecycle in a temp repository and leaves no file behind
- ⬜ [static] `commands/leaf.md` documents the three verbs and that subagents never push
**References**: the build-loop skill (dispatch and cleanup steps); the machine's frugality rule — one bounded target directory per worktree, deleted at merge

## Step 1: The leaf script
**Goal**: The worktree lifecycle in one stdlib script.
**Implementation Logic**:
1. `new`, `done`, `list` as in the gates; git through `subprocess` with an explicit `cwd`, `GIT_DIR` and `GIT_WORK_TREE` removed from the environment; no `git config` writes.
2. `done` checks `git branch --merged <integration>` before deleting; no force option.
3. Disk use summed with `os.scandir`.
**Deliverables**: `plugins/murmuration-software/scripts/leaf.py` (`new_leaf`, `close_leaf`, `list_leaves`, `selftest`)
**Consistency Checks**: `python3 -I plugins/murmuration-software/scripts/leaf.py --selftest` (expected: PASS)
**Commit**: `feat(software): leaf worktree lifecycle script`

## Step 2: The command
**Goal**: The lead calls it as `/leaf`.
**Implementation Logic**:
1. `commands/leaf.md` runs the script from the plugin root; the build-loop skill points to it at dispatch and at cleanup.
**Deliverables**: `plugins/murmuration-software/commands/leaf.md`, `plugins/murmuration-software/skills/build-loop/SKILL.md` (dispatch and cleanup lines)
**Consistency Checks**: `claude plugin validate plugins/murmuration-software` (expected: PASS)
**Commit**: `feat(software): /leaf command for the lead`
