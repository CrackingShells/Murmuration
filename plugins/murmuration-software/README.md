# Murmuration Software (plugin)

> [!WARNING]
> Work in progress. Verified on Claude Code with scripted hook payloads (`scripts/e2e_family.py`); no live
> project has run it yet.

A software team for coding agents: a lead who designs, writes the roadmap and integrates; implementers
who build one roadmap leaf each in its own worktree; a reviewer per leaf; a scout for design-time
retrieval. The procedure is the `build-loop` skill; policy numbers are in `profile.json`, each with its
source. The plugin shares its hooks, cost model and skills with the research plugin (`murmuration-research`)
through the repository's `core/`, vendored into `scripts/`, `rust/` and `skills/`
(`python3 -I scripts/vendor_core.py`; `.core-manifest.json` lists what is vendored).

## Install and start

The plugin is not listed in Nest yet. From a clone of this repository, load it for a session:

```bash
claude --plugin-dir Murmuration/plugins/murmuration-software
```

In the project's root folder:

1. Create `__roadmap__/`. The hooks act only in a project that has it; elsewhere they do nothing.
2. Start the lead: `claude --agent murmuration-software:lead`, or add `"agent": "murmuration-software:lead"`
   to `.claude/settings.local.json` so every session there opens as the lead. Give it the request in your
   own words; it reads the `build-loop` skill, designs, writes the roadmap and dispatches.
3. Records go to `__instrumenta__/`: `agents.jsonl` (every agent started), `leaves.jsonl` (worktrees),
   `harness.jsonl` (budget notes, hand-offs, restarts), `handoffs/` (the lead's notes) and the prediction ledger.
4. To change a policy value (λ, the hand-off size, `lead.continuity`, a role's calibration) for this
   project only, put it in `.murmuration/policy.json`; the `policy_show` MCP tool lists every value, its
   source and whether the project overrides it.

## Roles

| Role | Model | Budget | Does |
|:--|:--|:--|:--|
| lead | Opus, main session | none (hand-off policy) | designs, owns the roadmap, rebases and merges |
| implementer | Sonnet | about 6 USD / 60 min | one leaf per worktree |
| reviewer | Sonnet | about 2 USD / 20 min | one verdict per leaf |
| scout | Sonnet | about 2 USD / 15 min | design time only |

The lead is the main thread and has no row in `profile.json`, as `research-pi` has none in the research
profile: the budget hook acts on subagents only.

## Hosts

| Host | Manifest read | Agents | Hooks (budget, hand-back, resume brief, user words) | MCP server | Skills |
|:--|:--|:--|:--|:--|:--|
| Claude Code | `.claude-plugin/plugin.json` | yes, `agents/*.md` | enforced | `.claude-plugin/mcp.json` | yes |
| Codex | root `plugin.json`, `extensions["com.openai"].hooks` | no (advisory: the role texts are skills) | enforced once the hooks pass Codex's trust review at install; not exercised live | root `mcp.json` | yes |
| Cursor, VS Code, Copilot, Kiro (Agent Plugins 1.0) | root `plugin.json` | no (advisory) | no (advisory: budgets and hand-backs are conventions in the role texts) | root `mcp.json` (Kiro: copy a snippet into `.kiro/settings/mcp.json`) | yes |

Where hooks are missing, nothing stops an agent that overruns its budget; the MCP server's status and
cost tools are how such a host checks. Codex and Agent Plugins 1.0 clients are written against their
published specs, not run.

## Hook binaries

The hooks run `${CLAUDE_PLUGIN_DATA}/bin/murmuration.exe`. The first session copies a compiled binary
from `bin/` after checking it against `bin/manifest.json`; with no `bin/` (or any doubt) it installs a
launcher that runs `scripts/run_hook.py`, and says so. The repository's CI builds the binaries and
ships one build to every plugin. Python 3 is needed either way.

## Git guard, registry, leaf report

- The git guard (PreToolUse on `Bash` and the git MCP tools) denies `git checkout -- <path>`, `git restore`, `git stash`, `git switch --discard-changes|-f|-C` and `git checkout --pathspec-from-file`
  over uncommitted changes, `git rebase -x` without `env -u GIT_DIR -u GIT_WORK_TREE`, `git config` writes, and `git push` from a subagent. It reads the command as a shell would (quotes, `${IFS}`,
  wrappers, `sh -c`, functions, aliases) and asks `git status --porcelain` about the tree, with 4 s per question and 6 s in all: a probe that fails or times out denies the command and the
  deny says so. It acts on this plugin's agents and on unprefixed built-ins, not on another family's `x:y` agent types; with no readable profile it acts on every agent.
- The registry (SubagentStart) appends one line per agent to `__instrumenta__/agents.jsonl` and never writes through a link. A `leaf_report` role is blocked once at hand-back when the file named by
  the brief's `report:` line is missing, empty or not a regular file inside the project; with no usable `report:` line it is let through and `harness.jsonl` records `leaf_report_unchecked`.
- Out of scope: PowerShell (a command run by `pwsh` or `powershell` is read only for the word `git`, as for any other interpreter), scripts that call git (`bash x.sh`, `make`) and remote shells.

## Roadmaps

The marker is `__roadmap__`: the hooks act only in a folder that holds one, and keep their records in
`__instrumenta__`. The plugin carries a pinned copy of the `managing-roadmaps` skill (version and source
in `core/vendor.json`), vendored into `skills/managing-roadmaps/`. Its `dirtree-rdm` binaries exist for
macOS (arm64 and x64) only: there are no Linux or Windows binaries upstream, so on those systems the
skill's commands that call `dirtree-rdm` do not run.

## Manifests and the checker

`plugin.spec.json` is the spec the `spawning-agent-plugins` skill generated the manifests from. Two
edits are by hand and a regeneration would drop them: the `com.openai` `hooks` pointer in `plugin.json`
(the hook rows are the vendored core's, not a skill-generated script) and `${CLAUDE_PLUGIN_ROOT}` in
`.claude-plugin/mcp.json` (the spec has no key for a Claude-only argument). The marketplace entry lives
in the CrackingShells Nest hub, so no marketplace file is written here.

`claude plugin validate` passes. `check_plugin.py` reports findings in three classes, all kept on purpose:

- MCP `args` carry `${PLUGIN_ROOT}` (Agent Plugins 1.0, which the specification allows in `args`) and
  `${CLAUDE_PLUGIN_ROOT}` (Claude Code), so the launch differs per ecosystem. The server is a script
  inside the plugin, not a published artifact, so there is nothing to pin; a relative path would depend
  on a working directory no host documents.
- `hooks/hooks.json` holds `PostToolBatch`, a Claude Code event. The file is the research plugin's, which
  Claude Code and Codex both read; Codex ignores an event it does not fire.
- Every hook row starts with the compiled hook binary or `python3`, not `uv run`, and names two
  placeholders (`${CLAUDE_PLUGIN_ROOT}`, `${CLAUDE_PLUGIN_DATA}`): the hooks must not depend on `uv`,
  and the binary lives in the data folder.

Licence: AGPL-3.0-only.
