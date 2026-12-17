# Murmuration family: rename and release order

Date: 2026-12-17. Leaf: [`research_rename`](../../__roadmap__/murmuration_family/next/next/next/research_rename.md).
Informs [architecture v0](00-architecture_v0.md), risk table row "the rename". Rename facts come from the Claude Code
pages "Host marketplace > Rename or remove a plugin" and "Publish > Ship updates, renames, and removals", read on 2026-12-17.

## Findings

1. **The rename is two edits in two repositories, published in a fixed order.** Murmuration ships
   `plugins/murmuration-research` first; Nest then renames its entry and adds `renames`. Both are committed, none pushed.
2. **Existing installs move by themselves.** Claude Code rewrites the old key in `enabledPlugins` and `pluginConfigs`
   (user, project, local scopes) once Nest carries the `renames` entry. Managed settings are the exception: an admin edits them.
3. **The agent line is not rewritten by Claude Code.** A lab with `"agent": "murmuration:research-pi"` keeps working for one
   release, because the hooks accept `murmuration:` as a prefix alias. `/lab` offers the rewrite; it asks first.

## What Eliott publishes, in order

| Step | Where | Action | Why this order |
|:--|:--|:--|:--|
| 1 | Murmuration | Merge the family branch to `main`; let CI release it and commit the hook binaries | The marketplace entry must point at a path that exists and has its binaries |
| 2 | Nest | Push `feat/murmuration-research-rename` (entry renamed to `murmuration-research`, path `plugins/murmuration-research`, `renames: {"murmuration": "murmuration-research"}`) | Pushed earlier, it lists a plugin that is not on `main` yet |
| 3 | Users | `claude plugin marketplace update cracking-shells`, then start a new session | The update is read from the marketplace file |

Between steps 1 and 2 nothing changes for users: Nest still lists `murmuration` at `plugins/murmuration`, which the
Murmuration `main` no longer has. Keep that window short; an install or update of `murmuration` in it fails to find its path.

## What users see

- **Installed at project scope** (`murmuration@cracking-shells`): `claude plugin list` shows `Renamed to "murmuration-research"
  in the "cracking-shells" marketplace` once, and the key in `.claude/settings.json` becomes `murmuration-research@cracking-shells`.
  Committed settings change, so the project commits that one-line diff. A `Plugin not cached` message is cleared by `/reload-plugins`.
- **Hook binary**: the plugin data folder is named after the plugin, so the first session installs the binary again under
  `murmuration-research-cracking-shells`. The old `murmuration-cracking-shells` folder stays and is safe to delete.
- **Agent types**: the new ones are `murmuration-research:<role>`. Agents typed `murmuration:<role>` (an old
  `settings.local.json` line, an old brief) are budgeted and hand-back-checked as before. Unnamed agents get a log name made from the
  type, so a new run's file names read `murmuration-research-explorer-x1` where they read `murmuration-explorer-x1`.
- **`/lab`**: with the old `"agent"` line it reports it and, on a yes, rewrites that string to `murmuration-research:research-pi`
  and changes no other byte. The script alone does the same with `lab_init.py --migrate`. A shared `.claude/settings.json` is never rewritten.
- **Slash command**: `/murmuration:lab` is still recognised as a lab command by the words hook; the skill is `/murmuration-research:lab`.
- **MCP server name**: `murmuration-research` in place of `murmuration`.

## Removal and what stays

- The alias (`prefix_aliases` in `profile.json`) is documented as removed in the next minor release. Removing it is the edit of one
  line plus its goldens; the schema key stays optional.
- `renames` stays in Nest as append-only history (the pages say so).
- The Rust crate and the binary keep the name `murmuration`; the Windows build is `murmuration.exe`. Only the plugin was renamed.
- Committed `bin/` was built before the alias, and it reads the new `profile.json`: until CI rebuilds it, the binary budgets
  `murmuration-research:` agents and not `murmuration:` ones. CI rebuilds when a push to `main` touches `rust/`, which this change
  does, so the order above (release, then marketplace) is also what makes the alias true for users. Nothing here commits binaries.

## Open points

- The leaf cites "architecture §8 (rename and migration)"; §8 of the architecture report is "Not in scope". The rename is the risk table row.
- "No `plugins/murmuration/` path remains outside history" reads here as: history, `CHANGELOG.md`, `__reports__`, `__roadmap__`,
  `__design__`, `__instrumenta__` and `__statera__` are history; everything else is renamed.
