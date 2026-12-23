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
[Quick start](#quick-start) · [What to ask](#what-to-ask) · [Going further](#going-further) ·
[This repository](#this-repository)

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
budget. The lead is instructed to predict the cost of each wave, or of each level of the roadmap,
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

## What to ask

These are starting points to adapt. The first research question is one we ran, and
the last is a short form of the question behind our own study.

| Research | |
|:--|:--|
| A question with an exact answer | *What is the largest number of distinct substrings a binary string of length n can have, and which strings reach it?* |
| Something that does not add up | *Why does our cache speed up the small benchmark and slow down the large one?* |
| A result you want to rely on | *Does this paper's method hold on our data, and where does it stop holding?* |
| A choice that needs evidence | *Which of the features we set aside as over-engineering should come back?* |

| Software | |
|:--|:--|
| A feature with a precedent in the code | *Add CSV export to the reports page, built the way PDF export is.* |
| A change that splits into parts | *Move the configuration from INI to TOML, and keep reading the old files.* |
| A restructuring with a fixed boundary | *Split the storage module in two without changing its public interface.* |

Some habits help with either team:

- **Say what would count as done, and what must not change.** The lead keeps your words as the
  reference for the whole run.
- **Set a limit.** For example, *spend at most USD 20 on this wave, then show me what is still open*.
  The lead can overrun it, as ours did in the second wave of our study (about USD 78 against a cap of
  60), so ask for the spend during a long run.
- **Redirect it between waves.** Research is replanned after each wave, so an odd figure you point out
  can become the next wave.
- **Pass results from one team to the other yourself.** When research settles what to build, give its
  synthesis to the software lead as part of the request. The plugins do not do this for you.

## Going further

| To | Read |
|:--|:--|
| Run a research lab day to day: budgets, files, tools per agent, unattended runs, updates | [Research plugin README](plugins/murmuration-research/README.md) |
| Run a software team: roles and budgets, worktrees, the git guard, roadmaps, updates | [Software plugin README](plugins/murmuration-software/README.md) |
| Understand a record, a cost notice or a policy value, or change one for your project | Ask in a session. Each plugin has a `murmuration-guide` skill that answers these |
| Change the plugins | [CONTRIBUTING.md](CONTRIBUTING.md) |

Murmuration does not replace Claude Code's permission system. Its own guards cover only its records
and, in the software team, some git commands. To keep Claude Code from switching to bypass mode, where
every tool runs without asking, see [Hardening](plugins/murmuration-research/README.md#hardening).

## This repository

| Path | Holds |
|:--|:--|
| [`plugins/`](plugins/) | The two plugins. The marketplace installs only the one you choose |
| [`core/`](core/README.md) | What both plugins share: hooks, cost model, prediction ledger, MCP server |
| `scripts/`, `.github/` | The checks, and the workflows that build and release |
| everything else | The research record |

Murmuration was designed by running it, and what the waves found changed the plugin. We keep the
record of that study here as notebooks are kept beside a paper. None of it is installed.

| Path | Holds |
|:--|:--|
| `__design__/` | The framing of the design question, and the Claude Code settings the lab ran with |
| `__statera__/` | The maintainer's words, one note per wave, and the synthesis |
| `__reports__/` | Design reviews, the first study, platform probes, and the explorers' findings by wave |
| `__pondus__/` | One file per claim, with each verifier's verdict |
| `__scrupuli__/` | Each agent's puzzles |
| `__instrumenta__/` | The helper scripts the waves wrote |
| `__roadmap__/` | The build roadmaps |
| `probes/`, `validation/` | Platform probes, and the instrument validation of wave 1 |

Claims cite evidence as `path@commit`, and each path is the one at that commit. Older claims therefore
name plugin files at the repository root, where the plugin first lived.

## Contributing

Questions and suggestions go to the [issue
tracker](https://github.com/CrackingShells/Murmuration/issues). [CONTRIBUTING.md](CONTRIBUTING.md)
covers commits, pull requests and releases. Murmuration is part of the Cracking Shells family of
repositories.

## License

AGPL-3.0. See [LICENSE](LICENSE).
