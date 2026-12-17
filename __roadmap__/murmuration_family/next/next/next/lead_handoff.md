# Lead hand-off

**Goal**: When the lead's context crosses `policy.lead.handoff_at`, it is told to hand off; it writes a note under the brief contract, and a new lead session resumes from it with roadmap, reviews and registry intact. `lead.continuity = "compact"` keeps the compaction path.
**Pre-conditions**:
- [ ] software_hooks merged (registry, roadmap resume brief)
**Success Gates**:
- ⬜ [run] The budget hook emits one hand-off notice per session when the main thread's context crosses `handoff_at`, only under `lead.continuity = "handoff"`; the selftest covers below, at and above the threshold, the compact setting, and a project override of `handoff_at`
- ⬜ [run] `handoff.py write` produces a note with the four brief-contract parts plus roadmap status, open reviews, registry and decisions, and refuses a note that lists files beyond artefacts and contracts
- ⬜ [run] `handoff.py start` prints, per host, the command that starts a new session from the note, or the prefill link where the host only prefills, as R05 found; it starts nothing itself
- ⬜ [run] In a scratch project, a headless `claude -p` lead given only the note's first message answers roadmap status, open reviews and registry correctly, scored by a script against the files
- ⬜ [run] When auto-compaction fires first, PreCompact and the SessionStart `compact` brief reload the same state
- ⬜ [review] An adversarial verifier finds no state lost between the old lead and the new one
**References**: [R05 lead_handoff consequence](../../../../../__reports__/murmuration_family/01-harness_reach_v0.md) — how each host starts a session from a note; `core/skills/brief-contract/SKILL.md` — the note's contract

## Step 1: Hand-off notice
**Goal**: The lead learns it is time, once.
**Implementation Logic**:
1. In the core budget hook (Python and Rust), main thread only: compare the latest context size, already read from the transcript, with `handoff_at` from the merged policy; emit the notice, record it in `harness.jsonl`, never repeat it in the session.
2. The notice names the build loop's hand-off step and the policy key, not a number.
**Deliverables**: `core/python/budget.py` (`handoff_notice`), `core/rust/src/budget.rs`, selftests
**Consistency Checks**: `python3 -I core/python/budget.py --selftest && CARGO_TARGET_DIR=$TMPDIR/mf-handoff cargo test --features testclock --manifest-path core/rust/Cargo.toml` (expected: PASS)
**Commit**: `feat(core): notify the lead at the hand-off threshold`

## Step 2: Note and start
**Goal**: The note is written to contract, and a new session can start from it.
**Implementation Logic**:
1. `handoff.py write`: assemble the note from the registry, roadmap status and the lead's decisions; write it under `__statera__/handoffs/<ts>.md`; check it against the brief contract.
2. `handoff.py start`: detect the host and print the start command or link; append a `restart` ledger record (brief tokens, files named) for prediction_ledger to complete.
3. The build-loop skill's hand-off step.
**Deliverables**: `plugins/murmuration-software/scripts/handoff.py` (`write_note`, `start_command`, `selftest`), build-loop hand-off section
**Consistency Checks**: `python3 -I plugins/murmuration-software/scripts/handoff.py --selftest` (expected: PASS)
**Commit**: `feat(software): hand-off note and new-session start per host`

## Step 3: End-to-end resume check
**Goal**: A new lead really resumes from the note.
**Implementation Logic**:
1. `scripts/e2e_handoff.py`: a scratch repository with a three-leaf roadmap, a registry and an open review; write the note; run `claude -p --plugin-dir` with the note's first message; score the answers against the files.
2. The same check in `compact` mode through the SessionStart brief. Remove the scratch repository afterwards.
**Deliverables**: `scripts/e2e_handoff.py`
**Consistency Checks**: `python3 -I scripts/e2e_handoff.py` (expected: PASS)
**Commit**: `test(software): new lead resumes from the hand-off note`
