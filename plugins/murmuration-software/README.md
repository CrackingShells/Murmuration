# Murmuration Software (plugin)

> [!NOTE]
> Run live on one real task: a team of this plugin, in a container, implemented a task of the Umbod project, and its two leaves merged into one branch that passed the task's own gates. Of the 13 mechanisms checked live, 11 passed and none failed; two held only in part (the lead's use of the plugin's MCP tools, and its hand-off to a successor). One project is not a track record, so expect rough edges.

A software team for coding agents: a lead who designs, writes the roadmap and integrates; implementers
who build one leaf of your roadmap each in its own worktree; a reviewer per leaf; a scout for design-time
retrieval. The procedure is the `build-loop` skill; policy numbers are in `profile.json`, each with its
source. The plugin shares its hooks, cost model and base skills with the research plugin
(`murmuration-research`).

## Install and start

The plugin is listed in the CrackingShells Nest marketplace as `murmuration-software@cracking-shells`.
Install it in each project, at project scope, from that project's folder:

```bash
claude plugin marketplace add CrackingShells/Nest
claude plugin install murmuration-software@cracking-shells --scope project
```

Do not install it at user scope: its hooks run on every prompt and tool call, and act only in a
folder that holds `__opificium__/`, so at user scope every session on the machine would start them for
nothing. To update: `claude plugin marketplace update cracking-shells`, then
`claude plugin update murmuration-software@cracking-shells --scope project`, then start a new session.

To work on the plugin from a clone of this repository, load it for a session instead:

```bash
claude --plugin-dir Murmuration/plugins/murmuration-software
```

In the project's root folder:

1. Create `__opificium__/` (the lead does it on its first step when it is missing). The hooks act only in a project that has it; elsewhere they do nothing.
2. Start the lead: `claude --agent murmuration-software:lead`, or add `"agent": "murmuration-software:lead"`
   to `.claude/settings.local.json` so every session there opens as the lead. Give it the request in your
   own words; it reads the `build-loop` skill, designs, writes the roadmap and dispatches.
3. Records go to `__opificium__/`: `agents.jsonl` (every agent started), `leaves.jsonl` (worktrees),
   `harness.jsonl` (budget notes, hand-offs, restarts), `handoffs/` (the lead's notes) and the prediction ledger.
4. To change a policy value (λ, the hand-off size, `lead.continuity`, a role's calibration), put it in
   `.murmuration/policy.json` for this project, or in `~/.config/murmuration/policy.json` for all your
   projects (the project's wins); the `policy_show` MCP tool lists every value, its source, the file that
   set it and whether a policy file overrides it.

## Roles

| Role | Model | Budget | Does |
|:--|:--|:--|:--|
| lead | Opus, main session | none (hand-off policy) | designs, owns the roadmap, rebases and merges |
| implementer | Sonnet | about 6 USD / 60 min | one leaf per worktree |
| reviewer | Sonnet | about 2 USD / 20 min | one verdict per leaf |
| scout | Sonnet | about 2 USD / 15 min | design time only |

The lead is the main thread and has no row in `profile.json`, as `research-pi` has none in the research
profile: the budget hook acts on subagents only.

## Budgets and prices

Each implementer, reviewer and scout has a budget in USD and in minutes. Hooks send it `Spent X of
USD Y (Z%); t of T min (W%)` as it spends.
While some requests have no known price, the note reads `Spent at least X of USD Y (Z%), cost unknown
for N tokens; ...`, or `Spent N tokens, cost unknown, of USD Y; ...` when none has one.
A worker's context compactions count as spend from Claude Code 2.1.345 on; earlier versions do not
record them.

### Prices

The prices shipped with the plugin hold only for Anthropic's public endpoint (`api.anthropic.com`).
To price another endpoint or model, or to correct a price, put a `prices.json` in the project at
`.murmuration/prices.json`, or at `~/.config/murmuration/prices.json` for all projects; the
project's file wins. Rates are USD per million tokens:

```json
{"prices": [{"endpoint": "llm.example.org", "model": "example-model", "input": 1.0, "output": 4.0,
             "cache_read": 0.1, "cache_write_5m": 1.25, "cache_write_1h": 2.0}]}
```

`endpoint` is the host name of `ANTHROPIC_BASE_URL`, with no scheme, port or path, or `*` for any.
A request that uses a kind of token with no rate has an unknown cost, not a cost of zero. The USD
limit acts only on the part of the spend that has a price, so behind another endpoint without a price
file only the time limit stops an agent. A row that cannot be used is named in the agent's `end`
record in `harness.jsonl`.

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

The hooks run `${CLAUDE_PLUGIN_DATA}/bin/murmuration-hooks.exe`. The first session copies a compiled binary
from `bin/` after checking it against `bin/manifest.json` and running it on a few events. With no
usable binary (none for the platform, as on Alpine and other musl Linux systems, or any doubt) there
are no budgets: agents run without limits and the session is told why. A launcher then runs the other
hooks through `scripts/run_hook.py`; on Windows there is no launcher, and they are off too.
The binaries are prebuilt. Python 3 is needed either way.

## Git guard, registry, leaf report

- The git guard (PreToolUse on `Bash` and the git MCP tools) denies `git checkout -- <path>`, `git restore`, `git stash`, `git switch --discard-changes|-f|-C` and `git checkout --pathspec-from-file`
  over uncommitted changes, `git rebase -x` without `env -u GIT_DIR -u GIT_WORK_TREE`, `git config` writes, and `git push` from a subagent. It reads the command as a shell would (quotes, `${IFS}`,
  wrappers, `sh -c`, functions, aliases) and asks `git status --porcelain` about the tree, with 4 s per question and 6 s in all: a probe that fails or times out denies the command and the
  deny says so. It acts on this plugin's agents and on unprefixed built-ins, not on another family's `x:y` agent types; with no readable profile it acts on every agent.
- The registry (SubagentStart) appends one line per agent to `__opificium__/agents.jsonl` and never writes through a link. It takes the leaf and the name from the dispatch (the Agent call's brief, kept by a PreToolUse and a PostToolUse hook on the Agent tool), because Claude Code writes the agent's transcript only after the start hooks have run. A `leaf_report` role is blocked once at hand-back when the file named by
  the brief's `report:` line is missing, empty or not a regular file inside the project; with no usable `report:` line it is let through and `harness.jsonl` records `leaf_report_unchecked`.
- Out of scope: PowerShell (a command run by `pwsh` or `powershell` is read only for the word `git`, as for any other interpreter), scripts that call git (`bash x.sh`, `make`) and remote shells.

## Roadmaps

The plugin works with any roadmap tool and reads no roadmap. The lead decomposes the design into
leaves with the project's own tool, names the roadmap in its hand-off note as one more pointer, and
`/leaf new GROUP/LEAF` takes any two names you choose for a leaf. The marker is `__opificium__`: the
hooks act only in a folder that holds one, and keep their records there. After a compaction the
brief reloads the open leaves (from `leaves.jsonl`), the open reviews, the registry and the pointers
of the latest hand-off note.

## Calibration

The cost model that sizes predictions and sets the defaults in `profile.json` is a per-call
prompt-cache model. It was fitted on the recorded sessions of two multi-agent campaigns in 2026, one
software and one research. On held-out sessions its cache reads match within 0.2%. The break-evens
behind λ come from a simulated model, not from live runs. The restart overhead K has not been measured:
`profile.json` holds a bracket from a probe. Every value can be overridden for a project in
`.murmuration/policy.json`, or for all projects in `~/.config/murmuration/policy.json`, and the ledger reports a drift notice when a level's actual spend leaves its
predicted interval.

Licence: AGPL-3.0-only.
