"""Policy decisions from the Phase A synthesis: decide(question, policy) -> {choice, break_even, margin, sources}.

Each question is a row of the synthesis (agent-cost-theory __statera__/synthesis.md). The numbers behind the rows are fixtures
(fixtures/simulator.json): the break-evens come from the lab's Wolfram simulator (claim w02-c9), the paired compaction and child-type
numbers from its ledger replay (claim w02-c10). Nothing here calls Wolfram. The policy is the merged policy of core/python/profile.py
(key -> entry with `value`, or `low`/`high`); every parameter that has a profile key is read from it.

Question: a name from QUESTIONS, or {"name": ..., plus the question's own parameters, listed in QUESTIONS}.
Result: choice (str), break_even (number or None), margin (number or None, signed, in the unit of break_even; positive means the
choice holds with room), sources (list of {claim, report, method}), and `detail` with what led there.
Break-evens are read from the fixture grid: linear in the compaction floor F, then linear in rho between the two price rows (0.05, 0.10);
outside the grid the nearest value is used and `detail["outside_fixture_range"]` says so.
"""
import json
import math
import os

from .closed_forms import compaction_threshold, interp

HERE = os.path.dirname(os.path.abspath(__file__))
_FX = {}


def fixture():
    if not _FX:
        with open(os.path.join(HERE, "fixtures", "simulator.json")) as f:
            _FX.update(json.load(f))
    return _FX


def entry(policy, key, default=None):
    if key not in policy:
        if default is None:
            raise ValueError("policy has no %r" % key)
        return default
    return policy[key]


def finite(x, what):
    """x as a finite number, else ValueError (NaN, infinity, a non-number)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        raise ValueError("%s must be a finite number, got %r" % (what, x))
    return x


def check_numbers(v, what):
    if isinstance(v, dict):
        for k, x in v.items():
            check_numbers(x, "%s.%s" % (what, k))
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        finite(v, what)


def pvalue(policy, key, default=None):
    e = entry(policy, key, None if default is None else {"value": default})
    if "value" not in e:
        raise ValueError("policy %r has a range, a value is needed here" % key)
    check_numbers(e["value"], "policy " + key)
    return e["value"]


def prange(policy, key):
    e = entry(policy, key)
    lo, hi = (e["low"], e["high"]) if "low" in e else (e["value"], e["value"])
    finite(lo, "policy %s low" % key)
    finite(hi, "policy %s high" % key)
    if lo > hi:
        raise ValueError("policy %s: low %r is above high %r" % (key, lo, hi))
    return lo, hi


def qnum(q, name, default=None):
    """A numeric question argument, finite, or `default` when absent or None."""
    v = q.get(name)
    return default if v is None else finite(v, "question " + name)


def rho_of(policy):
    return finite(pvalue(policy, "price_ratios")["rho"], "price_ratios.rho")


def floor_of(policy, role, corpus=None, F=None):
    """The compaction floor: an explicit F in the question, else the measured floor of the named corpus, else the policy's."""
    if F is not None:
        return float(finite(F, "question F"))
    if corpus is not None:
        return fixture()["floors"][role][corpus]
    return pvalue(policy, "compaction_floor")[role]


def zero_if_dearer(row):
    """The row's break-even. A row with no root because the alternative is dearer at every K (the D4 limit at some F and rho) counts as 0: no K pays."""
    if row["value"] is None and row["note"].startswith("far: alternative dearer"):
        return 0.0
    return row["value"]


def breakeven(block, F, rho):
    """(value, range, flags) of a simulator break-even block at floor F and price ratio rho; value None when the simulator found no root."""
    rows = fixture()["breakeven"]["decisions"][block]["rows"]
    by_rho, flags = {}, []
    for r in sorted({r["rho"] for r in rows}):
        pts = [(x["F"], zero_if_dearer(x)) for x in rows if x["rho"] == r and zero_if_dearer(x) is not None]
        if not pts:
            continue
        v, clamped = interp(F, [p[0] for p in pts], [p[1] for p in pts])
        by_rho[r] = v
        if clamped:
            flags.append("F=%g outside the fixture grid [%g, %g] at rho=%g" % (F, pts[0][0], pts[-1][0], r))
    if not by_rho:
        return None, rows[0]["range"], flags
    rhos = sorted(by_rho)
    v, clamped = interp(rho, rhos, [by_rho[r] for r in rhos])
    if clamped or len(rhos) == 1 and rho not in rhos:
        flags.append("rho=%g outside the fixture rows %s" % (rho, rhos))
    return v, rows[0]["range"], flags


def src(claim, report, method="fixture"):
    return {"claim": claim, "report": report, "method": method}


W2 = "agent-cost-theory/__reports__/wave-02/"
BE_SRC = src("w02-c9", W2 + "author-w02-1/breakeven_c9.csv")
LEDGER_SRC = [src("w02-c10", W2 + "reproducer-w02-4/null_checks.csv"), src("w02-c10", W2 + "reproducer-w02-4/rq2_results.csv")]


def result(choice, break_even, margin, sources, **detail):
    if any(x.get("claim") == "w02-c10" for x in sources):
        detail.setdefault("rho_dependence", "none: the ledger replay was priced at the lab's own ratios and the fixture has one price row")
    flags = detail.pop("flags", [])
    if flags:
        detail["outside_fixture_range"] = flags
    return {"choice": choice, "break_even": break_even, "margin": margin, "sources": sources, "detail": detail}


def restart_or_compact(q, policy, role):
    """Rows 1 and 2. Params: corpus (Candler|Murmuration: the measured floor of that corpus) or F (tokens), instead of the policy's floor.
    break_even: K*, the restart overhead in calls below which a fresh session beats compaction. The parameter that flips the row is K,
    the policy bracket restart_overhead_K (K_low, K_high). The conservative call uses K_high: restart iff K_high < K*, else compaction.
    detail reports the call at both ends (choice_at_low, choice_at_high) and `straddles` when they differ. margin = K* - K_high."""
    F = floor_of(policy, role, q.get("corpus"), q.get("F"))
    kstar, _, flags = breakeven("d7b", F, rho_of(policy))
    lo, hi = prange(policy, "restart_overhead_K")
    at = lambda k: "restart" if k < kstar else "compaction"
    margin = kstar - hi
    return result(at(hi), kstar, margin, [BE_SRC], F=F, K_bracket=[lo, hi], choice_at_low=at(lo), choice_at_high=at(hi), straddles=at(lo) != at(hi),
                  thin=abs(margin) < 0.15 * kstar, flags=flags, role=role)


def lead(q, policy):
    return restart_or_compact(q, policy, "main")


def subagent(q, policy):
    return restart_or_compact(q, policy, "subagent")


def scout(q, policy):
    """Row 3. Param: cut, the expected fraction of implementer calls an H0 scout removes (default: unmeasured, so no scout). break_even x*: the cut
    needed to pay. choice: scout iff cut > x*; with no cut given, no_scout. margin = cut - x* (None without a cut). The lab's believed range
    is 0 to 0.3 (an assumption), returned in detail."""
    F = floor_of(policy, "main", q.get("corpus"), q.get("F"))
    be, rng, flags = breakeven("d8", F, rho_of(policy))
    cut = qnum(q, "cut")
    return result("scout" if cut is not None and cut > be else "no_scout", be, None if cut is None else cut - be, [BE_SRC], F=F, cut=cut,
                  cut_measured=cut is not None, believed_range=rng, flags=flags)


def turn_limit(q, policy):
    """Row 4. The limit N is policy `worker.turn_limit` (null: no limit is set; a question's N, default 40, is then used only to report the break-even).
    The fixture has N = 20 and 40; K* is linear in N between them and held at the nearest beyond (flagged outside_fixture_range). The parameter that
    flips the row is K, the policy restart_overhead_K: a limit with a cold restart pays iff K_high < K*(N). choice: `limit` iff a limit is set and it
    pays; `none` otherwise. detail.would_pay says whether a limit of that N pays, whatever the policy. margin = K* - K_high."""
    e = entry(policy, "worker.turn_limit")
    set_n = e.get("value") if "value" in e else None
    N = finite(set_n if set_n is not None else q.get("N", 40), "turn limit N")
    F = floor_of(policy, "main", q.get("corpus"), q.get("F"))
    rho = rho_of(policy)
    k20, _, f20 = breakeven("d4_n20", F, rho)
    k40, _, f40 = breakeven("d4_n40", F, rho)
    kstar, clamped = interp(N, [20.0, 40.0], [k20, k40])
    lo, hi = prange(policy, "restart_overhead_K")
    pays = hi < kstar
    flags = f20 + f40 + (["N=%g outside the fixture limits 20 and 40; K* held at the nearest" % N] if clamped else [])
    return result("limit" if set_n is not None and pays else "none", kstar, kstar - hi, [BE_SRC], N=N, limit_set=set_n is not None, would_pay=pays, F=F,
                  K_bracket=[lo, hi], inside_bracket=lo <= kstar <= hi, second_reading=fixture()["turn_limit_second_reading"]["value"] if N == 40 else None,
                  flags=flags)


def child_type(q, policy):
    """Row 5. Contested. Replay (ledger): a session child costs more than a subagent by the residue at zero added first context;
    the simulator, when only the returned text differs, finds the opposite sign. choice: subagent, kept while the replay's lower
    corpus residue is positive; margin = that residue (a fraction of cost); break_even None (no parameter). `contested` is always true."""
    c = fixture()["ledger"]["child_type_session_vs_subagent"]
    res = c["replay_residue_zero_added_first_context"]
    return result("subagent" if min(res.values()) > 0 else "session", None, min(res.values()), LEDGER_SRC + [src("w02-c10", "agent-cost-theory/__statera__/synthesis.md row 5")],
                  contested=True, replay_residue=res, simulator_text_only=c["simulator_text_only_difference"]["value"],
                  sweep_by_borrowed_first_context=c["sweep_by_borrowed_first_context"])


def compaction_threshold_row(q, policy):
    """Row 6. Params: T (the threshold to test, tokens; default 200000). The logged runs realised about 218k; the fixture holds the
    paired extra cost of a lower fixed threshold against 218k, per corpus, interpolated in T. choice: do_not_lower while a threshold
    below the realised one costs more in both corpora; keep when T is at or above it. margin = the smaller extra cost (a fraction).
    The closed form T* (explorer-w01-e inputs) is returned as a cross-check: it lies at or above the 250k window, so a lower
    threshold is not favoured there either."""
    fx = fixture()
    T = float(q.get("T", 200000))
    arms = {b: fx["ledger"]["compaction_threshold_vs_T218k"][b] for b in ("Candler", "Murmuration")}
    ts = sorted(int(k) for k in arms["Candler"])
    extra, flags = {}, []
    base = fx["realised_compaction_threshold"]["value"] / 1000.0
    for b, arm in arms.items():
        pts = sorted([(t, arm[str(t)]["extra"]) for t in ts] + [(base, 0.0)])
        extra[b], clamped = interp(T / 1000.0, [p[0] for p in pts], [p[1] for p in pts])
        if clamped:
            flags.append("T=%g outside the fixture arms" % T)
    cf = fx["closed_form_check"]["inputs"]
    tstar = compaction_threshold(cf["F"], cf["delta"], cf["rho"], cf["alpha"], cf["o"], cf["S"], cf["q"])
    low = T < fx["realised_compaction_threshold"]["value"]
    choice = "do_not_lower" if low and min(extra.values()) > 0 else "keep"
    return result(choice, None, min(extra.values()) if low else None, LEDGER_SRC + [src(None, "agent-cost-theory/__reports__/wave-01/explorer-w01-e/00-findings_v0.md", "closed_form")],
                  T=T, extra_cost_vs_T218k=extra, realised=fx["realised_compaction_threshold"]["value"], closed_form_T_star=tstar,
                  closed_form_T_star_lab_range=fx["closed_form_check"]["T_star_range_k"], flags=flags)


def wakeup_batching(q, policy):
    """Row 7. The lead handles completions per level: the paired change in cost is negative in both corpora (Candler -0.54%, Murmuration -0.11%).
    margin = the smaller saving; break_even None."""
    r = fixture()["ledger"]["wakeup_batching_per_level"]
    return result("batch_per_level", None, min(-v["R"] for v in r.values()), LEDGER_SRC, R=r)


def foreground_background(q, policy):
    """Row 8. Background is kept unless a step waits anyway: moving background children to foreground saves 0.5% (Candler) and 1.8%
    (Murmuration) only if no parallelism is lost, and wall time is not in the model. margin = the smaller saving; break_even None."""
    r = fixture()["ledger"]["background_to_foreground"]
    return result("background", None, min(-v["R"] for v in r.values()), LEDGER_SRC, R=r, wall_time_in_model=False)


def merge_k(q, policy):
    """Row 9. Params: k (2 or 4; default 2), review (bool; default false). break_even: the fraction of calls per leaf that merging k leaves
    must save to pay. choice: unchanged (the saving is unmeasured; the lab's believed range is an assumption 0 to 0.3).
    margin = break_even - top of the believed range, negative while the range still straddles it."""
    k, review = int(q.get("k", 2)), bool(q.get("review", False))
    block = {(2, False): "d3_k2_T3", (4, False): "d3_k4_T3", (2, True): "d3_k2_T4_review"}.get((k, review))
    if block is None:
        raise ValueError("merge_k: the fixture has k=2, k=4 and k=2 with review, not k=%r review=%r" % (k, review))
    F = floor_of(policy, "main", q.get("corpus"), q.get("F"))
    be, rng, flags = breakeven(block, F, rho_of(policy))
    return result("unchanged", be, be - rng[1], [BE_SRC], k=k, review=review, F=F, believed_range=rng, measured_saving=None, flags=flags)


def handback_cap(q, policy):
    """Row 10. Params: H (1000 or 1500 tokens; default 1000). break_even: the added defect probability at which the cap cancels its saving
    (F=main floor, interpolated; SE 0.02 to 0.06, so not distinguishable from 0 by the lab's own words). choice: unchanged; margin None (unmeasured)."""
    H = int(q.get("H", 1000))
    if H not in (1000, 1500):
        raise ValueError("handback_cap: the fixture has H in (1000, 1500)")
    F = floor_of(policy, "main", q.get("corpus"), q.get("F"))
    be, rng, flags = breakeven("d7c_h%d" % H, F, rho_of(policy))
    return result("unchanged", be, None, [BE_SRC], H=H, F=F, believed_range=rng, measured_quality_loss=None, flags=flags)


def second_reviewer(q, policy):
    """Row 11. lambda is the price of one escaped defect, in leaf-costs (policy `lambda`). The simulator's break-even lambda* is 9.10 (F=28k) and
    8.86 (F=120.6k), which the lab states as 'about 9' with a 95% bootstrap interval of about 6 to 15; there is no rho=0.10 row, the lab calls it
    F-independent. A second reviewer is added only when lambda > lambda* strictly, lambda* taken at the lab's stated precision (whole leaf-costs, 9): the synthesis reports 9, Eliott set lambda against that value, and the 95% interval 6 to 15 makes the 0.02 gap to the unrounded 8.978 meaningless, so 9 is the decision threshold and 8.978 is only reported (detail.lambda_star_unrounded). At rho other than 0.05 the result carries outside_fixture_range.
    A tie returns policy `reviewers.on_tie` (default 1). margin = lambda - lambda*; `inside_interval` tells whether lambda is inside the bootstrap interval,
    where the sign is not resolved."""
    rows = fixture()["breakeven"]["decisions"]["d6b"]
    mean = sum(r["value"] for r in rows["rows"]) / len(rows["rows"])
    lstar = float(round(mean))
    lam = pvalue(policy, "lambda")
    finite(lam, "policy lambda")
    rho = rho_of(policy)
    flags = [] if rho == 0.05 else ["rho=%g: the lambda* rows exist only at rho=0.05 (the lab calls it F-independent, with no rho=0.10 row); outside_fixture_range" % rho]
    lo = min(v[0] for v in rows["bootstrap95"].values())
    hi = max(v[1] for v in rows["bootstrap95"].values())
    if lam > lstar:
        n = 2
    elif lam < lstar:
        n = 1
    else:
        n = pvalue(policy, "reviewers.on_tie", 1)
    return result("two_reviewers" if n == 2 else "one_reviewer", lstar, lam - lstar, [BE_SRC], reviewers=n, tie=lam == lstar, lambda_star_unrounded=mean,
                  interval95=[lo, hi], inside_interval=lo <= lam <= hi, rho_rows=[0.05], flags=flags)


QUESTIONS = {
    "lead_continuity": lead,
    "subagent_continuity": subagent,
    "scout": scout,
    "turn_limit": turn_limit,
    "child_type": child_type,
    "compaction_threshold": compaction_threshold_row,
    "wakeup_batching": wakeup_batching,
    "foreground_background": foreground_background,
    "merge_k": merge_k,
    "handback_cap": handback_cap,
    "second_reviewer": second_reviewer,
}
SYNTHESIS_ROW = {"lead_continuity": 1, "subagent_continuity": 2, "scout": 3, "turn_limit": 4, "child_type": 5, "compaction_threshold": 6,
                 "wakeup_batching": 7, "foreground_background": 8, "merge_k": 9, "handback_cap": 10, "second_reviewer": 11}


def decide(question, policy):
    """The decision for `question` under `policy`. An unknown question is an error."""
    q = {"name": question} if isinstance(question, str) else dict(question)
    name = q.get("name")
    if name not in QUESTIONS:
        raise ValueError("unknown question %r; known: %s" % (name, ", ".join(sorted(QUESTIONS))))
    out = QUESTIONS[name](q, policy)
    out["question"] = name
    return out
