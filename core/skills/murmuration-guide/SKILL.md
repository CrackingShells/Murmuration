---
name: murmuration-guide
description: Explains how a Murmuration plugin's parts work together: which MCP tools to combine for a purpose (check the numbers in force, compare plans, predict a level, see who spent what, score a level), what each file in the plugin's store records, how to read a cost drift notice, and how to override a policy value for one project. Use it when a person or an agent asks what a Murmuration file or notice means, how much a level cost or will cost, why a budget note or a hand-off notice appeared, or how to change λ, the hand-off point, the reviewer rule or the cost model, even if they do not say "Murmuration".
---

# Murmuration guide

This plugin has four parts. The agents do the work. The skills tell them how. The hooks run around
every event and record what happened. The MCP server answers questions about those records and files
predictions. This guide covers the MCP server and the records. The loop skill of each plugin says when
to use them.

## The tools, by purpose

| Purpose | Tools, in order | Writes |
|---|---|---|
| Know the numbers in force | `policy_show` | nothing |
| Compare candidate plans for a level | `cost_predict`, once per candidate topology | nothing |
| Commit to the chosen plan | `ledger_predict`. Keep the id it returns | one `predict` line in the ledger |
| See who is spending what, at any time | `status` (spend per agent), `registry_list` (who was started, for which leaf) | nothing |
| Score the level once it is merged | `ledger_close` with the id | one `close` line, plus a drift notice when outside |
| Measure what the model leaves open (restart overhead K, reviewer catches, merged leaves) | the `ledger.py` script beside the hooks: `review`, `restart`, `merge`. The loop skill says when | one line per record |

A level is predicted once and closed once. Predict before you dispatch: agents started before the
prediction are not counted in its actuals.

## The records

Everything is under the plugin's store folder (`status` prints its path), except the override.

| File | Written by | One line or file is |
|---|---|---|
| `harness.jsonl` | the hooks | an event of one agent: `start`, `note` (a budget note sent), `deny` (the git guard), `end`, `handoff`, `warn` |
| `agents.jsonl` | the SubagentStart hook | one started agent: id, name, role, leaf |
| `ledger.jsonl` | `ledger_predict`, `ledger_close`, `ledger.py` | a `predict`, `close`, `review`, `restart` or `merge` record. Append-only, capped at 32 MiB (archive it then) |
| `handbacks/` | the hand-back hook | one file per finished agent: its report, verbatim |
| `leaves.jsonl` | `/leaf` (software) | a leaf's worktree, branch and target dir when created (`new`) and removed (`done`) |
| `handoffs/` | the lead, through `handoff.py` (software) | one hand-off note per fresh lead session |
| `.harness/` | the budget hook | per-agent state and locks. Internal, git-ignored; do not edit |
| `.murmuration/policy.json` (project root) | you | the policy override (below) |

Nothing here is edited by hand except the override. A wrong record is corrected by a new record, not
by rewriting a line.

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

Create `.murmuration/policy.json` at the project root. An entry replaces the plugin's whole entry and
must carry a `source`: a claim id or a person, with a label and a date.

```json
{
  "policy": {
    "lambda": {"value": 12, "source": "<person or claim id>: <why>, <date>"}
  },
  "plugins": {
    "<plugin name>": {"policy": {"lead.handoff_at": {"value": 200000, "source": "..."}}}
  }
}
```

The order is: the plugin's profile, then the top-level `policy`, then `plugins.<name>.policy`. Run
`policy_show` afterwards: it lists every value with its source and marks the overridden ones. A
malformed file is an error, not a silent fallback.

Keys: `lambda`, `reviewers.per_leaf`, `reviewers.on_tie`, `lead.continuity` (`handoff` or `compact`),
`lead.handoff_at`, `worker.turn_limit`, `restart_overhead_K`, `compaction_floor`, `price_ratios`,
`scout.when`, `cost_model`, `calibrated_as`.
