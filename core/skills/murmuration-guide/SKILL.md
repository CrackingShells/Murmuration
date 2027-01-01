---
name: murmuration-guide
description: Explains how a Murmuration plugin's parts work together: which steps go through an MCP tool and which few are scripts, which MCP tools to combine for a purpose (check the numbers in force, compare plans, predict a level, see who spent what, score a level), what each file in the plugin's store records, how to read a cost drift notice, and how to override a policy value. Use it when a person or an agent asks what a Murmuration file or notice means, how much a level cost or will cost, why a budget note or a hand-off notice appeared, or how to change λ, the hand-off point, the reviewer rule or the cost model, even if they do not say "Murmuration".
---

# Murmuration guide

This plugin has four parts. The agents do the work. The skills tell them how. The hooks run around
every event and record what happened. The MCP server answers questions about those records and files
predictions. This guide covers the MCP server and the records. The loop skill of each plugin says when
to use them. The tools belong to the plugin's own MCP server: `murmuration-research` in the research plugin,
`tools` in the software plugin.

## Tool or script

Every step that has a tool goes through the tool, even when a shell is at hand. The tool reads the
merged policy, finds the lab as the hooks do, checks its arguments against its schema and returns a
structured result. The scripts under `${CLAUDE_PLUGIN_ROOT}/scripts/` back the tools and the hooks;
running one for a step a tool covers skips those checks.

A step is a script only when the server has no tool for it. The server writes nothing but the two
ledger tools' records, so creating or removing git worktrees and branches, writing a note file,
printing a command for the person, and filing a record no tool files are the plugin's scripts or
slash commands. Each loop skill lists its script steps, with the command, in one table.

## The tools, by purpose

| Purpose | Tools, in order | Writes |
|---|---|---|
| Know the numbers in force | `policy_show` | nothing |
| Compare candidate plans for a level | `cost_predict`, once per candidate topology | nothing |
| Commit to the chosen plan | `ledger_predict`. Keep the id it returns | one `predict` line in the ledger |
| See who is spending what, at any time | `status` (tokens and cost per agent), `registry_list` (who was started, for which leaf) | nothing |
| Score the level once it is merged | `ledger_close` with the id | one `close` line, plus a drift notice when outside |
| Measure what the model leaves open: restart overhead K, calls per leaf of a child that held several leaves | `ledger_close`, in the same call: `restarts` and `merges` (below) | one `restart` or `merge` line per item |
| See the last prediction against its actuals | `status` (its `ledger` field) | nothing |

A level is predicted once and closed once. Predict before you dispatch: agents started before the
prediction are not counted in its actuals. "Level" is the unit a loop skill closes: a wave in the
research plugin, a roadmap level in the software plugin.

`status` and `ledger_close` take their figures from `murmuration usage`, which lists this plugin's
agents only: main threads, other plugins' agents and compaction calls that name no agent are not in
them. A `usd` of null means the cost is not wholly known (a request without a price, say), never zero:
quote `usd_priced` as "at least". When `status` cannot run the query, its `agents` is null and
`unavailable` says why, which does not mean that nothing was spent.

## Predict, then close

Do this once per level, so that the cost model is checked against what the level really cost.

1. Before dispatching, call the MCP server's `ledger_predict` with the planned topology: one session
   per agent and role, with the roles as the plugin names them (`calibrated_as` resolves each to a
   calibration). `prices` are USD per million tokens. Label each session so that `ledger_close` can
   find its agent: an agent answers a session when its role is the session's `role` **and** the label
   is its leaf (the `leaf:` line of its brief, which the registry keeps: write the path as it is there
   or its last component, the leaf's slug), its dispatch name (`Your name is ...`), its type or the type after the prefix. A leaf's implementer and reviewer share the leaf and
   differ in role, so each takes its own session; a role-only session (no label) takes any agent of
   that role; an agent of another role never takes a label. A session no agent answers is a
   `missing_agent`; an agent no session names is `unpredicted`, and its spend is reported apart.
2. Keep the level id and the returned `id` in the level's notes.
3. After the level is closed, call `ledger_close` with the level id, and with the level's restarts
   and merges (below).
4. When a matched agent's cost is not wholly known, the close has `actual_usd` null: no verdict and no
   drift notice. `actual_usd_priced` is the known part and `notes` names the agents. The level is
   closed all the same. When the query cannot run, the close is refused and the level stays open.
5. A drift notice means the actual spend left the predicted interval. Handle it as the loop skill
   says. Do not tune numbers: the model, its parameters and the policy values change only through a
   measurement and a source.
6. A session predicted through an unmeasured proxy (the record's `calibration` says `unmeasured`) is a
   reason to measure that role, not to adjust the prediction.

```json ledger_predict
{"level": "<level id>", "topology": {"sessions": [{"role": "<role>", "label": "<leaf or dispatch name>", "n": 40}]}, "prices": {"u": 3, "r": 0.3, "w": 3.75, "y": 15}}
```

```json ledger_close
{"level": "<level id>", "restarts": [{"session": "<agent id>", "transcript_path": "<session dir>/subagents/agent-<agent id>.jsonl"}]}
```

Restarts are filed in the `ledger_close` call, once for each worker of the level, not at each
dispatch: K is counted over the whole first segment, which is complete only when the worker has
ended. Each item of `restarts` is `{"session": "<agent id>", "transcript_path": "<path>"}`, the path
absolute (ids: `registry_list`). `brief_tokens` and `brief_files` are estimated from the transcript
when omitted.

Claude Code keeps transcripts under `projects/` in its config folder (`$CLAUDE_CONFIG_DIR`, else
`~/.claude`), not in the project. A session's transcript is `<session id>.jsonl`, and each of its
workers' is `<session id>/subagents/agent-<agent id>.jsonl` beside it. Find a worker's transcript by
searching `projects/` for that file name, `agent-` prefix included, and skip a worker whose transcript
you cannot find. When you started from a hand-off note, file your own session too: its `session` is
the name of the folder that holds your workers' `subagents/`, and its transcript is that name plus
`.jsonl`. The ledger reads only Claude Code transcripts, so on another host leave `restarts` out.

Each item of `merges` is `{"child": "<agent id>", "leaves": ["<leaf>", ...], "transcript_path": "<path>"}`
(or `calls` instead of the transcript), for a child that held several leaves. Merges exist only where
the loop skill describes them. The close is filed even when an item cannot be: the result lists each
item under `filed` or `errors`.

## The records

Everything is under the plugin's store folder, `<store>` below the lab root that `status` returns (`lab_root`), except the policy and price files.

| File | Written by | One line or file is |
|---|---|---|
| `harness.jsonl` | the hooks | an event of one agent: `start`, `note` (a budget note sent), `deny` (the git guard's and the record guard's: `guard`, `rule`, `command`, `tool`, ids, and the record guard's `path`; the hand-back check's `deny` has `expected` instead), `end`, `handoff`, `warn` |
| `agents.jsonl` | the SubagentStart hook | one started agent: id, name, role, leaf (a line may come again with the leaf and name added: the last line of an id counts) |
| `ledger.jsonl` | `ledger_predict`, `ledger_close` (with its `restarts` and `merges`), and the loop skill's `review` script where it has one | a `predict`, `close`, `review`, `restart` or `merge` record. Append-only, capped at 32 MiB (archive it then) |
| `handbacks/` | the hand-back hook | one file per finished agent: its report, verbatim |
| `leaves.jsonl` | `/leaf` (murmuration-software only) | a leaf's worktree, branch and target dir when created (`new`) and removed (`done`) |
| `handoffs/` | the lead, through `handoff.py` (murmuration-software only) | one hand-off note per fresh lead session |
| `.harness/` | the budget hook, `murmuration usage` | per-agent state, usage records and locks. Internal, git-ignored; do not edit |
| `.murmuration/policy.json` (project root), `~/.config/murmuration/policy.json` | you | policy overrides (below) |
| `.murmuration/prices.json` (project root), `~/.config/murmuration/prices.json` | you | prices of models the hook cannot price itself (format: the plugin's README) |

Nothing here is edited by hand except the policy and price files. A wrong record is corrected by a new record, not
by rewriting a line. A hook denies an agent's write, append, truncation, move or delete of a `.jsonl` here, of
`handbacks/` and of `.harness/` (a `Bash` command that names one, or a `Write` or `Edit` of one) and logs the deny
(`guard: "records"`); reading them is allowed. It reads command text and is no sandbox: a program kept in a
file, or a path built at run time, is not seen.

## Reading a drift notice

A close outside the predicted interval raises one notice. Read it in this order:

1. **The head**: the actual USD, the interval, the side (above or below), the model and its version.
2. **The parameter with the largest share of the miss.** This is the one to re-measure first.
3. **What was not compared**: the lead's own session, spend by agents no planned session matched
   (`unpredicted_usd`), planned agents that never ran, agents still running. Any of these makes the
   actual a partial picture. Check them before trusting the miss.
4. **Unmeasured proxies**: roles predicted through another role's calibration. A miss there is a
   reason to measure that role.
5. **The advice**: re-measure the parameter, or swap `policy.cost_model`. Never widen the interval or
   tune a value to make the miss go away. The interval is wide on purpose, so a miss is a signal.

If the model changed between predict and close, the notice gives the inside or outside call only,
with no attribution.

## Overriding a policy value

Create `.murmuration/policy.json` at the project root for one project, or `~/.config/murmuration/policy.json`
(below `%USERPROFILE%` on Windows) for all your projects; both have the same format. An entry replaces the plugin's whole entry and
must carry a `source`: a citation: where the value comes from, with a date.

```json
{
  "policy": {
    "lambda": {"value": 12, "source": "<where it comes from>: <why>, <date>"}
  },
  "plugins": {
    "<plugin name>": {"policy": {"lead.handoff_at": {"value": 200000, "source": "..."}}}
  }
}
```

The order is: the plugin's profile, then your user file, then the project's, and in each file the top-level
`policy`, then `plugins.<name>.policy`; a later entry wins, and `calibrated_as` is merged role by role. Call
`policy_show` afterwards: it lists every value with its source and the file that set it, and marks the
overridden ones. To a tool a malformed file is an error that names it; a hook skips that file and applies
the others.

Keys: `lambda`, `reviewers.per_leaf`, `reviewers.on_tie`, `lead.continuity` (`handoff` or `compact`),
`lead.handoff_at`, `worker.turn_limit`, `restart_overhead_K`, `compaction_floor`, `price_ratios`,
`scout.when`, `cost_model`, `calibrated_as`.
