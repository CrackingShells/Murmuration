# Brief contract skill

**Goal**: One core skill teaches every brief, hand-off note and lead hand-off to state goal, decisions, constraints and done-when, to locate code through colgrep, and to name files only as artefacts or contracts.
**Pre-conditions**:
- [x] Architecture v0 §4.4 written; Eliott's observation recorded (explicit file lists make a new agent read everything and raise K)
**Success Gates**:
- ⬜ [static] `core/skills/brief-contract/SKILL.md` has frontmatter (`name: brief-contract`, a description that triggers on writing a brief, a hand-off note, or a subagent prompt) and states the four parts, the colgrep rule and the file rule, each with its reason
- ⬜ [static] It includes one short good brief and one bad brief (an exhaustive file list), and says how the ledger's `restart` records (K against brief length and named files) will test the contract
- ⬜ [run] `python3 -I -c` frontmatter check: the file parses as `---` YAML-like header with `name` and `description`, and the body stays under 150 lines
**References**: [R01 §4.4, §4.3](../../__reports__/murmuration_family/00-architecture_v0.md) — the contract and the `restart` record that tests it; `plugins/murmuration/skills/research-loop/SKILL.md` — house style of a Murmuration skill

## Step 1: Write the skill
**Goal**: The shared brief contract exists as a skill both plugins will vendor.
**Implementation Logic**:
1. Four parts, in order: goal; decisions already made (so the reader does not reopen them); constraints (environment, git rules, budget, cleanup); when the task is done (gates the reader can run).
2. Locating code: point to colgrep semantic search with the worktree path; do not paste code the reader can find.
3. Files: name a file only when it is the artefact to change or a contract to obey. Never list files exhaustively. Why: the reader opens every named file, which raises the restart overhead K and input cost (Eliott, 2026-12-17).
4. The same contract applies to hand-off notes (a lead's own included): roadmap status, open reviews, agent registry, decisions, colgrep pointers.
5. Keep it short. It is loaded into many sessions, so every line costs tokens in each.
**Deliverables**: `core/skills/brief-contract/SKILL.md` (sections: The four parts, Locating code, Naming files, Hand-off notes, How this is measured)
**Consistency Checks**: `python3 -I -c "import sys; t=open('core/skills/brief-contract/SKILL.md',encoding='utf-8').read().split('\n'); sys.exit(not(t[0]=='---' and any(l.startswith('name: brief-contract') for l in t[:6]) and any(l.startswith('description:') for l in t[:6]) and len(t)<150))"` (expected: PASS)
**Commit**: `feat(core): brief contract skill shared by every family plugin`
