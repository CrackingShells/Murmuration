# Prediction ledger

**Goal**: Before a level or wave is dispatched the core records the cost model's prediction; at close it records actuals from the spend state, raises a drift notice when they leave the interval, and measures K per fresh start, reviewer catches and merge savings.
**Pre-conditions**:
- [ ] cost_model_v0, mcp_server and software_hooks merged
**Success Gates**:
- ⬜ [run] `ledger_predict` writes a `predict` record (topology, policy snapshot with sources, model name, flows, USD, interval); `ledger_close` writes a `close` record with actuals per agent from the budget state and the ratio to the prediction
- ⬜ [run] On a replayed level a planted actual outside the interval raises a drift notice (a puzzle in research, a notice in software), and one inside does not
- ⬜ [run] A `restart` record gets `K_calls` computed as the lab's `restart_overhead.py` defines it (calls before the first write to a new path or a commit), joined to `brief_tokens` and `brief_files`
- ⬜ [run] `review` records are filed from parsed verdicts; FIX findings and defects found later in merged leaves are counted per leaf
- ⬜ [run] `status` shows the last prediction against actuals
- ⬜ [review] An adversarial verifier finds no drift-logic error (interval edges, missing agents, a level closed twice)
**References**: [R01 §4.3](../../../../../__reports__/murmuration_family/00-architecture_v0.md) — record kinds and fields; [R06](../../../../../__reports__/murmuration_family/02-cost_model_v0_port.md) — `predict()` output; the lab's `restart_overhead.py` (colgrep in the agent-cost-theory path) — the K definition

## Step 1: Ledger and its records
**Goal**: One append-only ledger with the five record kinds.
**Implementation Logic**:
1. `core/python/ledger.py`: append under a file lock, read with a size cap; records validated against R01 §4.3; a level id ties predict to close; a second close is refused.
2. `ledger_predict` and `ledger_close` tool modules; `status` gains the last pair.
**Deliverables**: `core/python/ledger.py` (`append`, `read`, `close_level`, `selftest`), `core/python/mcp_tools/ledger_predict.py`, `core/python/mcp_tools/ledger_close.py`, `core/python/mcp_tools/status.py`
**Consistency Checks**: `python3 -I core/python/ledger.py --selftest && python3 -I core/python/mcp_server.py --selftest` (expected: PASS)
**Commit**: `feat(core): prediction ledger with predict and close records`

## Step 2: Drift notices
**Goal**: A miss outside the interval reaches each plugin's lead.
**Implementation Logic**:
1. At close, outside `[low, high]`: research writes a puzzle under the lab's `__scrupuli__/`; software adds a notice to the resume brief and `status`. The notice names the model, the parameter with the largest share of the miss, and suggests re-measuring or swapping `policy.cost_model`.
2. Interval edges inclusive; agents missing from the prediction are reported.
**Deliverables**: `core/python/ledger.py` (`drift`), research and software notice writers
**Consistency Checks**: `python3 -I core/python/ledger.py --selftest` (expected: PASS)
**Commit**: `feat(core): drift notices when actual cost leaves the predicted interval`

## Step 3: K, catches and merge savings
**Goal**: The ledger measures what Phase A could not.
**Implementation Logic**:
1. K: from the transcript of each fresh start (hand-off or restart), by the lab's definition; completes the `restart` record.
2. Catches: `review` records from `verdict.parse_verdict`; a defect found later in a merged leaf is filed with `late: true`.
3. Merge savings: calls per leaf when one child held several leaves, recorded at close.
**Deliverables**: `core/python/ledger.py` (`k_calls`, `file_review`, `merge_saving`), selftests
**Consistency Checks**: `python3 -I core/python/ledger.py --selftest && python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(core): measure restart overhead, reviewer catches and merge savings`
