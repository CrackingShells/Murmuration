# Cost model v0

**Goal**: The Phase A token cost model runs inside the core as stdlib Python, behind the interface of architecture §4.2, and reproduces the lab's numbers with no Wolfram.
**Pre-conditions**:
- [ ] profile_contract merged (the policy block supplies K, λ, ρ, α, compaction floors)
- [x] The lab is closed and its scripts are readable at `/Users/hacker/Documents/src/CrackingShells/agent-cost-theory/` (commit 691002c)
**Success Gates**:
- ⬜ [run] `python3 -I core/python/cost_model/selftest.py` exits 0: the replay port matches the lab's `replay.py`/`replay_refined.py` outputs on recorded fixtures exactly (same integers) or within float rounding
- ⬜ [run] `decide()` reproduces synthesis rows 1–11 (break-evens 37 and 32 calls for the lead, ~22 for subagents, 0.40 ± 0.05 for the scout, the 6–7 turn-limit K, +0.85%/+1.3% and +3.6%/+4.5% for compaction thresholds, 6%/13% for merge k, λ* ≈ 9 with 6–15) within the lab's rounding, at ρ = 0.05 and ρ = 0.10
- ⬜ [run] `predict()` on the M6a topology reproduces the four testable predictions the lab scored (`score_m6a.py`)
- ⬜ [static] Every Wolfram-only number is a fixture citing its claim id and wave report; no `.wl` file or Wolfram call is used
- ⬜ [review] An adversarial verifier runs the lab's scripts and the port on the same inputs and finds no mismatch beyond rounding
**References**: [R01 §4.2](../../../__reports__/murmuration_family/00-architecture_v0.md) — the interface; [R03 model.md](/Users/hacker/Documents/src/CrackingShells/agent-cost-theory/__design__/model.md) — the per-call rule and closed forms; [R02 synthesis](/Users/hacker/Documents/src/CrackingShells/agent-cost-theory/__statera__/synthesis.md) — the target numbers and their claim ids

## Step 1: Port the per-call cache rule and the replay
**Goal**: The core replays a session's calls into token flows (u, r, w, y) exactly as the lab does.
**Implementation Logic**:
1. Locate the lab's replay with colgrep on the lab path (`replay.py`, `replay_refined.py`, the calibration and ledger builders). Port the per-call rule: warm prefix read, write of the rest, expiry at τ, the shared prefix p_sh, compaction renewal.
2. Fixtures: run the lab scripts on a small set of inputs (a synthetic session that exercises warm, expiry and compaction calls, plus two short real sessions from the lab's own inputs) and record their outputs under `core/python/cost_model/fixtures/`. The lab is read-only: write nothing there.
3. `selftest.py` compares the port to the fixtures.
**Deliverables**: `core/python/cost_model/__init__.py`, `core/python/cost_model/replay.py` (`replay_session`, `Flows`), `core/python/cost_model/fixtures/`, `core/python/cost_model/selftest.py`
**Consistency Checks**: `python3 -I core/python/cost_model/selftest.py` (expected: PASS)
**Commit**: `feat(cost_model): port the Phase A per-call cache rule and replay`

## Step 2: Closed forms and decisions
**Goal**: `decide(question, policy)` answers synthesis rows 1–11 with choice, break-even, margin and sources.
**Implementation Logic**:
1. Port the closed forms of `model.md` and `rq2_counterfactuals.py`: restart against compaction (reads ≈ N·C₀ + δN²/2 over the compaction floor F), scout break-even, turn limit with cold restart, compaction threshold, merge k, hand-back cap.
2. The simulator's break-evens (λ* and its interval, anything else only the Wolfram simulator produced) enter as fixtures with claim ids.
3. The decision for the second reviewer is `λ > λ*` strictly; a tie returns `policy.reviewers.on_tie`.
**Deliverables**: `core/python/cost_model/closed_forms.py`, `core/python/cost_model/decide.py` (`decide`, `QUESTIONS`), `core/python/cost_model/fixtures/simulator.json`
**Consistency Checks**: `python3 -I core/python/cost_model/selftest.py` (expected: PASS)
**Commit**: `feat(cost_model): closed forms and policy decisions from the synthesis`

## Step 3: Predict a planned topology
**Goal**: `predict(topology, policy, prices)` returns per-session flows and USD with an interval, and the model registry names it `phase_a_v0`.
**Implementation Logic**:
1. Inputs as in R01 §4.2. Per-role call counts and context growth come from the lab's calibration (fixtures); the interval comes from their spread.
2. `REGISTRY = {"phase_a_v0": ...}`; `policy.cost_model` selects; an unknown name is an error.
3. Selftest: the M6a topology reproduces the four testable predictions `score_m6a.py` scored.
**Deliverables**: `core/python/cost_model/predict.py` (`predict`, `Prediction`, `REGISTRY`)
**Consistency Checks**: `python3 -I core/python/cost_model/selftest.py` (expected: PASS)
**Commit**: `feat(cost_model): predict a planned topology with an interval`

## Step 4: Port report
**Goal**: A short report says what was ported, how it was checked, and what is fixture-only.
**Implementation Logic**:
1. Table of every synthesis row and lab check: lab value, port value, difference, method (ported or fixture).
2. Known limits carried from the synthesis (K unmeasured, catch rate unidentified, child-type sign contested, wall time absent).
**Deliverables**: `__reports__/murmuration_family/02-cost_model_v0_port.md`
**Consistency Checks**: `test -s __reports__/murmuration_family/02-cost_model_v0_port.md` (expected: PASS)
**Commit**: `reports(murmuration_family): cost model v0 port and its differential checks`
