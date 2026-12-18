# Murmuration family: architecture v0

Date: 2026-12-17. Source: the architecture plan reviewed with Eliott from 2026-11 to 2026-12-17, and the
Phase A synthesis (`agent-cost-theory/__statera__/synthesis.md`, commit 691002c). Roadmap:
[`__roadmap__/murmuration_family/`](../../__roadmap__/murmuration_family/README.md).

## 1. Goal

Two explicit plugins share one core:
- `murmuration-research`, which is today's `murmuration` renamed;
- `murmuration-software`, a new coordinator-led software team.

More plugins can follow. Both Claude Code and Agent Plugins 1.0 clients are targets. The software
plugin's roles and defaults come from the Phase A cost model and from Eliott's answers. Every value
is a sourced parameter that can be swapped, and the model itself can be replaced.

## 2. Shape

```mermaid
graph LR
  subgraph repo[Murmuration repository]
    core[core/<br/>rust: hook binary<br/>python: fallback, MCP server,<br/>cost model, ledger<br/>skills: brief-contract<br/>profile.schema.json]
    vend[scripts/vendor_core.py<br/>+ CI drift check]
  end
  core --> vend
  vend -->|copy| R[plugins/murmuration-research/<br/>profile.json, agents, research-loop]
  vend -->|copy| S[plugins/murmuration-software/<br/>profile.json, agents, build-loop, /leaf]
  P[.murmuration/policy.json<br/>project override] -.merged over.-> R
  P -.merged over.-> S
```

- **`core/` is the single source.** `scripts/vendor_core.py` copies it into each plugin, together
  with a pinned copy of `managing-roadmaps` for the software plugin, and the copies are committed.
  The copies go into today's layout:
  - `core/rust` → `plugins/<name>/rust`;
  - `core/python/*` → `plugins/<name>/scripts/`;
  - `core/skills/*` → `plugins/<name>/skills/`.

  So CI, the sources hash and the binary install keep working at every commit. Plugin-specific
  files sit beside the copies and are never overwritten. The Claude Code marketplace copies only the plugin folder and rejects `..`. CI fails
  when a copy drifts from `core/`. No plugin `dependencies` are used, because Agent Plugins 1.0 does
  not sanction them.
- **Layers by portability.**
  - **Skills (portable).** Procedures, the role text and the brief contract.
  - **MCP server (portable).** State and computation: the spend ledger, the agent registry, status,
    cost prediction and the prediction ledger.
  - **Hooks (host adapters).** Thin adapters that call the same core. They use Claude Code's
    `hooks.json` and Codex's `extensions["com.openai"].hooks`.
  - **Subagent definitions (host extension).** Claude Code's `agents/`. The role text also lives in
    skills, so a host without subagents falls back to one agent loading the role skill.
- **Coexistence.** Each family's hooks act only on agent types with its own prefix (`agent_type` is
  `plugin:agent`). Each family also has its own data folder and its own MCP server name.

## 3. Decisions taken in Phase 0 (the plan's two open questions)

Both are defaults that can be reversed, recorded here so the roadmap can be executed. Each one names
what would change it.

| # | Question | Decision | Why | Would change it |
|:--|:--|:--|:--|:--|
| D1 | Where the project override lives | **`.murmuration/policy.json` at the project root**, one file for every family. Top-level `policy` applies to all plugins, and `plugins.<name>.policy` applies to one. Merge order: profile defaults, then top-level, then per-plugin | One place to look, the same for research labs and software repos. It is independent of the folder layout of either family | A host that cannot read the project root |
| D2 | How much moves into the MCP core in release 1 | **All state and computation goes into the core library. The MCP server exposes reads and explicit records**, namely `status`, `policy_show`, `cost_predict`, `ledger_predict`, `ledger_close` and `registry_list`. **Hooks stay as hooks** for every push: budget notices, hand-back archive, git guard, report checks and the hand-off notice | MCP cannot push a notice, so enforcement needs hooks wherever a host has them. Putting reads and records in MCP makes the ledger usable on hosts without hooks | A host that offers server-initiated notices over MCP |
| D3 | Language of the MCP server and the cost model | **Python standard library (`python3 -I`)**, long-lived over stdio. The hot hook path stays the Rust binary with its Python fallback | A long-lived server pays the interpreter start once, which is why the hooks moved to Rust. The model runs at dispatch and close, not per tool call. One implementation, differential-tested against the lab's Python | Measured MCP latency that matters, or a host without python3 |

D3 deviates from the plan's "Rust, with the Python fallback" for the cost model. It is a technically
sound flag, recorded here as the execution model allows.

## 4. Contracts

### 4.1 `profile.json` (per plugin, schema at `core/profile.schema.json`)

```
profile := {
  name:         "murmuration-research" | "murmuration-software" | <future>
  prefix:       "<name>:"                       # the agent_type prefix the hooks act on
  marker:       "__statera__" | "__roadmap__"   # folder that marks a lab or a software repo
  roles:        { <role>: { budget_usd, time_min, model, handback_check: "report" | "none" } }
  resume_brief: "research" | "software"         # provider id inside core
  policy:       Policy
}
Policy := { <key>: Sourced }                    # every value carries where it came from
Sourced := { value | low+high, source: "<claim id or person, label, date>" }
policy keys (release 1):
  lambda {value: 9}               restart_overhead_K {low: 3, high: 20}
  compaction_floor {main, subagent}   price_ratios {rho, alpha}
  lead.continuity {"handoff"|"compact"}   lead.handoff_at {tokens}
  worker.turn_limit {null}        reviewers.per_leaf {1}   reviewers.on_tie {1}
  cost_model {"phase_a_v0"}       scout.when {"design_time"}
```

### 4.2 Cost model interface (`core/python/cost_model/`)

```
predict(topology, policy, prices) -> Prediction
  topology   := { sessions: [ { role, kind: lead|child, leaves, brief_tokens, brief_files } ] }
  prices     := vector π over (u, r, w, y); only the ratios ρ = π_r/π_u and α = π_w/π_u enter decisions
  Prediction := { per_session: [ { u, r, w, y, usd, interval: [lo, hi] } ], total, model: "<name>" }
decide(question, policy) -> { choice, break_even, margin, sources }   # rows 1–11 of the synthesis
registry: policy.cost_model names the implementation; v0 = "phase_a_v0"
```

v0 ports the per-call cache rule (`replay.py`, `replay_refined.py`), the counterfactuals
(`rq2_counterfactuals.py`) and the closed forms of `__design__/model.md`. The simulator's
break-evens are Wolfram-only, so they enter as recorded fixtures with their claim ids. Nothing
depends on Wolfram at build or run time.

### 4.3 Prediction ledger (`<data>/ledger.jsonl`, append-only)

```
{kind:"predict", id, level, at, model, policy_digest, prediction}
{kind:"close",   id, at, actual:{u,r,w,y,usd}, inside: bool}
{kind:"restart", session, brief_tokens, brief_files, K_calls}      # K as restart_overhead.py defines it
{kind:"review",  leaf, verdict, findings, later_defects}
{kind:"merge",   child, leaves, calls_per_leaf}
```

A `close` outside the interval raises a drift notice: a puzzle in `-research`, a notice in `-software`.

### 4.4 Brief contract (`core/skills/brief-contract/SKILL.md`)

It applies to every brief, every hand-off note and the lead's own hand-off:
- the goal, the decisions already made, the constraints, and when the task is done;
- colgrep is the way to locate code;
- a file is named only as the artefact to change or a contract to obey, and files are never listed
  exhaustively.

The ledger's `restart` records test the contract against K.

### 4.5 Software verdicts

`ACCEPT` / `FIX` / `DRIFT` / `OVER-DEFENCE` / `ESCALATE`, one per review, parsed by the core. The
implementer and the reviewer talk directly, with no relay through the lead.

## 5. Roles of `murmuration-software`

| Role | Model | Budget seed | Note |
|:--|:--|:--|:--|
| lead (main thread) | Opus | hand-off policy | owns the roadmap; rebase then `--no-ff` |
| implementer | Sonnet | ~6 USD / 60 min | one leaf per worktree; no turn limit |
| reviewer | Sonnet | ~2 USD / 20 min | one per leaf; a second only when λ > λ* strictly (ties go to one) |
| scout | Sonnet | ~2 USD / 15 min | design time only, for expensive semantic retrieval |

Children are background subagents, and the lead handles completions once per level. The lead
continues by hand-off (`lead.continuity = "handoff"`): the budget hook notices the context crossing
`lead.handoff_at`, just under the auto-compact window, and the lead writes a hand-off note under
the brief contract. The SessionStart `compact` brief stays as a safety net and serves `"compact"`
mode. (Correction, 2026-12-17: an earlier draft also named a PreCompact keep-list; neither plugin
has a PreCompact hook. Decisions recorded only in the conversation since the last hand-off can be
lost to a compaction; lasting decisions belong in the roadmap and this report.)

## 6. Roadmap

Depth is order and siblings run in parallel. [REVIEW] leaves get an adversarial verifier.

| Level | Leaves |
|:--|:--|
| L0 | `profile_contract` [REVIEW], `harness_reach_probe`, `brief_contract` |
| L1 | `core_extraction` [REVIEW], `cost_model_v0` [REVIEW], `software_roles_design` |
| L2 | `ci_vendoring`, `software_scaffold`, `mcp_server` [REVIEW] |
| L3 | `research_rename`, `software_hooks` [REVIEW], `leaf_command`, `lead_handoff` [REVIEW], `prediction_ledger` [REVIEW] |
| L4 | `family_verification`, `candler_pilot` |

Two leaves were added to the plan's sketch:
- **`mcp_server` (L2)**, because D2 puts the portable surface there and no other leaf builds it;
- **`family_verification` (L4)**, which runs the plan's end-to-end checks:
  - coexistence;
  - cross-harness `check_plugin.py`;
  - the rename in a scratch lab;
  - the toy repo with three leaves.

**`candler_pilot` needs Eliott.** It runs on Candler's next milestone, which is another repository
and a live, paid run, so it starts only on his go.

## 7. Risks

| Risk | Where it fails silently | Guard |
|:--|:--|:--|
| Research output changes during the core extraction | `harness.jsonl` lines, budget notices | recorded golden outputs on the self-test payloads before the split; byte-equal after |
| Cost-model port disagrees with the lab | wrong defaults, wrong predictions | differential test against the lab's scripts on the same ledger; synthesis rows 1–11 within rounding |
| Profile override merges wrongly | a policy silently ignored | merge tests; status shows every overridden key and its source |
| Vendored copies drift | a plugin ships a stale core | CI drift check; the copies are generated, never edited |
| Guard bypass forms | destructive git commands pass | adversarial verifier with the M4 accident commands and their variants |
| State lost at lead hand-off | roadmap or registry not reloaded | toy-repo hand-off test; the compact safety net |
| Rename breaks installed labs | `murmuration:research-pi` agents unbudgeted | dual prefix for one release; `/lab` offers the rewrite |
| Hooks.json edited by several L3 leaves | merge conflicts at integration | the coordinator merges L3 one leaf at a time and re-runs the hook self-tests after each |

## 8. Not in scope

- Model v1. A later lab in `agent-cost-theory` produces it, and it registers as a new
  `policy.cost_model` entry.
- Publishing to GitHub, Nest or any marketplace. Pushes and the landing PR wait for Eliott's go.
- Hosts other than Claude Code and Codex for hooks. `harness_reach_probe` records what each host
  documents, and those hosts get keys only where documentation exists.
