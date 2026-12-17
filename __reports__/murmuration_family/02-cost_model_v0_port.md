# Murmuration family: cost model v0 port and its differential checks

Date: 2026-12-17. Leaf: [`cost_model_v0`](../../__roadmap__/murmuration_family/next/cost_model_v0.md).
Implements [architecture v0 §4.2](00-architecture_v0.md). Code: `core/python/cost_model/`. Lab: `agent-cost-theory` at 691002c (closed, read only).
Check: `python3 -I core/python/cost_model/selftest.py` (12 checks, PASS).

## Findings

1. **The replay port is exact.** `replay_session` equals the lab's `replay.py` and `replay_refined.py` on 90 recorded calls (two synthetic sessions,
   two short real ones): every branch, context, u, r, w, and the per-call score, with relative difference 0. `fit_p_sh` returns the lab's medians.
2. **`decide()` reproduces synthesis rows 1 to 11 at rho = 0.05 and 0.10, but most rows are lookups.** The lab's break-evens for rows 1 to 4 and 9 to 11
   are Wolfram-simulator outputs (claim w02-c9) and rows 5 to 8 are ledger-replay outputs on a 15 MB ledger (claim w02-c10). Neither can be recomputed
   from the closed forms, so they are fixtures (`fixtures/simulator.json`), interpolated in the floor F and in rho, and the policy rules (bracket against
   break-even, strict lambda against lambda*) are ported code. The closed forms are cross-checks only.
3. **`predict()` reproduces the M6a scores exactly.** On the 21-sequence M6a topology it gives the flows behind P1, P2, P4 and P5, equal to the values
   `score_m6a.py` measured. The four "testable predictions" are replay-accuracy predictions, so this checks the port, not a forecast of an unseen run.
4. **Planned mode is rough.** Fed only the role mix of M6a, it puts the point at 55.1 USD against 77.6 USD logged (-29%), inside a wide interval (14.9 to 204).
   Fed the true call counts it gives 58.7 USD, interval 24.6 to 105.7. Not a gate; the interval is a p10-p90 envelope, not a confidence level.

## Differential table

"Method" is `ported` (code computes it) or `fixture` (a recorded lab number, cited). Difference = port minus lab, in the lab's unit. Rows 12 and 13 carry no number.

| Check | Lab value | Port value | Difference | Method |
|:--|:--|:--|:--|:--|
| Replay, 90 calls: branch, C, u, r, w, gap | lab `replay.predict` | same | 0 | ported |
| Replay score m and read error, real sessions | lab `replay.score` | same | 0 | ported |
| p_sh fit (median first-call read per block and role) | `replay_refined.fit` | same | 0 (equal) | ported |
| M6a P1, warm mean m (< 0.001) | 4.5703e-05 | 4.5703e-05 | 0 | ported |
| M6a P2, first mean m (0.10 to 0.35) | 0.23208 | 0.23208 | 0 | ported |
| M6a P3, expiry and compaction (n = 5 < 10) | no test; 0.17474, 0.095823 | no test; same | 0 | ported |
| M6a P4, total r error (+-1%) | +2.4529e-05 | +2.4529e-05 | 0 | ported |
| M6a P4, total w error (+-10%) | -3.4316e-04 | -3.4316e-04 | 0 | ported |
| M6a P5a, read share (>= 0.90) | 0.97076 | 0.97076 | 0 | ported |
| M6a P5b, 5 min records in main sessions | 0 (639 main records, all 1 h) | 0 (tau 3600 for every main call) | 0 | ported; record counts fixture |
| M6a priced flows, port against logged | n/a | +0.26% | n/a | ported (informational; tolerance 1%) |
| Row 1, K* lead, Candler / Murmuration, rho 0.05 | 37 / 32 calls | 36.95 / 31.63 | -0.05 / -0.37 (rounding) | fixture (w02-c9) |
| Row 1, same, rho 0.10 | 33.52 / 28.83 (CSV) | 33.52 / 28.83 | 0 | fixture (w02-c9) |
| Row 2, K* subagents, rho 0.05 / 0.10 | about 22 / 20.0 to 20.1 | 22.52 / 20.03 | +0.5 / 0 | fixture (w02-c9) |
| Row 3, scout break-even, rho 0.05 / 0.10 | 0.40 +- 0.05 | 0.404 / 0.383 | inside | fixture (w02-c9) |
| Row 4, turn limit N = 40, K*, rho 0.05 | roughly 6 to 7 (author 7.3, coarse grid 6.3) | 7.257 | inside 6.3 to 7.3 | fixture (w02-c9) |
| Row 4, N = 40, rho 0.10 | 8.25 (CSV; synthesis gives no rho 0.10 figure) | 8.249 | 0 against the CSV; above "6 to 7" | fixture (w02-c9) |
| Row 4, N = 20 | none, dearer even at K = 0 (rho 0.05) | 0 (rho 0.05); 1.78 (rho 0.10) | 0 | fixture (w02-c9) |
| Row 5, child type residue, Candler / Murmuration | +5.7% / +3.7% | +5.70% / +3.70% | 0.00 / 0.00 pp | fixture (w02-c10) |
| Row 5, simulator, text-only difference | -1.3% | -1.3% | 0 | fixture (synthesis row 5; run not found) |
| Row 6, T = 200k vs 218k, Candler / Murmuration | +0.85% / +1.3% | +0.850% / +1.329% | 0.00 / +0.03 pp | fixture (w02-c10) |
| Row 6, T = 180k | +3.6% / +4.5% | +3.58% / +4.46% | -0.02 / -0.04 pp | fixture (w02-c10) |
| Row 6, T = 250k | within noise | -0.24% / -0.75% | inside | fixture (w02-c10) |
| Row 6, closed-form T* (explorer-w01-e inputs) | 256 to 281k | 280.7k | inside | ported |
| Row 7, per-level batching, Candler | -0.54% | -0.537% | +0.003 pp | fixture (w02-c10) |
| Row 8, foreground, Candler / Murmuration | 0.5% / 1.8% saved | 0.538% / 1.757% | within rounding | fixture (w02-c10) |
| Row 9, merge k = 2 / k = 4, rho 0.05 | 6% / 13% | 6.07% / 12.51% | within rounding | fixture (w02-c9) |
| Row 9, with review, F = 28k / 120.6k | 14% / 27% | 14.4% / 27.0% | within rounding | fixture (w02-c9) |
| Row 9, rho 0.10, k = 2 / k = 4 | 6.5% / 12.8% (CSV) | 6.52% / 12.81% | 0 | fixture (w02-c9) |
| Row 10, hand-back cap H = 1000 / 1500, rho 0.05 | about 0.04 to 0.08 | 0.058 / 0.083 | inside | fixture (w02-c9) |
| Row 11, lambda* | about 9, interval 6 to 15 | 9 (unrounded 8.98), interval 6.0 to 15.4 | 0 | fixture (w02-c9) |
| Row 11, tie rule | ties go to one reviewer | lambda = 9 gives 1; 9.5 gives 2; `reviewers.on_tie` = 2 gives 2 | n/a | ported |
| Rows 12, 13 | not priced | not ported | n/a | none |

## Fixture-only numbers

Every number below is data with its claim id and report, in `fixtures/simulator.json` (built by `fixtures/build.py` from the lab's committed CSVs; no `.wl` file, no Wolfram call).

| Numbers | Claim | Report |
|:--|:--|:--|
| K* (D7b), scout (D8), turn limit (D4), merge k (D3), hand-back cap (D7c), lambda* (D6b), both rho rows | w02-c9 | `__reports__/wave-02/author-w02-1/breakeven_c9.csv`; the lambda* interval and 64/37 escapes are in the claim text |
| Compaction threshold, child type, wake-up batching, foreground | w02-c10 | `__reports__/wave-02/reproducer-w02-4/null_checks.csv`, `rq2_results.csv` |
| Measured floors F (120.6k, 105.6k, 77.8k, 76.8k) | w02-c8 | `__reports__/wave-02/research-pi/compaction_floor.csv` |
| Calibration (P0, L, y, p_sh) and growth delta | explorer-w02-a, explorer-w01-a | `calibration.csv`; the wave-01 `calls.csv` (delta, p_sh fit) |
| M6a calls and truth | author-w02-4 | `m6a_calls.csv`; the lab's scores `p_scores.csv` |

## Known limits

- **K, the restart overhead, is unmeasured.** The bracket is 3 to 20 calls from a probe; rows 1 and 2 rest on it. Row 2 is thin: K* = 22.5 at rho 0.05 and 20.03 at rho 0.10, against a bracket top of 20.
- **The reviewer's catch rate is not identified** (planted-defect kit: 7 of 7 found). Row 11 assumes a fixed catch rate and prices an escape at lambda. At lambda = 9 the choice is a tie, and lambda sits inside the interval 6 to 15, so its sign is not resolved.
- **The child-type sign is contested.** Replay says a session child costs more (+5.7%, +3.7%); the simulator says less when only the returned text differs (-1.3%). No model has both mechanisms.
- **Wall time is absent**, so rows 8 and 9 hold only on tokens.
- Planned mode does not model a restart policy, idle expiry between planned calls, or merges; it assumes warm gaps of 30 s and compacts at the realised 218k.
- The rows 5 to 8 fixtures were priced at the lab's own ratios and carry no rho dependence; the port returns them unchanged at rho 0.10.

## Spec defects

- **Row 4 "6 to 7" against the data.** The simulator CSV gives 7.26 at rho 0.05 (the lab reads it "roughly 6 to 7") and 8.25 at rho 0.10, outside that range. The port returns both; no tolerance was widened.
- **Row 11 has no rho 0.10 row.** `breakeven_c9.csv` holds D6b only at rho 0.05; the lab calls lambda* F-independent, and no rho 0.10 run exists. The port returns the same lambda* at both.
- **The leaf's "closed forms" do not generate the break-evens.** The gate "decide() reproduces rows 1 to 11" can only test the lookup, the interpolation and the decision rules.
- **Row 5's -1.3% has no committed source** among the CSVs and claims I could read; it is typed from the synthesis.
- **M6a had 972 scored calls, not 983** (941 warm, 21 first, 5 expiry, 5 compaction), as in `p_scores.csv`.

## What each decision compares (fix round)

Every decision compares the parameter its synthesis row says "flips if" with the break-even, so the parameter moves the answer.

| Row | Parameter | Rule |
|---|---|---|
| 1, 2 | `restart_overhead_K` | restart iff K_high < K*(F, rho); `detail` gives the call at K_low and at K_high and `straddles` when they differ |
| 3 | `cut`, the expected implementer-call cut (a question argument) | scout iff cut > x*; unmeasured (absent) means no scout |
| 4 | `worker.turn_limit` and K | a limit is set only when the profile sets one (null: none, break-even still reported); it pays iff K_high < K*(N); K* is held at the nearest fixture N (20 or 40) beyond it and flagged `outside_fixture_range` |
| 11 | `lambda` | two reviewers iff lambda > 9 strictly; a tie goes to `reviewers.on_tie` |

Why 9 and not 8.978: the synthesis reports lambda* as 9, Eliott set lambda against that value, and the 95% interval 6 to 15 makes a 0.02 gap meaningless. The rounded 9 is the decision threshold; the unrounded mean of the two rows, 8.978, is in `detail.lambda_star_unrounded`. At rho other than 0.05 the result carries `outside_fixture_range`, since the rows exist only at 0.05.

Inputs: NaN or infinite numbers (policy values, question arguments) and a K bracket with low above high raise ValueError. The host constants (cache lifetimes 3600 s and 300 s, warm gap 30 s) are in `providers.PROVIDERS["anthropic"]`, each with its source, selected by `prices["provider"]` (default `anthropic`). The 218k realised compaction threshold stays a fixture with claim w02-c10. `closed_form_check` has no claim id: the fixture says so and cites the wave-01 report.

## Agenda for model v1

What each row would need, and whether it is computable in stdlib Python.

| Row | Needs | Computable in stdlib Python | How |
|---|---|---|---|
| 1, 2 (restart vs compaction) | K* from the model rather than a fixture | yes, to about 10% | renewal-reward: cost per call of a restart cycle against a compaction cycle, with the closed forms already in the port; the 10% is the expected gap to the simulator |
| 3 (scout) | x* | partly | a scout ratio, 0.43 from the closed form against the simulator's 0.40; the catch/cut side stays unmeasured |
| 4 (turn limit) | K*(N) for any N | yes | model.md section 6 gives the restart-per-N cost; replaces the N=20/40 interpolation |
| 5 to 8 (child type, compaction threshold, wake-up batching, foreground) | paired counterfactual replays | no, not without the private ledger | `rq2_counterfactuals` replays the logged calls under each alternative; the ledger is private, so these stay fixtures |
| 9, 10 (merge k, handback cap) | a measured saving and quality loss | no | the break-even is a simulator output and the saving is unmeasured |
| 11 (reviewers) | catch rate | no | identified by no run; lambda* stays a fixture |

## The predict interval

The planned-mode interval is the p10 to p90 envelope of P0, L, delta and y taken together, so it assumes full correlation across sessions. On M6a it is 14.9 to 204 USD, with a point of 55.1 against 77.6 logged (inside, but too wide to be informative yet). With the true call counts it is 58.7 and 24.6 to 105.7. It is an envelope, not a confidence level; narrowing it needs the correlation between sessions, which v0 does not model.
