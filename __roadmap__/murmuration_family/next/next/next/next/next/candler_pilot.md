# Candler pilot

**Goal**: `murmuration-software` runs Candler's next milestone; the prediction ledger records the predicted cost before dispatch and scores the actual cost after, so the cost model meets a real campaign.
**Pre-conditions**:
- [ ] family_verification merged
- [ ] Eliott's go: which milestone, the budget cap, and that the family branch may be installed in the Candler checkout
**Success Gates**:
- ⬜ [run] A `predict` record exists for every roadmap level before its dispatch, and a `close` record after it
- ⬜ [run] The pilot's total actual cost is inside the predicted interval, or a drift notice was raised and is explained in the report
- ⬜ [run] K is measured for every lead hand-off and every restarted worker, with brief length and named files beside it
- ⬜ [static] `__reports__/murmuration_family/05-candler_pilot_v0.md` compares predicted and actual cost per level and per role, against Candler's M0–M5b costs, and says whether the model needs replacing
**References**: Candler's own roadmap and agent-token-costs rounds (in the Candler checkout); [R06](../../../../../../../__reports__/murmuration_family/02-cost_model_v0_port.md) — model limits

## Step 1: Predict and run
**Goal**: The milestone runs under the software plugin with a prediction on record.
**Implementation Logic**:
1. Install the plugin from the family branch into the Candler checkout (local marketplace or `--plugin-dir`). The lead (main thread) authors the milestone's roadmap with the build loop and records `ledger_predict` per level.
2. Run the milestone; the lead records `ledger_close` per level. No push unless Eliott asks.
**Deliverables**: Candler roadmap and ledger (in the Candler checkout); the ledger copy under `__reports__/murmuration_family/pilot/`
**Consistency Checks**: `python3 -I -c "import json,sys; r=[json.loads(l) for l in open('__reports__/murmuration_family/pilot/ledger.jsonl')]; k={x['kind'] for x in r}; sys.exit(not {'predict','close'}<=k)"` (expected: PASS)
**Commit**: `reports(murmuration_family): Candler pilot ledger`

## Step 2: Score
**Goal**: The prediction is judged and the model's fate decided.
**Implementation Logic**:
1. Per level and per role: predicted interval, actual, ratio; drift notices and their explanations; K against brief length.
2. Verdict on `phase_a_v0`: keep, re-measure a named parameter, or open a model v1 lab in agent-cost-theory.
**Deliverables**: `__reports__/murmuration_family/05-candler_pilot_v0.md`
**Consistency Checks**: `test -s __reports__/murmuration_family/05-candler_pilot_v0.md` (expected: PASS)
**Commit**: `reports(murmuration_family): Candler pilot scored against the prediction`
