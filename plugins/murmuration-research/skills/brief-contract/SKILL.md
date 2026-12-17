---
name: brief-contract
description: The contract for writing a brief, a hand-off note or a subagent prompt: four parts in order (goal, decisions already made, constraints, when done), code located through colgrep rather than pasted, files named only as the artefact to change or a contract to obey. Load before writing any prompt for a subagent, any hand-off note, or a lead's own hand-off.
---

# Brief contract

A brief is read by an agent that starts with nothing. Every token in it is paid again at each
restart, and every file it names is opened. This contract keeps briefs short and complete. It
applies to subagent prompts, hand-off notes and a lead's own hand-off alike.

## The four parts

Write these four, in this order, and nothing else.

1. **Goal.** What the reader produces and why, in a few sentences. Why: a reader who knows the
   purpose makes the right call where the brief is silent.
2. **Decisions already made.** What was settled, with the reason when it is not obvious. Why: the
   reader does not reopen it, and does not spend budget rediscovering it.
3. **Constraints.** Environment (worktree, branch), git rules, budget, cleanup of what the reader
   creates, what must not be touched. Why: these are the failures that cost the others.
4. **When done.** The gates the reader can run itself, and the shape of the report it returns.
   Why: without a stopping rule the reader stops too early or never.

## Locating code

Point to colgrep semantic search and the path to search in. Do not paste code, and do not describe
where it lives in prose the reader must trust. Why: the reader finds current code with one query,
while pasted code is stale on arrival and is paid for twice.

## Naming files

Name a file only when it is the artefact to change or a contract to obey (a spec, a schema, a
format). Never list files exhaustively. Why: the reader opens every file named, so each name adds
reads, raising the restart overhead K and the input cost, and the list goes stale.

Good:

```
Goal: add a `restart` record to the ledger writer.
Decided: JSON lines; K comes from restart_overhead.py, not recomputed.
Constraints: worktree <path>, branch task/x; no push; delete scratch files.
Done when: `pytest -k restart` passes; report SHA and test output in under 100 words.
Find the writer with colgrep in <path>. Artefact: the ledger writer. Contract: architecture §4.3.
```

Bad:

```
Read these before starting: a.py, b.py, c.py, d.py, e.py, f.py, g.py, h.py ...
(thirty more files "for context"), then add restart records.
```

The bad brief has no goal, no decisions, no stop rule, and makes the reader open everything.

## Hand-off notes

A lead's hand-off follows the same four parts. Its content: roadmap status, open reviews, the agent
registry, decisions made, and colgrep pointers to what the successor will need. Name no file the
successor does not have to change or obey.

## How this is measured

The ledger writes a `restart` record per session: `brief_tokens`, `brief_files`, `K_calls`. If
this contract works, K stays flat or falls as brief length and named files fall. A positive
correlation of K with `brief_files` or `brief_tokens` means briefs are drifting from the contract.
