# Software roles design

**Goal**: The software team's roles, build loop and verdict format are written: role text with one source, a lead procedure that applies the Phase A policies, and a parser for verdicts.
**Pre-conditions**:
- [ ] brief_contract merged (`core/skills/brief-contract/SKILL.md`)
**Success Gates**:
- ⬜ [static] `plugins/murmuration-software/skills/build-loop/SKILL.md` covers design (scouts only at design time, chosen by the "expensive semantic retrieval" rule), roadmap authoring with managing-roadmaps, dispatch (background subagents, brief contract, no turn limit), per-level completion handling, review (one reviewer; a second only when λ > λ* strictly; ties go to one), integration (rebase, `--no-ff`), and the lead hand-off
- ⬜ [static] Role text for implementer, reviewer and scout exists once; `plugins/murmuration-software/agents/*.md` set model and tools and point to it, so a host without subagents can still load the role from the skill
- ⬜ [run] `python3 -I core/python/verdict.py --selftest` exits 0: parses `ACCEPT`, `FIX`, `DRIFT`, `OVER-DEFENCE`, `ESCALATE` with findings, rejects anything else
**References**: [R01 §4.5, §5](../../../__reports__/murmuration_family/00-architecture_v0.md) — verdicts, roles, budgets, review and scout rules; `plugins/murmuration/agents/research-pi.md` and the research-loop skill — house style; `01-harness_reach_v0.md` — what other hosts can load

## Step 1: Role text and agent definitions
**Goal**: implementer, reviewer and scout exist as roles with one source of text.
**Implementation Logic**:
1. Role text in `skills/build-loop/references/<role>.md`: implementer (one leaf, own worktree, scoped gates, reports net lines and spec defects, never implements a spec defect, no turn limit), reviewer (independent read first, then talks to the implementer directly, then one verdict), scout (design time only; condenses expensive semantic retrieval for the lead).
2. `agents/<role>.md`: frontmatter with Sonnet and the tool list, body that loads the role text. The lead is the main thread, with an `agents/lead.md` usable as the session agent (like `research-pi`).
**Deliverables**: `plugins/murmuration-software/agents/{lead,implementer,reviewer,scout}.md`; `plugins/murmuration-software/skills/build-loop/references/{implementer,reviewer,scout}.md`
**Consistency Checks**: `python3 -I -c "import pathlib,sys; a=pathlib.Path('plugins/murmuration-software/agents'); sys.exit(sorted(p.stem for p in a.glob('*.md'))!=['implementer','lead','reviewer','scout'])"` (expected: PASS)
**Commit**: `feat(software): implementer, reviewer and scout roles`

## Step 2: The build loop
**Goal**: The lead's procedure applies the Phase A policies and Eliott's answers.
**Implementation Logic**:
1. `skills/build-loop/SKILL.md`: frame → design (architecture report; scouts here when retrieval is expensive) → roadmap (managing-roadmaps) → per level: dispatch implementers in the background with briefs under the brief contract; reviewers per [REVIEW] leaf; handle completions once per level → integrate (rebase onto the integration tip, re-verify, `git merge --no-ff`) → cleanup.
2. Policies are read from the profile, never restated as numbers in prose: `reviewers.per_leaf`, `reviewers.on_tie`, `lambda`, `worker.turn_limit`, `lead.continuity`. Where the skill needs a number it says which key holds it.
3. A pre-leaf scout is not a step; a leaf whose design question is open goes back to design.
**Deliverables**: `plugins/murmuration-software/skills/build-loop/SKILL.md`
**Consistency Checks**: `python3 -I -c "import sys; t=open('plugins/murmuration-software/skills/build-loop/SKILL.md',encoding='utf-8').read(); sys.exit(not all(k in t for k in ['reviewers.on_tie','lambda','lead.continuity','brief-contract','--no-ff']))"` (expected: PASS)
**Commit**: `feat(software): build loop for the lead`

## Step 3: Verdict format and parser
**Goal**: Reviews end in a machine-readable verdict the core can file.
**Implementation Logic**:
1. Format: a final block `verdict: <ACCEPT|FIX|DRIFT|OVER-DEFENCE|ESCALATE>` followed by `findings:` lines (`- <file or area>: <defect>`), documented in the reviewer role text.
2. `core/python/verdict.py`: `parse_verdict(text) -> Verdict`; unknown verdicts and a missing block are errors. The prediction ledger will file `review` records from it.
**Deliverables**: `core/python/verdict.py` (`parse_verdict`, `Verdict`, `VERDICTS`, `selftest`); reviewer role text (verdict section)
**Consistency Checks**: `python3 -I core/python/verdict.py --selftest` (expected: PASS)
**Commit**: `feat(core): verdict format and parser for software reviews`
