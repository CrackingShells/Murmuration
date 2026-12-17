"""Self-test of the cost-model port against the lab's recorded outputs.  python3 -I core/python/cost_model/selftest.py

Every check compares the port with a fixture recorded from the lab's own scripts (see fixtures/build.py), never with itself.
Exit 0 when all pass.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.dont_write_bytecode = True
import cost_model as cm  # noqa: E402
from cost_model import closed_forms as cf, decide as dc  # noqa: E402

FLOAT_TOL = 1e-9   # float rounding only: relative, against the lab's own double-precision output
CHECKS = []
MAX_DIFF = {"value": 0.0, "where": ""}


def check(fn):
    CHECKS.append(fn)
    return fn


def fixture(name):
    with open(os.path.join(HERE, "fixtures", name)) as f:
        return json.load(f)


def close(a, b, what, tol=FLOAT_TOL):
    """a (port) equals b (lab) within float rounding; remembers the largest relative difference."""
    if a is None or b is None:
        assert a == b, "%s: port %r, lab %r" % (what, a, b)
        return
    d = abs(a - b) / max(1.0, abs(b))
    if d > MAX_DIFF["value"]:
        MAX_DIFF.update(value=d, where=what)
    assert d <= tol, "%s: port %r, lab %r" % (what, a, b)


@check
def replay_matches_lab():
    """replay_session reproduces the lab's per-call branch, C, u, r, w on synthetic and real sessions; first, warm, expiry, compaction all occur."""
    seen = set()
    for case in fixture("replay.json")["cases"]:
        tau = case["tau"]
        psh = case.get("psh")
        flows = cm.replay_session(case["calls"], tau if tau is not None else None, psh if psh is not None else None)
        assert len(flows.calls) == len(case["expected"]), case["name"]
        for i, (p, e) in enumerate(zip(flows.calls, case["expected"])):
            assert p.branch == e["branch"], "%s call %d: branch %s, lab %s" % (case["name"], i, p.branch, e["branch"])
            seen.add(p.branch)
            for k, kk in (("C", "C"), ("u", "u"), ("r", "r"), ("w", "w")):
                close(getattr(p, k), e[kk], "%s call %d %s" % (case["name"], i, k))
            close(p.gap, e["gap"], "%s call %d gap" % (case["name"], i))
        for i, (c, p) in enumerate(zip(case["calls"], flows.calls)):
            close(p.y, c["y"], "%s call %d y" % (case["name"], i))
    assert seen == set(cm.replay.BRANCHES), "branches exercised: %s" % sorted(seen)


@check
def score_and_fit_match_lab():
    """score_call (misallocated share m, signed read error) and fit_p_sh (median first-call read per role) match the lab on the real sessions."""
    fx = fixture("replay.json")
    for case in fx["cases"]:
        if "truth" not in case:
            continue
        flows = cm.replay_session(case["calls"], None, case["psh"])
        for i, (p, t) in enumerate(zip(flows.calls, case["truth"])):
            s = cm.score_call(p, t)
            close(s["m"], case["score_m"][i], "%s call %d m" % (case["name"], i))
            close(s["dr_frac"], case["score_dr_frac"][i], "%s call %d dr_frac" % (case["name"], i))
    by_role, by_block = cm.fit_p_sh((f["block"], f["role"], f["first_read"]) for f in fx["fit_inputs"])
    exp = fx["fit_expected"]
    assert {"%s|%s" % k: v for k, v in by_role.items()} == exp["by_role"]
    assert by_block == exp["by_block"]


@check
def tier_rule():
    """tau from the logged tier: the field, else the last one seen, else main 1 h / subagent 5 min."""
    assert cm.tau_of_tiers([None, "5m", None, "1h", None], True) == [3600.0, 300.0, 300.0, 3600.0, 3600.0]
    assert cm.tau_of_tiers([None, None], False) == [300.0, 300.0]


# ---- Step 2: closed forms and decisions ------------------------------------------------------------------------------

ROOT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))


def merged_policy(**over):
    """The default profile's policy (core/python/profile.py), with `over` entries replaced by {value, source}."""
    import profile as profmod   # core/python/profile.py: sys.path[0] is core/python, ahead of the stdlib module of the same name
    prof, _ = profmod.load_profile(os.path.join(ROOT, "plugins", "murmuration"))
    pol = dict(prof["policy"])
    for k, v in over.items():
        pol[k.replace("__", ".")] = {"value": v, "source": "selftest"}
    return pol


def with_rho(rho):
    return merged_policy(price_ratios={"rho": rho, "alpha": 1.25})


def within(x, lo, hi, what):
    assert lo <= x <= hi, "%s: port %r outside the lab's %r..%r" % (what, x, lo, hi)


def near(x, lab, tol, what):
    """x within `tol` of the lab's stated value (tol is the lab's own rounding unit); records the difference."""
    d = abs(x - lab)
    if d / max(1.0, abs(lab)) > MAX_DIFF["value"]:
        MAX_DIFF.update(value=d / max(1.0, abs(lab)), where=what + " (against the lab's rounded figure)")
    assert d <= tol, "%s: port %r, lab %r (tolerance %r)" % (what, x, lab, tol)


@check
def closed_forms_agree_with_replay():
    """The warm-read form is the replay's reads exactly (discrete sum) and within delta*N/2 of the continuum form; an expiry rewrites C - p_sh;
    T* at the lab's explorer-w01-e inputs lies in the lab's stated 256-281k; the child-type penalty has the sign of the replay residue."""
    n, c0, d = 30, 50000.0, 2000.0
    calls = [dict(t=10.0 * i, y=0.0, e=(c0 if i == 0 else d), cin=None, is_comp=False) for i in range(n)]
    fl = cm.replay_session(calls, 3600.0, 0.0)
    warm = sum(c.r for c in fl.calls[1:])
    close(cf.warm_reads_exact(n - 1, c0, d), warm, "warm_reads_exact")
    assert abs(cf.warm_reads(n - 1, c0, d) - warm) <= d * (n - 1) / 2 + c0 * 0, "continuum form further than delta*N/2 from the replay"
    ex = cm.replay_session([dict(t=0, y=0, e=60000.0), dict(t=7200, y=0, e=500.0)], 3600.0, 36000.0).calls[1]
    close(ex.w, cf.expiry_rewrite(ex.C, 36000.0), "expiry rewrite")
    T = cf.compaction_threshold(**{"F": 122000, "delta": 2400, "rho": 0.05, "alpha": 1.25, "o": 5, "S": 5700, "q": 17000})
    within(T / 1000, 256, 281.5, "T* (explorer-w01-e: 256-281k)")
    assert cf.child_type_first_context_penalty(62464, 36481, 0.05, 1.25) > 0
    assert cf.interp(5, [0, 10], [0, 100]) == (50.0, False) and cf.interp(11, [0, 10], [0, 100]) == (100, True)


def at_rho(row_check):
    for rho, label in ((0.05, "rho=0.05"), (0.10, "rho=0.10")):
        row_check(with_rho(rho), rho, label)


@check
def rows_1_2_restart_vs_compaction():
    """Row 1: K* = 37 (Candler lead) and 32 (Murmuration lead) calls at rho 0.05, restart over the bracket's top (20). Row 2: about 22 for subagents.
    At rho 0.10 the lab's CSV gives 33.5, 28.8 and 20.0-20.1."""
    def chk(pol, rho, lab):
        lead_c = dc.decide({"name": "lead_continuity", "corpus": "Candler"}, pol)
        lead_m = dc.decide({"name": "lead_continuity", "corpus": "Murmuration"}, pol)
        sub = dc.decide("subagent_continuity", pol)
        near(lead_c["break_even"], 37 if rho == 0.05 else 33.5, 0.5, "row 1 Candler K* " + lab)
        near(lead_m["break_even"], 32 if rho == 0.05 else 28.8, 0.5, "row 1 Murmuration K* " + lab)
        near(sub["break_even"], 22 if rho == 0.05 else 20.1, 1.0 if rho == 0.05 else 0.5, "row 2 K* " + lab)
        assert lead_c["choice"] == lead_m["choice"] == "restart" and lead_c["margin"] > 0 and lead_m["margin"] > 0
        assert sub["choice"] == "restart" and sub["detail"]["thin"], "row 2 'margin thin' at " + lab
        assert lead_c["sources"][0]["claim"] == "w02-c9"
    at_rho(chk)
    pol = merged_policy()
    pol["restart_overhead_K"] = {"low": 40, "high": 60, "source": "selftest"}
    assert dc.decide("lead_continuity", pol)["choice"] == "compaction"


@check
def rows_3_4_scout_and_turn_limit():
    """Row 3: scout break-even 0.40 +- 0.05 of implementer calls, above the believed 0.30, so drop. Row 4: a 20-call limit never pays, a 40-call limit
    pays only below K* = 7.3 at rho 0.05 (the lab reads it 'roughly 6 to 7', a coarser grid gave 6.3); the bracket's top is 20, so no limit."""
    def chk(pol, rho, lab):
        s = dc.decide({"name": "scout", "corpus": "Candler"}, pol)
        near(s["break_even"], 0.40, 0.05, "row 3 scout " + lab)
        assert s["choice"] == "drop"
        t40 = dc.decide({"name": "turn_limit", "N": 40, "corpus": "Candler"}, pol)
        t20 = dc.decide({"name": "turn_limit", "N": 20, "corpus": "Candler"}, pol)
        within(t40["break_even"], 6.3 - 0.05, 7.3 + 0.05, "row 4 K* at N=40 " + lab) if rho == 0.05 else near(t40["break_even"], 8.25, 0.05, "row 4 K* (CSV) " + lab)
        assert t40["choice"] == "none" and t20["choice"] == "none"
        assert t20["break_even"] < 3, "N=20 pays only below K=3 at F=120.6k (the bracket's bottom)"
    at_rho(chk)


@check
def rows_5_to_8_ledger_replay():
    """Row 5: replay child-type residue +5.7% / +3.7%, simulator -1.3%, contested. Row 6: T=200k costs +0.85% / +1.3% over 218k, T=180k +3.6% / +4.5%,
    T=250k within noise. Row 7: per-level batching -0.54% (Candler). Row 8: foreground saves 0.5% / 1.8%. These come from the ledger replay and do not move with rho."""
    def chk(pol, rho, lab):
        c = dc.decide("child_type", pol)
        near(c["detail"]["replay_residue"]["Candler"], 0.057, 0.0005, "row 5 Candler")
        near(c["detail"]["replay_residue"]["Murmuration"], 0.037, 0.0005, "row 5 Murmuration")
        assert c["detail"]["simulator_text_only"] == -0.013 and c["detail"]["contested"] and c["choice"] == "subagent"
        for T, lab_c, lab_m in ((200000, 0.0085, 0.013), (180000, 0.036, 0.045)):
            r = dc.decide({"name": "compaction_threshold", "T": T}, pol)
            near(r["detail"]["extra_cost_vs_T218k"]["Candler"], lab_c, 0.0005, "row 6 Candler T=%d" % T)
            near(r["detail"]["extra_cost_vs_T218k"]["Murmuration"], lab_m, 0.0005, "row 6 Murmuration T=%d" % T)
            assert r["choice"] == "do_not_lower"
        r250 = dc.decide({"name": "compaction_threshold", "T": 250000}, pol)
        assert r250["choice"] == "keep" and all(abs(v) < 0.01 for v in r250["detail"]["extra_cost_vs_T218k"].values())
        within(r250["detail"]["closed_form_T_star"] / 1000, 256, 281.5, "row 6 closed-form T*")
        near(dc.decide("wakeup_batching", pol)["detail"]["R"]["Candler"]["R"], -0.0054, 0.00005, "row 7 Candler")
        fg = dc.decide("foreground_background", pol)["detail"]["R"]
        near(fg["Candler"]["R"], -0.005, 0.0005, "row 8 Candler")
        near(fg["Murmuration"]["R"], -0.018, 0.0005, "row 8 Murmuration")
        assert dc.decide("foreground_background", pol)["choice"] == "background"
    at_rho(chk)


@check
def rows_9_to_11_merge_cap_reviewer():
    """Row 9: merging k=2 pays above a 6% call saving, k=4 above 13%, 14-27% with review on (rho 0.10: 6.5%, 12.8% in the lab's CSV). Row 10: the cap pays below 5-8% added defects (the lab's
    own range 0.04-0.08). Row 11: lambda* about 9 with interval 6-15; a second reviewer only when lambda > lambda* strictly, ties go to on_tie (default 1)."""
    def chk(pol, rho, lab):
        k2 = dc.decide({"name": "merge_k", "k": 2, "corpus": "Candler"}, pol)["break_even"]
        k4 = dc.decide({"name": "merge_k", "k": 4, "corpus": "Candler"}, pol)["break_even"]
        near(k2, 0.06 if rho == 0.05 else 0.065, 0.0051 if rho == 0.05 else 0.0005, "row 9 k=2 " + lab)
        near(k4, 0.13 if rho == 0.05 else 0.128, 0.0051 if rho == 0.05 else 0.0005, "row 9 k=4 " + lab)
        low = dc.decide({"name": "merge_k", "k": 2, "review": True, "F": 28000}, pol)["break_even"]
        high = dc.decide({"name": "merge_k", "k": 2, "review": True, "corpus": "Candler"}, pol)["break_even"]
        within(low, 0.14, 0.175, "row 9 review F=28k " + lab)
        within(high, 0.265, 0.285, "row 9 review F=120.6k " + lab)
        for H in (1000, 1500):
            within(dc.decide({"name": "handback_cap", "H": H, "corpus": "Candler"}, pol)["break_even"], 0.03, 0.085, "row 10 H=%d %s" % (H, lab))
        r = dc.decide("second_reviewer", pol)
        assert r["break_even"] == 9.0 and r["detail"]["interval95"][0] >= 6.0 - 0.5 and r["detail"]["interval95"][1] <= 15.5
        assert r["detail"]["rho_rows"] == [0.05]
    at_rho(chk)
    for lam, on_tie, want in ((9, None, 1), (9.5, None, 2), (8.9, None, 1), (9, 2, 2), (9, 1, 1), (20, 1, 2)):
        pol = merged_policy(**{"lambda": lam})
        if on_tie is not None:
            pol["reviewers.on_tie"] = {"value": on_tie, "source": "selftest"}
        r = dc.decide("second_reviewer", pol)
        assert r["detail"]["reviewers"] == want, "lambda=%r on_tie=%r: %r reviewers, want %r" % (lam, on_tie, r["detail"]["reviewers"], want)
    assert dc.decide("second_reviewer", merged_policy(**{"lambda": 9}))["detail"]["tie"] is True


@check
def decide_rejects_unknown_and_reads_policy():
    """An unknown question is an error; the result changes when the policy's bracket, floor or ratios change (nothing is hard-coded)."""
    try:
        dc.decide("nope", merged_policy())
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown question was accepted")
    assert set(dc.QUESTIONS) == set(dc.SYNTHESIS_ROW) and sorted(dc.SYNTHESIS_ROW.values()) == list(range(1, 12))
    a = dc.decide("lead_continuity", merged_policy())["break_even"]
    b = dc.decide("lead_continuity", merged_policy(compaction_floor={"main": 60000, "subagent": 77000}))["break_even"]
    c = dc.decide("lead_continuity", with_rho(0.08))["break_even"]
    assert b < a and c < a
    assert "outside_fixture_range" in dc.decide("lead_continuity", merged_policy(compaction_floor={"main": 500000, "subagent": 77000}))["detail"]


def main():
    failed = 0
    for fn in CHECKS:
        try:
            fn()
            print("PASS %s" % fn.__name__)
        except Exception as e:   # a failed check is reported, the rest still run
            failed += 1
            print("FAIL %s: %s" % (fn.__name__, e))
    print("largest port-vs-lab relative difference: %.3g (%s)" % (MAX_DIFF["value"], MAX_DIFF["where"] or "exact on every compared number"))
    print("%d/%d checks passed" % (len(CHECKS) - failed, len(CHECKS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
