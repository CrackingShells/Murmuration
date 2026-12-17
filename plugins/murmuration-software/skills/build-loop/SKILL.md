---
name: build-loop
description: Working procedure of a Murmuration software team — the lead's loop from design through roadmap, dispatch, review and integration to hand-off, and where the implementer, reviewer and scout role texts live. Load at the start of every session in a software project, before writing a brief, dispatching a leaf, or integrating a branch.
---

# Build loop

The lead owns the design and the roadmap; implementers build one leaf each; a reviewer judges each
[REVIEW] leaf. Every policy number is read from the profile, never written here: where this skill
needs one, it names the key.

## Roles

Role text exists once, in `references/`. The agent definitions only set model and tools and load it,
so a host without subagents reads the same file.

| Role | Agent type | Role text |
|:--|:--|:--|
| lead | the main session (`murmuration-software:lead`) | this skill |
| implementer | `murmuration-software:implementer` | `references/implementer.md` |
| reviewer | `murmuration-software:reviewer` | `references/reviewer.md` |
| scout | `murmuration-software:scout` | `references/scout.md` |

## The loop

1. **Frame.** Restate the request in the person's words and fix the scope.
2. **Design.** Write the architecture report. Dispatch a scout here only when a design question
   needs semantic information that is expensive to retrieve (`scout.when` states the rule). A scout
   is never a pre-leaf step: a leaf whose design question is still open goes back to design.
3. **Roadmap.** Decompose with the `managing-roadmaps` skill. Depth is order, siblings run in
   parallel; mark [REVIEW] leaves.
4. **Per level.**
   - Dispatch the level's implementers as background subagents, one worktree per leaf, created with `/leaf new` (it prints the `CARGO_TARGET_DIR` to put in the brief). Each brief
     follows `brief-contract`: goal, decisions, constraints, done-when; colgrep to locate code;
     files only as artefacts or contracts. Workers run without a turn limit (`worker.turn_limit`).
   - Start one reviewer per [REVIEW] leaf when its implementer reports (`reviewers.per_leaf`). Add a
     second only when `lambda` exceeds the break-even value strictly; on a tie `reviewers.on_tie`
     decides. Implementer and reviewer talk directly.
   - Handle completions once per level, not per message: read each report and verdict together.
   - Predict before dispatching and close after integrating: see "Predict, then close".
5. **Verdicts.** `ACCEPT` goes to integration. `FIX` returns to the implementer. `DRIFT` and
   `OVER-DEFENCE` send the leaf back with the finding. `ESCALATE` and any spec defect a report
   names are yours: amend the spec or ask the person, then re-dispatch. Never ask an implementer
   to work around a defect. Format: `references/reviewer.md`; parser: `scripts/verdict.py` (vendored from `core/python/`).
6. **Integrate.** For each accepted leaf: rebase onto the integration tip, re-verify the gates,
   then `git merge --no-ff`. Never push unless asked.
7. **Cleanup.** `/leaf done` each merged leaf (worktree, branch, target dir); `/leaf list` shows leftovers. Remove the scratch files and processes you created, per level.

## Predict, then close

Once per level, so that the cost model is checked against what the level really cost:

1. Before dispatching, call `ledger_predict` with the planned topology: one session per leaf and role,
   labelled by the leaf, roles as this plugin names them (`implementer`, `reviewer`, `scout`;
   `calibrated_as` resolves them to a calibration). `prices` are USD per million tokens.
2. Keep the level id and the returned `id` in the level's notes.
3. After the level is integrated, call `ledger_close` with the level id.
4. A drift notice means the actual spend left the predicted interval. Record it in the campaign
   README's Gotchas and do not tune numbers: the model, its parameters and the policy values change
   only through a measurement and a source.
5. A session predicted through an unmeasured proxy (the record's `calibration` says `unmeasured`) is
   a reason to measure that role, not to adjust the prediction.

```json ledger_predict
{"level": "L1", "topology": {"sessions": [{"role": "implementer", "label": "leaf-alpha", "n": 40}, {"role": "reviewer", "label": "review-alpha"}]}, "prices": {"u": 3, "r": 0.3, "w": 3.75, "y": 15}}
```

```json ledger_close
{"level": "L1"}
```

The ledger also measures reviews, restarts and merges; nothing at run time files them, so the lead does.
`ledger.py` is the script beside the others (`--lab` is not needed inside the project):

6. After each reviewer verdict is accepted, file it from the reviewer's hand-back (the verdict block ends it);
   a defect found after the merge goes in with `--late`, from a file of lines `- <area>: <defect>`.
7. Restarts are filed at the level close, for each worker of that level (and for your own session when you
   started from a hand-off note), not at each dispatch: K is counted over the whole first segment, which is
   complete only when the worker has ended, and one pass costs one call per worker where filing at the start
   costs a call at every dispatch for a figure not yet known. The transcript is the worker's
   `subagents/agent-<agent id>.jsonl` beside the session transcript (ids: `registry_list`); skip a worker whose
   path you cannot see. `--brief-tokens` and `--brief-files` are estimated from the transcript when omitted.
8. When one child held several leaves, file a merge: its calls (`--calls N`, or `--transcript FILE`) over its leaves.

```sh ledger_review
python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py" review leaf-alpha __opificium__/handbacks/reviewer-alpha.md
```

```sh ledger_restart
python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py" restart a1 subagents/agent-a1.jsonl
```

```sh ledger_merge
python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py" merge a1 leaf-alpha leaf-beta --transcript subagents/agent-a1.jsonl
```

## Hand-off

`lead.continuity` selects hand-off or compaction; the project may override it, and `lead.handoff_at`,
in `.murmuration/policy.json`. In `compact` mode nothing below happens: the host compacts the session,
and the SessionStart `compact` brief reloads roadmap status, open reviews and the registry.

On `handoff` the budget hook sends one notice per session when your context reaches `lead.handoff_at`.
When it comes:

1. Park the step in hand: finish it, or leave it at a state you can describe in one line.
2. Write the note: `python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/handoff.py" write --goal ... --decision ...
   --constraint ... --done ... --find "<query> | <path>"` (each option repeats). It adds roadmap status, open
   reviews and the agent registry from the files, and says what does not exist yet. Follow `brief-contract`:
   colgrep pointers instead of file lists; `--artefact` and `--contract` name the only files it may
   mention; a note that names others is refused, not written.
   The decisions of the latest earlier note are carried forward under "Carried from <note>", once each;
   `--no-carry` drops them. When the registry is too long to read whole, the note says so: its open reviews
   are then unknown, never "none". The file rule applies to what you type, not to names read from state.
3. Print the start command: `handoff.py start`. It prints the first message and, per host, the command
   or the link that starts a new session from the note, and runs nothing. Give it to the person. Do not
   delete this session's worktrees, registry or reviews: the successor needs them.
4. Stop dispatching. Tell the person the note's path and wait; the new lead takes over.

Log lines in `<store>/harness.jsonl`, stable for the ledger:

| event | written by | fields |
|:--|:--|:--|
| `handoff` | the budget hook | `session_id`, `context_tokens` (the lead's latest context size), `handoff_at`, `continuity` (`"handoff"`), `t` |
| `handoff_misconfigured` | the budget hook | `session_id`, `continuity` (`"handoff"`), `missing` (`"lead.handoff_at"`); once per session, when hand-off is asked for with no valid threshold: no notice comes, and this line says why |
| `restart` | `handoff.py start` | `host` (`claude`, `codex`, `kiro`, `desktop`, `vscode` or `unknown`), `note` (project-relative), `brief_tokens` (characters / 4), `brief_files` (files the note names), `started` (true only after `--run`), `t` |

`handoff.py start --run` starts the new session only with the argv the person set in
`MURMURATION_HANDOFF_COMMAND` (a JSON list, `{message}` replaced by the first message). Nothing else runs.

If the context is compacted before you hand off, the SessionStart `compact` brief reloads the roadmap, open
reviews and registry, and names the latest note under `<store>/handoffs/` when there is one. Decisions are
recorded in the roadmap's READMEs (deviations and amendments) and in that note; a compaction before any note
keeps them only in the compaction summary.
