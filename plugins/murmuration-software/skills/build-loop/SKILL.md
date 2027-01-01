---
name: build-loop
description: Defines the working procedure of a Murmuration software team: the lead's loop from design through roadmap, dispatch, review and integration to hand-off, and where the implementer, reviewer and scout role texts live. Use at the start of every session in a software project, and when writing a brief, dispatching a leaf, integrating a branch or handing the lead's work to a successor.
---

# Build loop

The lead owns the design and the roadmap; implementers build one leaf each; a reviewer judges each
[REVIEW] leaf. Where this skill needs a policy number, it names the key; `policy_show` lists the
values in force. Every step that has an MCP tool goes through it (the `murmuration-guide` skill,
"Tool or script"); the few steps that are scripts are in "Script steps" below.

## Roles

| Role | Agent type | Role text |
|:--|:--|:--|
| lead | the main session (`murmuration-software:lead`) | this skill |
| implementer | `murmuration-software:implementer` | `references/implementer.md` |
| reviewer | `murmuration-software:reviewer` | `references/reviewer.md` |
| scout | `murmuration-software:scout` | `references/scout.md` |

## The loop

1. **Frame.** First, create `__opificium__/` in the project root if it is missing, before any agent is
   dispatched: the hooks act only in a project that has it, so budgets and records run from the first
   scout. Then restate the request in the person's words and fix the scope.
2. **Design.** Write the architecture report. Dispatch a scout here only when a design question
   needs semantic information that is expensive to retrieve (`scout.when` states the rule). A scout
   is never a pre-leaf step: a leaf whose design question is still open goes back to design.
3. **Roadmap.** Decompose the design with the project's roadmap tool into leaves ordered by
   dependency, and mark [REVIEW] leaves.
4. **Per level.**
   - Dispatch the level's implementers as background subagents, one worktree per leaf, created with `/leaf new`. Each brief
     follows `brief-contract`: goal, decisions, constraints, done-when; colgrep to locate code;
     files only as artifacts or contracts. Workers run without a turn limit (`worker.turn_limit`).
   - Start one reviewer per [REVIEW] leaf when its implementer reports (`reviewers.per_leaf`). Add a
     second only when `lambda` exceeds the break-even value strictly; on a tie `reviewers.on_tie`
     decides. Implementer and reviewer talk directly.
   - Handle completions once per level, not per message: read each report and verdict together.
   - Predict before dispatching and close after integrating: see "Predict, then close".
5. **Verdicts.** `ACCEPT` goes to integration. `FIX` returns to the implementer. `DRIFT` and
   `OVER-DEFENCE` send the leaf back with the finding. `ESCALATE` and any spec defect a report
   names are yours: amend the spec or ask the person, then re-dispatch. Never ask an implementer
   to work around a defect. Format: `references/reviewer.md`; filing the verdict (below) parses it.
6. **Integrate.** For each accepted leaf: rebase onto the integration tip, re-verify the gates,
   then `git merge --no-ff`. Never push unless asked.
7. **Cleanup.** `/leaf done` each merged leaf; `/leaf list` shows leftovers. Remove the scratch files and processes you created, per level.

## Predict, then close

Once per level, follow "Predict, then close" in the `murmuration-guide` skill, with the roadmap
level as the level, the plugin's `tools` MCP server's `ledger_predict` and `ledger_close`, and
the roles `implementer`, `reviewer` and `scout`. Label each session by its leaf: its slug, as
`/leaf new` prints it, or the full `leaf:` path of the brief (the guide gives the matching rule: role
and label must both match). Software differs in three ways:

- Record a drift notice in the level's notes in the roadmap, with the prediction id.
- `restarts` in the `ledger_close` call covers each worker of the level, and your own session when
  you started from a hand-off note.
- `merges` in the same call covers each child that held several leaves. Reviews have no tool: file
  each accepted reviewer verdict with the `review` script (below).

```json ledger_predict
{"level": "level-1", "topology": {"sessions": [{"role": "implementer", "label": "leaf-alpha", "n": 40}, {"role": "reviewer", "label": "leaf-alpha"}]}, "prices": {"u": 3, "r": 0.3, "w": 3.75, "y": 15}}
```

```json ledger_close
{"level": "level-1", "restarts": [{"session": "a1", "transcript_path": "<session dir>/subagents/agent-a1.jsonl"}], "merges": [{"child": "a1", "leaves": ["leaf-alpha", "leaf-beta"], "transcript_path": "<session dir>/subagents/agent-a1.jsonl"}]}
```

## Script steps

These steps have no MCP tool (the `murmuration-guide` skill, "Tool or script", says why). Every
other step of this skill is a tool or the agents' own work.

| Step | Command | Described in |
|:--|:--|:--|
| Create, list and remove a leaf's worktree, branch and target dir | `/leaf new GROUP/LEAF`, `/leaf list`, `/leaf done SLUG` | the `/leaf` command |
| Write the hand-off note and print the start command | `handoff.py write`, `handoff.py start` | `references/handoff.md` |
| File a reviewer verdict, after you accept it | the `review` command below, on the reviewer's hand-back (the verdict block ends it) | here |
| File a defect found after the merge | the same command with `--late`, on a file of lines `- <area>: <defect>` | here |

```sh ledger_review
python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py" review leaf-alpha __opificium__/handbacks/reviewer-alpha.md
```

`--lab` is not needed inside the project. The leaf is its slug, as in the `ledger_predict` labels.

## Hand-off

`lead.continuity` selects hand-off or compaction; the project's `.murmuration/policy.json`, or the user's
`~/.config/murmuration/policy.json` below it, may override it and `lead.handoff_at`. In `compact` mode the host compacts the session, and the SessionStart
`compact` brief reloads the open leaves, open reviews, the registry and the pointers of the latest hand-off note. In `handoff` mode, when the budget
hook's notice arrives, read `references/handoff.md` and follow it: it writes the note, prints the start
command and stops your dispatching.
