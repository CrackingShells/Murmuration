---
name: lab-status
description: Shows the state of the Murmuration research lab in the current project: open puzzles, the current state of every claim, and spend in USD. Use when the user runs `/lab-status` or asks what is open, where the claims stand or what the lab has cost so far.
user-invocable: true
allowed-tools: Bash(python3 *lab_status.py*)
---

# /lab-status

Prints what is open in the lab, what each claim currently stands at, and what the work has cost
so far in USD. It changes no file of the project; what it read of the transcripts is kept in
`__statera__/.harness/`.

Run it from the project folder (the one that holds `__statera__/`):

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/lab_status.py"
```

Show the output to the user as it is. Then add at most a few lines of your own: how many puzzles
are open and which, which claims need a decision, and anything printed on a `!` line.

## Reading the output

**Open puzzles** are puzzles raised in `__scrupuli__/` that no closed wave note has disposed of.
A closed wave note disposes of a puzzle when its id is followed by `followed:` or `parked:`.

**Claims** show one state each, the weakest of the verifiers' latest verdicts. The states, and what
each asks of the author, the verifier or the PI, are defined in the `research-loop` skill under
"Verdicts and the current label". No note, report or synthesis states a claim above its current state.

**Warnings** are lines starting with `!`. They mean the script could not read something as
specified, and what it could not read is not counted. They report:

- a puzzle heading that is not an id (`S-wNN-<agent name>-<n>`, characters `a-z 0-9 -`);
- a duplicate puzzle id;
- a verdict section with no `verdict:` line, or with a value outside the verdict vocabulary;
- a claim with no `label:`;
- a `supersedes:` that names no claim;
- a PI decision section that is malformed or cannot be applied;
- a `prices.json` or one of its rows that cannot be used, a session's transcript, a record file or
  an agent's requests that could not be read, or a missing `git`.

Fix the file named in the warning, or tell the user; do not ignore it.

**Spend** is counted by the plugin's program (`murmuration usage`) and is in USD.

- The sessions counted are those that ran in the project folder, below it, or in another git
  worktree of the same repository (without `git`, only the project folder). The sessions of a
  removed worktree are not listed.
- A `final` session shows Claude Code's own record of its tokens. Its USD is Claude Code's figure
  (`USD from: Claude Code`), or the record priced with `prices.json` where that figure does not apply
  (`prices`). Claude Code's figure is at public prices, so for a session from before this version that
  ran behind another endpoint, which is not on record, it is not what was paid. The record is shown only while it covers the session's transcripts: none of their
  requests is newer than it or counted in another session, and it has at least their input, cache
  read and cache write tokens. Else the session is `live`; a fork is one such case. A final
  record can hold calls that no transcript has, which a live count does not cover, and a compaction
  after the record may be missing from it.
- A `live` session is counted from its transcripts. Some output counts are estimates, so the figure
  can be above or below the real one: do not call it a lower bound.
- `unknown` is a cost that cannot be told, never zero. `incomplete` marks a sum with an unknown part:
  quote it as incomplete. A session from before this version with no final record shows its tokens
  and an unknown cost. A `prices.json` row with `"endpoint": "*"` for its model, in
  `.murmuration/prices.json` or `~/.config/murmuration/prices.json`, prices it.
- The agent table is a live count, also for final sessions, so it need not add up to the totals.
- If spend is `unavailable`, or no transcripts are found, the output says so; do not estimate.
- `--spend [--project DIR]` prints only this section, for a folder that is not a lab.

If the project has no `__statera__/` folder the script says there is no lab; tell the user to
start one with `/lab <question>`.
