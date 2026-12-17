---
description: Create, list or close the worktree of a leaf of your roadmap (new GROUP/LEAF, list, done SLUG)
argument-hint: new GROUP/LEAF | list | done SLUG
allowed-tools: Bash(python3 -I *leaf.py*)
---

Run the script from the plugin root, from the project's main checkout or any of its worktrees, with the user's arguments:

    python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/leaf.py" $ARGUMENTS

- `new GROUP/LEAF [--base BRANCH]` (any two names you choose for the leaf, in lowercase letters, digits and `_`; the slug joins them with `-`) creates the worktree `<project>-worktrees/<slug>`, the branch `task/<slug>` from the branch the main checkout is on, and an empty cargo target directory outside the worktree. It prints the record and an `export CARGO_TARGET_DIR=...` line: put that line, and the worktree path, in the implementer's brief. It refuses an existing branch or path.
- `list` shows every leaf the records or the disk know, with disk use, and flags leftovers where the two disagree.
- `done SLUG` removes the worktree, the target directory and the branch of a leaf, then records it. It refuses a branch not yet merged into its base and a worktree with uncommitted work; there is no force, and a refusal is for you to resolve (merge, or ask the implementer to commit), never to bypass with `git branch -D` or `git worktree remove --force`.

Records go to `leaves.jsonl` in the profile's `store` folder. Subagents never push, and never run this command: the lead creates and closes the worktrees. Print the script's output and its refusals as they are.
