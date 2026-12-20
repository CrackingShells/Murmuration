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
against `bin/manifest.json`. If no binary fits, the Python hooks run instead.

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
3. Run `/lab-status` to see open puzzles, the state of every claim, and spend per agent.

## MCP server

The plugin ships an MCP server (`scripts/mcp_server.py`, Python standard library, stdio) named `murmuration-research`. Its tools: `status` (spend per agent from the budget hook's records, the last prediction against its actuals, the policy keys the project overrides), `policy_show` (the merged policy with sources), `registry_list` (the agents started, with their leaf), `cost_predict` (the cost model's prediction for a topology), and `ledger_predict` and `ledger_close` (record a wave's prediction, then close it on the actual spend). The two ledger tools append to the prediction ledger; the others write nothing, and the hooks stay the only thing that pushes notices. Which tool serves which purpose, and why the few remaining steps are slash commands, is the `murmuration-guide` skill.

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
`.murmuration/policy.json`, and the ledger reports a drift notice when a level's actual spend leaves its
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
binary: once a session with `python3` has installed it, only the rare event the binary hands to the
Python hooks needs Python; until then they fail without blocking.

Source and documentation: <https://github.com/CrackingShells/Murmuration>. Licence: AGPL-3.0-only (`LICENSE`).
