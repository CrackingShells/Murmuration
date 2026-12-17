---
name: research-loop
description: Working procedures of a Murmuration research team — roles and agent types, how to name agents and identifiers, the formats of claims, verdicts, puzzles and wave notes, the claim labels and what each verdict does to them, and the order in which an author and a verifier work. Load at the start of every session in a Murmuration lab project, and before writing a brief, a claim, a verdict, a puzzle or a wave note.
---

# Research loop

A Murmuration team works in waves inside a lab project. The principal investigator (PI) explores
and decides which hunches become claims. Authors turn hunches into labelled claims. Verifiers
check claims independently, then question their author directly. Everyone records what puzzles
them. All files are plain markdown, one file per writer, so several agents can work at once without
touching each other's files.

## Roles

| Role | Agent type (for the Agent tool) | Writes |
|:--|:--|:--|
| PI | the main session (`murmuration-research:research-pi`) | `__design__/framing.md`, wave notes, its own claims and puzzles, the synthesis, and a decision section in a claim file when it decides one |
| explorer | `murmuration-research:explorer` | its findings report and the raw artifacts beside it; its puzzle file |
| author | `murmuration-research:author` | the head of a claim file; its puzzle file |
| verifier of empirical claims | `murmuration-research:reproducer` | its verdict section in a claim file; its puzzle file |
| verifier of proofs and exact claims | `murmuration-research:proof-adversary` | its verdict section in a claim file; its puzzle file |

## Names and identifiers

Every dispatch gets a unique name, passed as the Agent tool's `name` and stated in the brief ("Your
name is …"). Use the characters `a-z`, `0-9` and `-` only.

| Identifier | Form | Example |
|:--|:--|:--|
| agent name | `<role>-wNN-<letter or number>` | `explorer-w03-b`, `author-w03-2`, `reproducer-w03-2` |
| wave | `wave-NN` | `wave-03` |
| claim | `wNN-cK`, assigned by the PI, numbered within the wave (the PI's own claims too) | `w03-c2` |
| puzzle | `S-wNN-<agent name>-<n>`, numbered by its writer | `S-w03-explorer-w03-b-1` |

## Files

| Path | Holds |
|:--|:--|
| `__design__/framing.md` | The question, notation, scope and rules for the team |
| `__statera__/user_words.md` | The user's prompts, verbatim and dated. Written automatically; agents never edit it |
| `__statera__/wave-NN.md` | One note per wave, written by the PI |
| `__statera__/synthesis.md` | The final synthesis, written by the PI |
| `__reports__/wave-NN/<agent name>/NN-<type>_vN.md` | An explorer's findings report (`NN-findings_vN.md`, from `templates/report_findings.md`), with its raw artifacts in the same folder |
| `__instrumenta__/<name>.<ext>` | A helper script, named for what it does; its first line says what it computes, from which inputs, to which outputs |
| `__pondus__/<claim-id>.md` | One file per claim: the author's head, then one section per verifier, then the PI's decision sections |
| `__scrupuli__/wave-NN-<agent name>.md` | That agent's puzzles for that wave |

Add to your own files; never edit another writer's file or section.

### Claim file

```markdown
# w03-c2: <the statement, one sentence>

label: MEASURED
scope: <what this claim covers, in one sentence; and one thing it does not>
evidence: __instrumenta__/run_all.py@3f2a1c9, data/derived/results.csv@3f2a1c9
method: <proof: path or inline argument | experiment: full command, quick command, seeds, cost>
author: author-w03-2
supersedes: <claim id, only when this claim restates an earlier one>

## verdict: reproducer-w03-2

### independent result
<what the verifier found before any exchange with the author>

### exchange
- Q: <question to the author> — A: <the author's answer, or "no answer">

verdict: OVERSTATED
reason: <one or two sentences>
changed_by: <path of a new artifact, only if the verdict changed after the exchange>
```

The author writes everything above the first `## verdict:` heading. A verifier appends its section
with a shell append (`cat >> __pondus__/<claim-id>.md <<'EOF'` … `EOF`), so it never rewrites the
author's part or another verifier's. Each verifier writes one
section that starts with `## verdict: <its name>` and uses `###` subheadings only. The last line
of the section that starts with `verdict:` is the verdict (a revision adds a new `verdict:` line and a
`changed_by:` line below the earlier one), so no line under `### exchange` may start with `verdict:`.

When a verifier escalates, or two verdicts disagree, the PI decides, and writes the decision in the wave note
and in the claim file. In the claim file it appends a section (a shell append, like a verifier) that only the PI
writes:

```markdown
## decision: research-pi

decision: restated at MEASURED
ref: __statera__/wave-04.md:223
statement: <the wording decided, one sentence; required for `restated at`>
reason: <one line, optional>
```

`decision:` is one of `stands at <LABEL>`, `restated at <LABEL>` (the wording of the verifier's own result, in
the head or in `statement:`), `withdrawn`, `superseded by <claim id>`. `ref:` is `<wave note>:<line>`, the line of
the wave note that records the decision and names the claim id. The section runs to the next level-2 heading;
the author's head is never edited, so a head that still carries the pre-decision statement is read with the
decision section below it.

What a decision may do. It never gives a claim a label that no verifier's evidence carries:
- a label stronger than the author's is not applied;
- `stands at` and `restated at` apply only when a verdict above the decision asks for the PI (ESCALATE, or a
  dispute, or OVERSTATED or LABEL TOO STRONG) and none above it is UNSUPPORTED or WRONG; on a claim that is
  unverified, CITED, verified, or withdrawn by a verifier, only `withdrawn` or `superseded by` apply;
- over OVERSTATED or LABEL TOO STRONG, `stands at` and `restated at` must name a label below the author's, as the
  state `below <LABEL>: restate` says; a restated wording that no verifier has read shows `(PI decided: restated,
  not re-verified)`;
- `superseded by <id>` must name another claim file that exists;
- a decision that cannot be applied is a warning in `/lab-status` and changes nothing.
A fenced block (``` or ~~~) in a claim file is text: a heading inside one starts no section.
A verdict written after the decision counts: it is read afresh, at the label the decision left. A later decision
replaces an earlier one. `/lab-status` checks that the `ref:` file exists and names the claim as a whole token, and that the
section is the PI's (`research-pi`).

### Puzzle file

```markdown
## S-w03-explorer-w03-b-1
<what did not add up, in plain words>
refs: <paths to the raw artifacts: figure, table rows, log lines>
```

Number your puzzles in order within the file; when you are resumed, continue after your last
number. Dispositions are not written here; the PI records them in the wave note when the wave
closes.

### Report file

An explorer's deliverable is one findings report plus a hand-back message of at most about 1,500
characters that points to it
(the path, then what is not covered). Copy the template
`${CLAUDE_PLUGIN_ROOT}/skills/research-loop/templates/report_findings.md`, drop its first comment
line, and save it as `__reports__/wave-NN/<your name>/NN-findings_vN.md`, for example
`__reports__/wave-03/explorer-w03-c/00-findings_v0.md`. `NN` counts your reports from `00`; `vN`
counts rewrites of one report. The name must start with digits: the platform refuses a Write to a
file whose name starts with `REPORT`, `SUMMARY`, `FINDINGS` or `ANALYSIS`. The report uses the
labels below. Claims remain the author's deliverable and verdicts the verifier's; neither is a
report.

## Labels

Label by what was run, not by what is believed.

| Label | Means | Requires |
|:--|:--|:--|
| THEOREM | Proved | The proof, every step checkable (`method:`) |
| CHECKED | Verified exhaustively or numerically, not proved | The instance sizes |
| MEASURED | A number produced by code that ran end to end on data | The full and quick commands, seeds, commit |
| ESTIMATE | A formula evaluated on data; not an achieved result | The formula and its inputs |
| CONJECTURE | A pattern seen, not proved | What was observed, at which sizes |
| CITED | A statement of prior work | The identifier actually fetched, or `UNVERIFIED` |

CITED statements are not given to a verifier: they stand as cited, with their identifier or marked
UNVERIFIED. Every factual statement in a note or report carries a source (`[source: path@commit]`)
or a declared assumption (`[assumption: why]`).
A spend figure shown to a worker is the whole session's, not its own, so a worker does not report spend or
budget use; those come from `__statera__/harness.jsonl` or `/lab-status`. A worker that hands back past
its budget says what it has, what is missing and what more budget would buy; the PI reads that request
and decides whether to resume it with a raise (`briefs.md`, Limits).

### Verdicts and the current label

| Verifier | Verdicts |
|:--|:--|
| reproducer | SUPPORTED · OVERSTATED (true but stated more strongly than the evidence) · UNSUPPORTED · ESCALATE |
| proof-adversary | SOUND · SOUND WITH GAP · WRONG · LABEL TOO STRONG · LABEL TOO WEAK · ESCALATE |

Each verifier's latest verdict is its standing verdict. The current label of a claim, as
`/lab-status` shows it:

| State | When |
|:--|:--|
| `unverified <LABEL>` | No verdict yet |
| `cited (not verified)` | A CITED claim; it stands on its identifier |
| `<LABEL>` | Every standing verdict is SUPPORTED or SOUND |
| `<LABEL> (gap)` | SOUND WITH GAP |
| `below <LABEL>: restate` | OVERSTATED or LABEL TOO STRONG. The claim may not be used at its label; the author files a new claim at a lower label with `supersedes:`, and it is verified again |
| `<LABEL> (may restate higher)` | LABEL TOO WEAK. The author may file a superseding claim at the higher label |
| `withdrawn` | UNSUPPORTED or WRONG |
| `escalated: PI decides` | Any standing ESCALATE, whatever the other verdicts, until the PI writes its decision section. The PI reads the claim file, including its exchange, and decides |
| `disputed: PI decides` | Two standing verdicts disagree. LABEL TOO WEAK next to SUPPORTED or SOUND is not a disagreement |
| `superseded by <id>` | A later claim restates this one |
| `<LABEL> (PI decided)` | The PI's decision section says `stands at <LABEL>`, and no verdict was written after it |
| `<LABEL> (PI decided: restated, not re-verified)` | The decision says `restated at <LABEL>`; no verifier has read the restated wording. A verdict written after the decision replaces this state |
| `withdrawn (PI decided)`, `superseded by <id> (PI decided)` | The decision says `withdrawn` or `superseded by <id>` |

No note, report or synthesis states a claim above its current label.

## Author and verifier, in order

1. The PI dispatches the author (`murmuration-research:author`, named, for example `author-w03-2`) with the
   hunch, the claim id to use, and the verifier's future name.
2. The author files the claim head, then finishes. It can be resumed later by a message.
3. The PI dispatches the verifier (`murmuration-research:reproducer` or `murmuration-research:proof-adversary`,
   named, for example `reproducer-w03-2`) with the claim id and the author's name.
4. The verifier reads only the claim head and the evidence it points to, writes its
   `### independent result`, and only then questions the author with `SendMessage` (to the
   author's name). Each message resumes the author, and the author answers the same way.
5. The verifier logs each question and answer under `### exchange`, then closes with its verdict.
   A verdict changes after the exchange only by pointing to a new artifact (`changed_by:`).
6. The verifier escalates when the author wants to change what the claim states, or when the
   exchange stops converging.

When the author is the PI (`author: research-pi`), the verifier sends its questions to `main`.
If a message cannot be delivered or gets no answer, the verifier logs the question with "no answer"
and gives the verdict the evidence supports.

## Predict, then close

Once per wave, so that the cost model is checked against what the wave really cost:

1. Before dispatching, call `ledger_predict` with the planned topology: one session per agent and role,
   labelled by its dispatch name, roles as this plugin names them (`explorer`, `author`, `reproducer`,
   `proof-adversary`; `calibrated_as` resolves them to a calibration). `prices` are USD per million tokens.
2. Keep the level id (the wave, for example `wave-03`) and the returned `id` in the wave note.
3. After the wave is closed, call `ledger_close` with the wave's level id.
4. A drift notice means the actual spend left the predicted interval. It is filed as a puzzle in
   `__scrupuli__`: the PI disposes of it like any other puzzle and does not tune numbers.
5. A session predicted through an unmeasured proxy (the record's `calibration` says `unmeasured`) is
   a reason to measure that role, not to adjust the prediction.

```json ledger_predict
{"level": "wave-03", "topology": {"sessions": [{"role": "explorer", "label": "explorer-w03-a", "n": 35}, {"role": "author", "label": "author-w03-1", "n": 50}]}, "prices": {"u": 3, "r": 0.3, "w": 3.75, "y": 15}}
```

```json ledger_close
{"level": "wave-03"}
```

Of the ledger's other records, one applies here. A `restart` is filed when the wave is closed, for each worker
of the wave (not at each dispatch: K is counted over the whole first segment, complete only when the worker has
ended), from the worker's `subagents/agent-<agent id>.jsonl` beside the session transcript; skip a worker whose
path you cannot see. A `review` does not fit: its parser reads the software verdict words, and the verifiers'
verdicts (SUPPORTED, SOUND, ...) are not those, so none is filed. A `merge` does not fit either: it counts
calls per roadmap leaf, and a research wave has none.

```sh ledger_restart
python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py" restart a1 subagents/agent-a1.jsonl
```

## For the PI

| When | Read |
|:--|:--|
| At the start of every session | `${CLAUDE_PLUGIN_ROOT}/skills/research-loop/references/working_defaults.md` |
| Planning, running or closing a wave | `${CLAUDE_PLUGIN_ROOT}/skills/research-loop/references/waves.md`, and the template `${CLAUDE_PLUGIN_ROOT}/skills/research-loop/templates/wave.md` |
| Writing a brief | `${CLAUDE_PLUGIN_ROOT}/skills/research-loop/references/briefs.md` |
| Filling the framing | `${CLAUDE_PLUGIN_ROOT}/skills/research-loop/templates/framing.md` |
