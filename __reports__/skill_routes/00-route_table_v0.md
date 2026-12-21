---
type: findings
topic: skill_routes
date: 2026-12-20
version: v0
prior-version: none
key-metric: shell commands shown for a step that has an MCP tool: 0 (prior: 5, delta: -5)
decision-required: confirm
---

# Skill routes — Findings (v0)

Date: 2026-12-20

## Headline Result

metric: shell commands that the skills show for a step an MCP tool covers
value: 0
unit: commands (fenced blocks or table cells)
prior: 5 (the guide: 1 table row and 1 `ledger.py restart` block; build-loop: `restart` and `merge` blocks; research-loop: a `restart` block)
direction: down

Context: in live-proof runs 3 and 4 the leads made 0 MCP calls and 28 and 33 Bash calls to plugin scripts (defect 9).
The skills showed `ledger.py restart` and `merge` next to the tool steps, yet `ledger_close` already takes `restarts` and
`merges`. The fix is in the docs only: no tool, script or hook changed.

## Results Tables

### The MCP server's tools (from `mcp_tools/`, one module per tool)

`cost_predict`, `ledger_close`, `ledger_predict`, `policy_show`, `registry_list`, `status`. There is no `ledger_review`.

### Every step, its route, and the one skill that describes it

| Step | Route | Described in |
|:--|:--|:--|
| Know the numbers in force | tool `policy_show` | murmuration-guide |
| Compare candidate plans for a level | tool `cost_predict` | murmuration-guide |
| Commit to a plan: predict the level, label each session by role and label (rule kept as it was) | tool `ledger_predict` | murmuration-guide (the loop skills give each plugin's roles, label and example) |
| See who spends what, who was started for which leaf | tools `status`, `registry_list` | murmuration-guide |
| See the last prediction against its actuals | tool `status` (`ledger` field) | murmuration-guide |
| Score the level | tool `ledger_close` | murmuration-guide |
| File restarts (K): workers, and the lead after a hand-off | tool `ledger_close` `restarts` | murmuration-guide (build-loop adds the lead's own session) |
| File merges (calls per leaf) | tool `ledger_close` `merges` | murmuration-guide (software only; research says none) |
| Read a drift notice / where it is recorded | tool result | murmuration-guide / each loop skill |
| Override a policy value | edit `.murmuration/policy.json`, then tool `policy_show` | murmuration-guide |
| Quote spend (research) | tool `status` or `/lab-status` | research-loop, "Labels" |
| File a reviewer verdict, or a late defect | script `ledger.py review [--late]` (no tool yet) | build-loop, "Script steps" |
| Create, list, remove a leaf's worktree, branch, target dir | script `/leaf` (`leaf.py`) | the `/leaf` command |
| Write the hand-off note, print the start command | script `handoff.py write`, `handoff.py start` | build-loop `references/handoff.md` |
| Start a lab, record a new question | script `/lab` (`lab_init.py`) | the `lab` skill |
| Puzzles, claim states, spend from the transcripts | script `/lab-status` (`lab_status.py`) | the `lab-status` skill |
| Raise a worker's budget (research) | message with `Budget:` / `Time:` lines | research-loop `references/briefs.md`, "Limits" |

Why a step is a script is said once, in murmuration-guide "Tool or script". The server is read-only apart from the two
ledger tools, by design, so worktrees, branches, note files and printed commands stay scripts; a record no tool files
yet stays a script until one does.

### Files changed

| Artifact | Change |
|:--|:--|
| core murmuration-guide (vendored to both plugins) | new "Tool or script" section; restarts and merges go through `ledger_close`; `status` row for the last prediction; no shell block |
| build-loop | the `restart` and `merge` blocks are gone, folded into the `ledger_close` example; "Script steps" table; `verdict.py` path dropped |
| research-loop, `waves.md`, `working_defaults.md` | the `restart` block is gone; "Script steps" table; spend from `status` or `/lab-status`; budget-raise rule in `briefs.md` only |
| research README, core README | the research README listed 3 tools on a "read-only" server: it has 6 now, and the 2 ledger tools write |
| `scripts/e2e_family.py` (repository gate, not shipped) | the docs check runs the `ledger_close` examples and requires their restart and merge records; it allows a `ledger.py` block only for `review` |

## Observations

| Signal | Baseline / Expected | Observed [source] | Interpretation |
|--------|--------------------|--------------------|----------------|
| Shell blocks for tool steps | 0 | 0 after, 5 before [source: scan of `core/skills`, `plugins/*/skills`, agents, commands, READMEs] | Goal met |
| Shell commands left in skills | only steps with no tool | `ledger.py review`, `handoff.py`, `leaf.py` (via `/leaf`), `lab_init.py`, `lab_status.py`, the verifiers' `cat >>` claim append, `git commit -- <paths>` [source: same scan] | Each is a step with no plugin tool |
| `ledger_close` with `restarts` and `merges` | files the records the scripts filed | software files merge and restart, research files restart, `errors` empty [source: `e2e_family.py`] | The tool route does all the script route did |
| Text that speaks to an editor (history, "replaces", "said once", "yet … until") | 0 | 0 after the authoring pass. 4 phrases removed: "this guide gives no shell command", "a record no tool files yet is a script until one does", "why, once, is in" and "is said once" [source: read-through of the edited skills, references and READMEs against skill-creator and the Agent Skills best-practices page] | Each skill states only what to do, and why where the agent needs the reason (why a step is a script) |
| Tool names | qualified as `server:tool` (best practices) | Not qualified per call. The guide names the server once (the plugin's own), and each loop skill names it at its "Predict, then close" [source: same read-through] | Kept: one server per plugin. Qualifying every mention would add noise to the shared core text |
| Gates | all pass | both plugins' 36 selftests, `vendor_core --check`, `check_core_generic` (and `--selftest`), `check_text_io`, `manifest_matches`, `golden_hooks --check`, `e2e_handoff`, `e2e_family` (0 failures), `cz check` on the range [source: local run] | Green locally; CI not run (nothing pushed) |

## Contradictions & Surprises

- The brief listed a `ledger_review` tool, but no such tool exists. Filing a review stays a script, and adding the tool is a follow-up.
- Restarts and merges never needed a script: `ledger_close` took them from the start. Only the docs pointed the other way.
- The research README called the server read-only with 3 tools. That text was 3 tools behind.

## Steering Questions

- [now] Is it acceptable to adapt `scripts/e2e_family.py`? It is a repository gate, not a shipped script. Without the change it would require the `ledger.py restart` and `merge` blocks this work removes.
- [now] PR lane: the commits are `docs(skills)` and `docs(readme)` under `plugins/**` and `core/**`, so the PR releases nothing. Self-merge PR, or reviewed PR because it changes a gate? The recommendation is reviewed, by the doubt rule.
- [next run] Do leads now call the tools? The next live proof should count MCP calls against Bash calls per lead, as runs 1, 3 and 4 did.
- [later] Add a `ledger_review` tool (hand-back path and leaf in, a `review` record out), so the last ledger script step becomes a tool.
- [later] Two agent files repeat the verifiers' claim-append rule (`reproducer`, `proof-adversary`). It is left alone here because those prompts come from measured waves.

## Pointers

- Branch `docs/skill-routes`, commits `adf0455`, `d2bc909`
- Tool modules: colgrep "MCP tool module TOOL name" in `core/python/mcp_tools`
- Skills: colgrep "Tool or script" in `core/skills`; "Script steps" in `plugins/*/skills`
- Gate: colgrep "check_skill_examples" in `scripts/`
