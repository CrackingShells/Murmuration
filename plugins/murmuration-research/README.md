# Murmuration (plugin)

> [!WARNING]
> **Claude Code only; macOS and Linux. Windows tested.** Needs
> Claude Code 2.1.295 or later. Other harnesses are not supported yet.

A research team for Claude Code: a principal investigator that follows what does not add up, and
colleagues who explore, prove, measure and check each other's work.

| Role | Model | Does |
|:--|:--|:--|
| research-pi | Opus, main session | Frames the question, plans waves, decides which hunches become claims, writes the synthesis |
| explorer | Sonnet | Probes an open direction or surveys prior work; returns raw material and puzzles |
| author | Sonnet | Turns a hunch into a labelled claim by proof or experiment |
| reproducer | Sonnet | Verifies empirical claims independently, then questions the author |
| proof-adversary | Sonnet | Verifies proofs and exact claims independently, then questions the author |

## The plugin was renamed

Until version 0.3.3 this plugin was `murmuration` (agents `murmuration:<role>`). It is now `murmuration-research` (agents `murmuration-research:<role>`). The Nest marketplace carries a `renames` entry, so an install enabled as `murmuration@cracking-shells` moves to the new name by itself. The hooks still budget agents typed `murmuration:<role>`, through `prefix_aliases` in `profile.json`. Run `/lab` in a lab made before the rename: it offers to rewrite `"agent": "murmuration:research-pi"` in `.claude/settings.local.json`.

## Install on macOS

Murmuration is listed in the CrackingShells Nest marketplace as `murmuration-research@cracking-shells`.
Install it in each research project, at project scope, from that project's folder:

```bash
claude plugin marketplace add CrackingShells/Nest
claude plugin install murmuration-research@cracking-shells --scope project
```

Or, inside Claude Code (2.1.275 or later), in one step:

```
/plugin install murmuration-research --marketplace CrackingShells/Nest
```

Project scope writes `"murmuration-research@cracking-shells": true` under `enabledPlugins` in the project's
`.claude/settings.json`. Commit that file, and clones and worktrees of the project load the plugin
too. To let them find the marketplace on a machine that does not know it yet, add it with
`--scope project` as well.

Do not install it at user scope. Its hooks run on every prompt and tool call, and act only in a
folder that holds `__statera__/`, so at user scope every session on the machine would start them for
nothing.

The first session after the install copies the compiled hook binary for your machine into the
plugin's data folder (`~/.claude/plugins/data/murmuration-research-cracking-shells/bin/`) after checking it
against `bin/manifest.json`. It is installed only when its hash, the hashes of the sources it was built
from, and a self-test with known results all agree. Otherwise there are no budgets: agents run without
limits, and the session is told why. That is the case on Alpine and other musl Linux systems, which
cannot run the shipped binary. The other hooks then run as Python scripts, except on Windows, where
they fail, without blocking, until a binary installs.

## Hardening

Murmuration ships no permission guard. To stop Claude from switching to bypass mode, where
every tool runs without asking, set this in `~/.claude/settings.json`:

```json
{ "permissions": { "disableBypassPermissionsMode": "disable" } }
```

Outside bypass mode, Claude Code never auto-approves a write under `.claude`, so edits to your
settings files still wait for your approval.

## Use

1. In the folder of your research project, run `/lab <your question>`. It creates:
   - `__statera__/`, holding `user_words.md` (your question, dated, kept as you typed it) and
     `wave-01.md`, the first wave note;
   - `__design__/framing.md`, a framing stub for the principal investigator;
   - `__pondus__/` (claims), `__scrupuli__/` (puzzles) and `__instrumenta__/` (helper scripts);
   - a block in `.ignore` that leaves hand-backs and raw data out of search;
   - a block in `.gitattributes` that keeps the lab's files LF in a clone on any OS;
   - the deny rules `Bash(pkill:*)` and `Bash(killall:*)` in `.claude/settings.local.json`
     (personal settings; keep that file out of version control).

   It never writes `.claude/settings.json` and never sets the session's main agent.
2. Open a new session in that folder as the principal investigator, in either of two ways:
   - start `claude --agent murmuration-research:research-pi`;
   - or add `"agent": "murmuration-research:research-pi"` to `.claude/settings.local.json`, so every new
     session there opens as the principal investigator. In the Claude desktop app this is the
     way: its `@` agent menu offers only agents kept as files in `~/.claude/agents/` or
     `.claude/agents/`, so it does not list plugin agents.

   Then ask it to begin, for example: `Frame my question and plan the first wave.`
3. Run `/lab-status` to see open puzzles, the state of every claim, and spend in USD per session
   and per agent. A session shows Claude Code's final figure, or a live count of its transcripts.

Explorers' findings reports go to `__reports__/wave-NN/<agent>/`. The `.ignore` block hides the
hand-back copies and the `raw/`, `runs/` and `generated/` folders from Grep and colgrep (Glob still
lists everything). `/lab` also builds the lab's colgrep index once, because workers search
`__instrumenta__/` for a script before writing one. For a scratch lab you will delete, start Claude
Code in it with `COLGREP_DATA_DIR=<folder>/.colgrep`.

## Budgets and hand-backs

Each worker gets a budget in USD and in minutes, set by `Budget: USD <n>` and `Time: min <n>` lines in
its brief or a default per role. Keep them at USD 0.30 and 3 minutes or more: a lower figure is used
as written and logged as a warning, and can run out before the first notice arrives. Hooks tell the
worker its budgets at the start and send it `Spent X of USD Y (Z%); t of T min (W%)` at 50, 75, 87.5
and 93.75% and at every check from 100%. From 100% the worker finishes if one or two more steps do it,
and otherwise hands back and asks the principal investigator, who holds the money, for more; the
principal investigator decides whether to resume it with a raise. From 150% the worker is ordered to
hand back. The figures are in `__statera__/harness.jsonl`.
While some requests have no known price, the note reads `Spent at least X of USD Y (Z%), cost unknown
for N tokens; ...`, or `Spent N tokens, cost unknown, of USD Y; ...` when none has one.
A worker's context compactions count as spend from Claude Code 2.1.345 on; earlier versions do not
record them.

Each worker's final report is also saved verbatim under `__statera__/handbacks/`. That copy is kept
for you and the principal investigator to recover from; it is never fed back to agents. An explorer
that hands back without its findings report is asked once to write it.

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

`/lab-status` prices with the same files. A session from before this version with no final record of
Claude Code's has no endpoint on record, so only a row with `"endpoint": "*"` prices it; without one
its cost is shown as unknown.

## Tools by role

Each worker gets an explicit tool list; the principal investigator inherits everything except a few
tools that its agent file turns off. The MCP servers named below are used when present and skipped when
absent.

| Role | Built-in tools | MCP servers |
|:--|:--|:--|
| research-pi | all but the few turned off | all but the few turned off |
| explorer | Read, Glob, Grep, Bash, Write, Edit, WebFetch, WebSearch, ToolSearch | colgrep, arxiv, context7 |
| author | Read, Glob, Grep, Bash, Write, Edit, ToolSearch, SendMessage | colgrep, arxiv |
| reproducer, proof-adversary | Read, Glob, Grep, Bash, Write, Edit, ToolSearch, SendMessage | colgrep |

To use another server, add its `mcp__<server>__*` entry to the agent file's `tools` line. Workers
do not get the `Skill` tool: the `research-loop` skill is preloaded, and without `Skill` a worker
does not carry the listing of every installed skill in its context.

## Running a lab headless

`claude -p` can stop background agents that are still running 10 minutes after the principal
investigator's last turn; the worker is then cut off and the synthesis may never be written. This
does not happen in every run, and runs whose workers finish sooner are not affected. For an
unattended run, set `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0` (no ceiling) and cap the spend instead:

```bash
CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0 claude -p --agent murmuration-research:research-pi --max-budget-usd 20 "<your question>"
```

## MCP server

The plugin ships an MCP server (`scripts/mcp_server.py`, Python standard library, stdio) named `murmuration-research`. Its tools: `status` (tokens and cost per agent, a cost that is not wholly known being null; the last prediction against its actuals, the policy keys a policy file overrides), `policy_show` (the merged policy, with the source and the file of each value), `registry_list` (the agents started, with their leaf), `cost_predict` (the cost model's prediction for a topology), and `ledger_predict` and `ledger_close` (record a wave's prediction, then close it on the actual tokens and spend). The two ledger tools append to the prediction ledger; the others write nothing, and the hooks stay the only thing that pushes notices. Which tool serves which purpose, and why a few steps are slash commands, is in the `murmuration-guide` skill.

Each host reads its own file, and the two files differ on purpose:

| Host | File | How the path is written |
|:--|:--|:--|
| Claude Code | `.claude-plugin/mcp.json`, named by `mcpServers` in `.claude-plugin/plugin.json` | `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_PROJECT_DIR}`, which Claude Code expands |
| Codex, VS Code, Cursor (Agent Plugins 1.0 clients) | `mcp.json` at the plugin root | `${PLUGIN_ROOT}` in `args`, which Agent Plugins 1.0 section 9.2 requires a client to expand in `args`, `env` and `cwd` |
| Kiro | none read from a plugin | copy the `mcp.json` entry into `.kiro/settings/mcp.json` and write the absolute path to `scripts/mcp_server.py` |

Expansion of `${PLUGIN_ROOT}` by the non-Claude hosts follows the specification and has not been verified on any of them. Those hosts start the server in the plugin folder, so the server takes the project from the `roots` the client offers when it declares that capability, then from `CLAUDE_PROJECT_DIR`, then from its working directory.

## Calibration

The cost model that sizes predictions and sets the defaults in `profile.json` is a per-call
prompt-cache model. It was fitted on the recorded sessions of two multi-agent campaigns in 2026, one
software and one research. On held-out sessions its cache reads match within 0.2%. The break-evens
behind λ come from a simulated model, not from live runs. The restart overhead K has not been measured:
`profile.json` holds a bracket from a probe. Every value can be overridden for a project in
`.murmuration/policy.json`, or for all projects in `~/.config/murmuration/policy.json`, and the ledger reports a drift notice when a level's actual spend leaves its
predicted interval.

## Update

```bash
claude plugin marketplace update cracking-shells
claude plugin update murmuration-research@cracking-shells --scope project
```

Then start a new session. An update arrives only when the plugin's version number changes.

## Requirements

- Claude Code 2.1.295 or later.
- macOS or Linux (x86_64 or arm64), or Windows (x86_64; tested), with
  Python 3 (standard library only) reachable as `python3`, the name the hooks and skills call.
  macOS and Linux usually have it. On Windows, Microsoft Store Python or
  `uv python install 3.13 --default` followed by `uv tool update-shell` provides `python3`; a python.org install has only `python` and `py`,
  so add a `python3` alias. `py.exe` with no Python installed counts as no Python, and so does the
  Store `python3.exe` App Execution Alias that stock Windows ships, which prints "Python was not
  found" and exits 9009. Without Store Python, a real `python3` must come before `WindowsApps` on PATH, or turn the alias
  off (Settings, Apps, Advanced app settings, App execution aliases). After installing Python,
  restart the Claude app, and the remote Claude Code server too if you work on an SSH host: hooks
  find `python3` on the PATH of the process that started them, which `env.PATH` in settings does not
  change.

Without a real `python3`, `/lab` and `/lab-status` do not run, and the install, resume-brief and
user-words hooks fail without blocking. The user-words hook runs in the background, so when it fails
nothing is shown and your words go unrecorded. The budget and hand-back hooks run the installed
binary: once a session with `python3` has installed it, budgets need no Python, and a hand-back needs it
only in the rare case that the binary passes to the Python hook. Until then both fail without blocking.

Source and documentation: <https://github.com/CrackingShells/Murmuration>. Licence: AGPL-3.0-only (`LICENSE`).
