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
5. **Verdicts.** `ACCEPT` goes to integration. `FIX` returns to the implementer. `DRIFT` and
   `OVER-DEFENCE` send the leaf back with the finding. `ESCALATE` and any spec defect a report
   names are yours: amend the spec or ask the person, then re-dispatch. Never ask an implementer
   to work around a defect. Format: `references/reviewer.md`; parser: `scripts/verdict.py` (vendored from `core/python/`).
6. **Integrate.** For each accepted leaf: rebase onto the integration tip, re-verify the gates,
   then `git merge --no-ff`. Never push unless asked.
7. **Cleanup.** `/leaf done` each merged leaf (worktree, branch, target dir); `/leaf list` shows leftovers. Remove the scratch files and processes you created, per level.

## Hand-off

`lead.continuity` selects hand-off or compaction. On hand-off, write the note under `brief-contract`:
roadmap status, open reviews, the agent registry, decisions made, colgrep pointers to what the
successor needs; name no file it need not change or obey.
