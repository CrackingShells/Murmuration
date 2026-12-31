# Murmuration

[![License](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)

Murmuration gives Claude Code a team of agents. You state a question or a request in your own words. A
lead agent plans the work, hands parts of it to other agents, has the main claims or changes checked
by a second agent, and reports back to you. It comes as two plugins: a **research** team that answers
open questions, and a **software** team that builds changes in a codebase.

A murmuration is a flock of starlings that moves as one with no bird in command: each bird watches a
few neighbours, and a turn noticed at the edge travels through the whole flock. The teams here do have
a lead. What they share with the flock is that agents talk to each other directly, and what one of
them notices can change what the whole team does next.

> [!NOTE]
> Murmuration needs Claude Code 2.1.295 or later with access to Opus and Sonnet, and Python 3 that
> runs as `python3`. It works on macOS, Linux and Windows ([Windows
> setup](plugins/murmuration-research/README.md#requirements)). Other coding agents (Codex, Cursor, VS
> Code) cannot run the teams yet; support is planned.

**Contents:** [Research or software?](#research-or-software) · [Why use it](#why-use-it) ·
[Quick start](#quick-start) · [Contributing](#contributing)

## Research or software?

Choose by what would settle the matter. If you would be done once you *know* something, take the
research team. If you would be done once something *works*, take the software team.

| | Research | Software |
|:--|:--|:--|
| Plugin | [`murmuration-research`](plugins/murmuration-research/README.md) | [`murmuration-software`](plugins/murmuration-software/README.md) |
| You bring | An open question | A change to make in a git repository |
| You talk to | The principal investigator (`research-pi`) | The lead (`lead`) |
| How work is divided | In waves, which are rounds of parallel work. Each is planned from what the last one found, including what did not add up | In tasks small enough for one agent, called leaves and listed in a roadmap in order of dependency. Each is built in its own git worktree, a separate checkout of the repository |
| Who checks it | A verifier, who reaches an independent result before questioning the author | A reviewer, for each leaf the lead marks for review |
| You get | A synthesis whose claims each carry a label, such as proved, measured or conjectured | Accepted leaves merged on your machine. Nothing is pushed unless you ask |
| Records go to | `__statera__/`, `__pondus__/` and the other lab folders | `__opificium__/` |

The lead of each team runs on Opus in your main session. Every other agent runs on Sonnet.

| Research team | Does |
|:--|:--|
| `research-pi` | Frames the question, plans the waves, decides which findings are worth turning into claims, writes the synthesis |
| `explorer` | Probes an open direction or surveys prior work, and returns raw material and whatever did not add up |
| `author` | Turns a promising finding into a labelled claim, by proof or by experiment |
| `reproducer` | Verifies claims that rest on experiments |
| `proof-adversary` | Verifies proofs and exact claims |

| Software team | Does |
|:--|:--|
| `lead` | Designs, writes the roadmap, hands out the leaves, merges what is accepted |
| `implementer` | Builds one leaf |
| `reviewer` | Judges one leaf against its specification |
| `scout` | Retrieves information the lead needs while designing |

Both plugins can be enabled in the same project. Each then keeps its own agents, budgets and records.

## Why use it

**Claims, and the leaves marked for review, are checked by an agent that did not produce them.** We
used the research team to study Murmuration itself, over nine waves. Its verifiers checked 92 claims.
They upheld 46 as written, found 31 stated more strongly than their evidence, and left 15 for the
principal investigator to decide.
Over the first eight waves, that checking took about 8% of the spend (an estimate).

**Spending is visible while it happens.** Every member of the team that the lead starts has a budget
in US dollars and in minutes. It is told how much it has used, asked to finish or hand back once it is
over, and ordered to hand back at one and a half times its budget. The lead's own session has no
budget, and neither has any agent on a system that cannot run the plugin's compiled program, such as
Alpine Linux; the session then starts by saying so. The dollar limit counts only what has a known
price: behind an endpoint other than Anthropic's, only the time limit holds until you add a
`prices.json` (see the plugin's README). The lead is instructed to predict the cost of each wave, or of each level of the roadmap,
before starting it, and the plugin compares that prediction with the actual spend.

**The work outlives the session.** Your prompts are saved as you typed them, and so is the final report
of each agent the lead starts. The rest of the record is plain text in your project: claims, verdicts
and wave notes for research; leaves, agents and the lead's hand-off notes for software. You or a later
session can pick the work up from there.

### What we do not know yet

- **Whether a team beats a single session.** We have not compared Murmuration head to head with plain
  Claude Code. For a small fix, or a question that one search answers, a plain session is the simpler
  choice.
- **How the software team does across projects.** It has completed one real task live, two leaves that
  merged into a branch passing that task's own checks. Of the 13 mechanisms we watched in that run, 11
  worked and two worked only in part. Expect rough edges.
- **What your work will cost.** One mathematics question, run five times under different settings, cost
  between USD 1.22 and 6.47. Waves 4 to 9 of our own study cost at least USD 38 to 96 each.

The evidence is in this repository: the [synthesis](__statera__/synthesis.md) of the nine waves, the
[claims and their verdicts](__pondus__/), and the software run in that
[plugin's README](plugins/murmuration-software/README.md).

## Quick start

Install the plugin from your project's folder. Both plugins are listed in
[Nest](https://github.com/CrackingShells/Nest), the Cracking Shells marketplace.

### Research

```bash
claude plugin marketplace add CrackingShells/Nest
```

```bash
claude plugin install murmuration-research@cracking-shells --scope project
```

1. Start `claude` in the project and give it your question. This creates the lab, a set of folders in
   your project where the team keeps its records.

   ```
   /lab Why does our cache speed up the small benchmark and slow down the large one?
   ```

2. Leave that session, and start a new one as the principal investigator:

   ```bash
   claude --agent murmuration-research:research-pi
   ```

3. Ask it to begin:

   ```
   Frame my question and plan the first wave.
   ```

Run `/lab-status` at any time to see what does not add up yet, the state of every claim and the spend
per agent.

### Software

```bash
claude plugin marketplace add CrackingShells/Nest
```

```bash
claude plugin install murmuration-software@cracking-shells --scope project
```

1. In the root of your git repository, create the folder that holds the team's records. The plugin acts
   only in a project that has it, so creating it first means your first request is recorded too.

   ```bash
   mkdir __opificium__
   ```

2. Start a session as the lead:

   ```bash
   claude --agent murmuration-software:lead
   ```

3. Describe the change in your own words:

   ```
   Add CSV export to the reports page, built the way PDF export is. Show me the design before you start.
   ```

### After the first prompt

You talk to the lead, which starts the other agents. Reply at any point to change the direction. To
come back later, add `--continue` to the same `claude --agent` command: it reopens your last
conversation in that folder, and the plugin gives the lead a summary of the records. A run can be long.
The second wave of our own study took about four and a half hours, so state a limit in your first
request if you want a short one.

### In the Claude desktop app

The app's `@` menu does not list agents that come from plugins. Name the agent in the project's
`.claude/settings.local.json` instead, and every new session there opens as that agent. `/lab` writes
to the same file, so add this key beside what is already there:

```json
"agent": "murmuration-research:research-pi"
```

For the software team, the value is `murmuration-software:lead`.

### Why project scope

The plugins' hooks, small programs that Claude Code runs around each prompt and tool call, act only in
a project that has a lab or an `__opificium__` folder. Install at project scope, because at user scope
they would also start in every unrelated session.

## Contributing

Questions and suggestions go to the [issue
tracker](https://github.com/CrackingShells/Murmuration/issues). [CONTRIBUTING.md](CONTRIBUTING.md)
covers commits, pull requests and releases. Murmuration is part of the Cracking Shells family of
repositories.

## License

AGPL-3.0. See [LICENSE](LICENSE).
