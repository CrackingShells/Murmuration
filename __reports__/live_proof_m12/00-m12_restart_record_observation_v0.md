# M12 lead hand-off: why run 4's successor filed no ledger `restart` record — Observation (v0)

Date: 2026-12-22

---
type: observation
topic: live_proof_m12
spotted-during: classifying M12's PARTIAL verdict in the murmuration-software live proof (run 4, 2026-12-19)
date: 2026-12-22
domain: code
confidence: confirmed
urgency: low
deferred-because: no code defect found, so no fix on this branch; the doc and tool options are design changes for Eliott to choose
---

## Verdict

**Not a plugin code defect, and not caused by Candler's container layout.** Three things together left the ledger
with no `restart` record:

| # | Cause | Kind | Design source |
|:--|:--|:--|:--|
| 1 | The run-4 prompt asked only for "`ledger_close` with each worker's restarts". The successor never tried a record for its own session. | kit (experiment prompt) | the skill does ask for it: build-loop `SKILL.md:56` at a700305 (`:58` today), "for your own session when you started from a hand-off note" |
| 2 | For the workers, the lead looked in `/tmp/claude-10001`, `/tmp/claude-10002` and `/work`. It then ran `find /` for `<id>.jsonl` without the `agent-` prefix that the guide names. It found nothing and skipped. | model | murmuration-guide `SKILL.md:52-55` at a700305 (`:72-76` today) names `subagents/agent-<agent id>.jsonl`. "Skip a worker whose path you cannot see" makes the skip the designed outcome. |
| 3 | No doc says where "the session transcript" lives, and no tool returns a transcript path. This holds on a host as much as in a container. | doc/tool gap, soft | guide: "beside the session transcript (ids: `registry_list`)". `registry_list` returns ids, names, roles and leaves, but no paths. |

Candidate causes ruled out:
- **"The docs never say to file it":** false. See row 1.
- **"The path works only outside a container":** false. Candler mounts the run's home, and transcripts sit in Claude
  Code's standard place, `$HOME/.claude/projects/-work/<session>.jsonl` and `.../<session>/subagents/agent-<id>.jsonl`.
  `find /` reaches them. Transcripts never sit under the project root, on a host or in a container.
- **"A script assumes transcripts under the project root":** false. `ledger.file_restart` (`ledger.py:789`) takes
  whatever path it is given. Fed run 4's transcripts offline, it filed all four records. See Evidence.

So the run summary's line "Lead error, not plugin" holds for the worker records. For the successor's own record, the
kit is the cause, not the model.

## What Was Noticed

- Run 4's `ledger.jsonl` has `predict`, two `review` records and a `close` (17:20:33). It has no `restart` record.
- The only `restart` line in `harness.jsonl` comes from run 1b's `handoff.py start` (2026-12-18T11:37:23). That is a
  different record, with no `K_calls`.
- The lead's transcript never once names `.claude/projects` (0 of its Bash commands).

## Context

There are two records called `restart`, and they must be kept apart:

| Record | File | Writer | When | Has `K_calls` |
|:--|:--|:--|:--|:--|
| hand-off `restart` line | `<store>/harness.jsonl` | `handoff.py start` (`handoff.py:279` `record_restart`) | the old lead, at hand-off | no (host, note, brief_tokens, brief_files, started) |
| ledger `restart` record | `<store>/ledger.jsonl` | `ledger_close` `restarts[]`, or `ledger.py restart` at a700305 | the lead, at level close, for each worker and its own session after a hand-off | yes |

The roadmap's `lead_handoff.md:28` calls the first one "a `restart` ledger record … for prediction_ledger to complete".
It was built as a harness line. Nothing joins the two today.

Plan `00-plan_v2.md` row M12 expects "the successor … files `ledger.py restart` for its session". The kit's run-4
prompt never asked for that. The route has also moved since a700305: today the record goes through `ledger_close`'s
`restarts`, not a script.

## Location Map

- `~/Documents/scratch/candler-live-proof/store-run4/runs/8eaf01f7…-r1-a1/home/.claude/projects/-work/d8fe0ead-2be2-4d6d-848e-8d3f3856fe62.jsonl`: the successor lead's transcript. Close sequence 17:20:24–17:20:34.
- `…/d8fe0ead-…/subagents/agent-{aab21a8246252d0bd,a3a815cb5ca263229,ac79578e6a0c06d6d}.jsonl`: the level's workers.
- `…/workspace/__opificium__/ledger.jsonl`, `harness.jsonl`, `handoffs/20261218T113719Z.md`
- `…/manifest.json`: the run-4 prompt, the "Exercises 5 to 7" paragraph
- `plugins/murmuration-software/skills/build-loop/SKILL.md:58-59`: own-session restart
- `plugins/murmuration-software/skills/murmuration-guide/SKILL.md:72-78`: restarts, path rule, skip rule
- `plugins/murmuration-software/skills/build-loop/references/handoff.md:28`: the harness `restart` line
- `plugins/murmuration-software/scripts/ledger.py:789` `file_restart`; `scripts/mcp_tools/ledger_close.py` `call`
- `plugins/murmuration-software/scripts/budget.py:451` `transcript_of`: the hooks already derive each agent's transcript path
- the run-4 findings, M12 row: `gifted-wescoff-5f6708/__reports__/live-proof-umbod/00-findings_v1.md:67`. That branch is unpushed; read it there.

## Evidence

The lead's steps at close, from its transcript (UTC):

| Time | Action | Result |
|:--|:--|:--|
| 17:20:24 | Its thinking quotes the build-loop line, own session included, and the guide's `subagents/agent-<id>.jsonl` rule | — |
| 17:20:26 | `find /tmp/claude-10001 /tmp/claude-10002 /work -name 'agent-*.jsonl'`; `ls /tmp/claude-10001/-work/d8fe0ead…/` | nothing (that folder holds Claude Code's `tasks`, not transcripts) |
| 17:20:29 | `find / -path /proc -prune -o -name 'aab21a8246252d0bd.jsonl'` (and the other two ids) | nothing: the files are named `agent-<id>.jsonl` |
| 17:20:32 | "No worker transcripts are visible … per the guide I skip `restart` records" | skips all, its own session included |
| 17:20:33 | `ledger_close.call({"level": "level-1"})`, imported from Bash | close filed with no `restarts` |

Offline check (`evidence/offline_restart_check.txt`). The plugin at a9fcd6f was run on a scratch copy of the ledger,
with no model call:

| Session | K_calls | calls (first segment) | brief_tokens / files (estimated) |
|:--|--:|--:|:--|
| d8fe0ead (successor lead) | 24 | 29 | 785 / 6 |
| aab21a82 (implementer) | 21 | 69 | 501 / 9 |
| a3a815cb (implementer) | 33 | 41 | 523 / 8 |
| ac79578e (reviewer) | 23 | 56 | 805 / 17 |

Given the paths, the code files every record run 4 should have had.

## Re-observation Steps

1. Copy run 4's `ledger.jsonl` to scratch.
2. Call `ledger.file_restart(<copy>, <id>, <transcript>)` for each row above, from `plugins/murmuration-software/scripts`.

## Hand-off Questions

Working theory: the plugin works when the lead has the path. M12's missing record traces to the kit prompt and to a
step that leaves the lead to find a path the hooks already know.

- Should `ledger_close` stop depending on the lead to find paths? One option: SubagentStart records each agent's
  transcript path in `agents.jsonl` (`budget.transcript_of` already derives it), and `ledger_close` defaults
  `restarts` to the level's registry agents. The lead's own path could be recorded the same way from its hook
  payload's `transcript_path`. This is a design change, so it is Eliott's call.
- If not, should the guide state the location rule (`~/.claude/projects/<cwd, non-alphanumerics turned to ->/<session id>.jsonl`)?
  That ties a plugin doc to a Claude Code internal.
- Should the harness `restart` line and the ledger `restart` record be joined (by note or session), as
  `lead_handoff.md:28` intended?
- For a re-run of M12: the kit prompt must ask for the successor's own restart. Plan row M12 should name
  `ledger_close` `restarts`, not `ledger.py restart`. Re-label M12 as "successor-side restart not exercised (kit)",
  not as a plugin PARTIAL.

## Scope Boundary

This report authorizes no change to the plugin, the kit or the plan, and no live run. Each option above waits for Eliott's go.
