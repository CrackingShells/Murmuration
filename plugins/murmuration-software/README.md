# Murmuration Software (plugin)

> [!WARNING]
> Work in progress (the family's level 2). Agents, budgets and hooks are verified on Claude Code only.

A software team for coding agents: a lead who designs, writes the roadmap and integrates; implementers
who build one roadmap leaf each in its own worktree; a reviewer per leaf; a scout for design-time
retrieval. The procedure is the `build-loop` skill; policy numbers are in `profile.json`, each with its
source. The plugin shares its hooks, cost model and skills with the research plugin (`murmuration`)
through the repository's `core/`, vendored into `scripts/`, `rust/` and `skills/`
(`python3 -I scripts/vendor_core.py`; `.core-manifest.json` lists what is vendored).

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

`claude plugin validate` passes. `check_plugin.py` reports 18 findings, all kept on purpose:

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
