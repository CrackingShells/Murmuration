"""Self-test of the cost-model port against the lab's recorded outputs.  python3 -I core/python/cost_model/selftest.py

Every check compares the port with a fixture recorded from the lab's own scripts (see scripts/cost_model_fixtures/build.py), never with itself.
Exit 0 when all pass.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.dont_write_bytecode = True
import cost_model as cm  # noqa: E402
from cost_model import closed_forms as cf, decide as dc, predict as pr  # noqa: E402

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

FIXTURE_PROFILE = {   # a profile of this test's own: the policy of the research plugin, whatever plugin this file is vendored into
    "name": "fixture", "prefix": "fixture:", "marker": "__m__", "store": "__m__", "scratch": "__s__", "resume_brief": "none",
    "roles": {"w": {"budget_usd": 1.0, "time_min": 1.0, "model": "sonnet", "handback_check": "none"}},
    "other_role": {"budget_usd": 1.0, "time_min": 1.0, "source": "fixture"},
    "policy": {
        "lambda": {"value": 9, "source": "fixture"},
        "restart_overhead_K": {"low": 3, "high": 20, "source": "fixture"},
        "compaction_floor": {"value": {"main": 120000, "subagent": 77000}, "source": "fixture"},
        "price_ratios": {"value": {"rho": 0.05, "alpha": 1.25}, "source": "fixture"},
        "lead.continuity": {"value": "compact", "source": "fixture"},
        "worker.turn_limit": {"value": 150, "source": "fixture"},
        "cost_model": {"value": "cache_rule_v0", "source": "fixture"},
        "calibrated_as": {"value": {"implementer": {"value": "general-purpose", "basis": "measured", "source": "fixture"}, "reviewer": {"value": "spec-verifier", "basis": "measured", "source": "fixture"},
                                    "scout": {"value": "Plan", "basis": "unmeasured", "source": "fixture"}}, "source": "fixture"},
    },
}


def plugin_root():
    """A temporary plugin folder holding FIXTURE_PROFILE (removed at exit): the selftest never reads the profile of the plugin it sits in."""
    if "root" not in FIXTURE_PROFILE_DIR:
        import atexit
        import shutil
        import tempfile
        folder = tempfile.mkdtemp(prefix="cost-model-profile-")
        atexit.register(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "profile.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(FIXTURE_PROFILE, fh)
        FIXTURE_PROFILE_DIR["root"] = folder
    return FIXTURE_PROFILE_DIR["root"]


FIXTURE_PROFILE_DIR = {}


def merged_policy(**over):
    """The fixture profile's policy (core/python/profile.py), with `over` entries replaced by {value, source}."""
    import profile as profmod   # core/python/profile.py: sys.path[0] is core/python, ahead of the stdlib module of the same name
    prof, _ = profmod.load_profile(plugin_root())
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
    T* at the lab's recorded inputs lies in the lab's stated 256-281k; the child-type penalty has the sign of the replay residue."""
    n, c0, d = 30, 50000.0, 2000.0
    calls = [dict(t=10.0 * i, y=0.0, e=(c0 if i == 0 else d), cin=None, is_comp=False) for i in range(n)]
    fl = cm.replay_session(calls, 3600.0, 0.0)
    warm = sum(c.r for c in fl.calls[1:])
    close(cf.warm_reads_exact(n - 1, c0, d), warm, "warm_reads_exact")
    assert abs(cf.warm_reads(n - 1, c0, d) - warm) <= d * (n - 1) / 2 + c0 * 0, "continuum form further than delta*N/2 from the replay"
    ex = cm.replay_session([dict(t=0, y=0, e=60000.0), dict(t=7200, y=0, e=500.0)], 3600.0, 36000.0).calls[1]
    close(ex.w, cf.expiry_rewrite(ex.C, 36000.0), "expiry rewrite")
    T = cf.compaction_threshold(**{"F": 122000, "delta": 2400, "rho": 0.05, "alpha": 1.25, "o": 5, "S": 5700, "q": 17000})
    within(T / 1000, 256, 281.5, "T* (recorded findings: 256-281k)")
    assert cf.child_type_first_context_penalty(62464, 36481, 0.05, 1.25) > 0
    assert cf.interp(5, [0, 10], [0, 100]) == (50.0, False) and cf.interp(11, [0, 10], [0, 100]) == (100, True)


def at_rho(row_check):
    for rho, label in ((0.05, "rho=0.05"), (0.10, "rho=0.10")):
        row_check(with_rho(rho), rho, label)


@check
def rows_1_2_restart_vs_compaction():
    """Row 1: K* = 37 (campaign_software lead) and 32 (campaign_research lead) calls at rho 0.05, restart over the bracket's top (20). Row 2: about 22 for subagents.
    At rho 0.10 the lab's CSV gives 33.5, 28.8 and 20.0-20.1."""
    def chk(pol, rho, lab):
        lead_c = dc.decide({"name": "lead_continuity", "corpus": "campaign_software"}, pol)
        lead_m = dc.decide({"name": "lead_continuity", "corpus": "campaign_research"}, pol)
        sub = dc.decide("subagent_continuity", pol)
        near(lead_c["break_even"], 37 if rho == 0.05 else 33.5, 0.5, "row 1 campaign_software K* " + lab)
        near(lead_m["break_even"], 32 if rho == 0.05 else 28.8, 0.5, "row 1 campaign_research K* " + lab)
        near(sub["break_even"], 22 if rho == 0.05 else 20.1, 1.0 if rho == 0.05 else 0.5, "row 2 K* " + lab)
        assert lead_c["choice"] == lead_m["choice"] == "restart" and lead_c["margin"] > 0 and lead_m["margin"] > 0
        assert sub["choice"] == "restart" and sub["detail"]["thin"], "row 2 'margin thin' at " + lab
        assert lead_c["sources"][0]["claim"] == "breakeven_simulation"
    at_rho(chk)
    pol = merged_policy()
    pol["restart_overhead_K"] = {"low": 40, "high": 60, "source": "selftest"}
    assert dc.decide("lead_continuity", pol)["choice"] == "compaction"


def kbracket(low, high):
    return {"low": low, "high": high, "source": "selftest"}


@check
def rows_3_4_scout_and_turn_limit():
    """Row 3: scout break-even 0.40 +- 0.05 of implementer calls; with no measured cut the answer is no_scout. Row 4: a 20-call limit never pays,
    a 40-call limit pays only below K* = 7.3 at rho 0.05 (the lab reads it 'roughly 6 to 7', a coarser grid gave 6.3); the bracket's top is 20, so no limit."""
    def chk(pol, rho, lab):
        s = dc.decide({"name": "scout", "corpus": "campaign_software"}, pol)
        near(s["break_even"], 0.40, 0.05, "row 3 scout " + lab)
        assert s["choice"] == "no_scout" and not s["detail"]["cut_measured"]
        pol40 = {**pol, "worker.turn_limit": {"value": 40, "source": "selftest"}}
        pol20 = {**pol, "worker.turn_limit": {"value": 20, "source": "selftest"}}
        t40, t20 = dc.decide({"name": "turn_limit", "corpus": "campaign_software"}, pol40), dc.decide({"name": "turn_limit", "corpus": "campaign_software"}, pol20)
        within(t40["break_even"], 6.3 - 0.05, 7.3 + 0.05, "row 4 K* at N=40 " + lab) if rho == 0.05 else near(t40["break_even"], 8.25, 0.05, "row 4 K* (CSV) " + lab)
        assert t40["choice"] == "none" and t20["choice"] == "none"
        assert t20["break_even"] < 3, "N=20 pays only below K=3 at F=120.6k (the bracket's bottom)"
        if rho == 0.05:
            assert t20["break_even"] == 0.0, "N=20 is dearer at every K at rho 0.05 (the lab has no root); the port must not borrow the rho=0.10 root"
    at_rho(chk)


@check
def each_parameter_moves_its_row():
    """Rows 1-4 and 11: moving the parameter the synthesis row says 'flips if' across the break-even flips the choice, in both directions."""
    base = merged_policy()
    for name, corpus in (("lead_continuity", "campaign_software"), ("lead_continuity", "campaign_research"), ("subagent_continuity", None)):
        q = {"name": name, **({"corpus": corpus} if corpus else {})}
        ks = dc.decide(q, base)["break_even"]
        below = dc.decide(q, {**base, "restart_overhead_K": kbracket(1, ks - 0.5)})
        above = dc.decide(q, {**base, "restart_overhead_K": kbracket(ks + 0.5, ks + 5)})
        straddle = dc.decide(q, {**base, "restart_overhead_K": kbracket(1, ks + 5)})
        assert below["choice"] == "restart" and above["choice"] == "compaction", "%s: K does not move the choice" % name
        assert straddle["choice"] == "compaction" and straddle["detail"]["straddles"], "%s: the conservative call uses K high" % name
        assert straddle["detail"]["choice_at_low"] == "restart" and straddle["detail"]["choice_at_high"] == "compaction"
    xs = dc.decide({"name": "scout", "corpus": "campaign_software"}, base)["break_even"]
    assert dc.decide({"name": "scout", "corpus": "campaign_software", "cut": xs + 0.01}, base)["choice"] == "scout"
    assert dc.decide({"name": "scout", "corpus": "campaign_software", "cut": xs - 0.01}, base)["choice"] == "no_scout"
    q4 = {"name": "turn_limit", "corpus": "campaign_software"}
    pol = {**base, "worker.turn_limit": {"value": 40, "source": "selftest"}}
    k4 = dc.decide(q4, pol)["break_even"]
    assert dc.decide(q4, {**pol, "restart_overhead_K": kbracket(1, k4 - 0.5)})["choice"] == "limit"
    assert dc.decide(q4, {**pol, "restart_overhead_K": kbracket(k4 + 0.5, k4 + 3)})["choice"] == "none"
    off = dc.decide(q4, {**pol, "restart_overhead_K": kbracket(1, k4 - 0.5), "worker.turn_limit": {"value": None, "source": "selftest"}})
    assert off["choice"] == "none" and off["break_even"] is not None and not off["detail"]["limit_set"] and off["detail"]["would_pay"]
    dflt = dc.decide(q4, base)   # the profile's limit (150) lies beyond the fixture's N=20/40: K* held at the nearest, and flagged
    assert dflt["detail"]["N"] == 150 and dflt["detail"]["outside_fixture_range"]
    lam = lambda v, **kw: dc.decide("second_reviewer", {**base, "lambda": {"value": v, "source": "selftest"}, **{k.replace("__", "."): {"value": x, "source": "selftest"} for k, x in kw.items()}})
    assert lam(10)["choice"] == "two_reviewers" and lam(8)["choice"] == "one_reviewer" and lam(9)["choice"] == "one_reviewer"
    assert lam(9, reviewers__on_tie=2)["choice"] == "two_reviewers"
    assert abs(lam(9)["detail"]["lambda_star_unrounded"] - 8.978) < 0.001 and lam(9)["break_even"] == 9.0 and "outside_fixture_range" not in lam(9)["detail"]
    assert "outside_fixture_range" in dc.decide("second_reviewer", {**with_rho(0.10), "lambda": {"value": 10, "source": "selftest"}})["detail"]


@check
def bad_inputs_raise():
    """NaN and infinite numbers (policy values, question arguments) and a K bracket with low above high are errors, not answers."""
    base = merged_policy()
    nan, inf = float("nan"), float("inf")
    cases = [("K nan", "lead_continuity", {**base, "restart_overhead_K": kbracket(3, nan)}),
             ("K inf", "lead_continuity", {**base, "restart_overhead_K": kbracket(3, inf)}),
             ("K low>high", "subagent_continuity", {**base, "restart_overhead_K": kbracket(20, 3)}),
             ("rho nan", "lead_continuity", merged_policy(price_ratios={"rho": nan, "alpha": 1.25})),
             ("lambda nan", "second_reviewer", {**base, "lambda": {"value": nan, "source": "selftest"}}),
             ("cut nan", {"name": "scout", "cut": nan}, base),
             ("F nan", {"name": "lead_continuity", "F": nan}, base),
             ("N inf", "turn_limit", {**base, "worker.turn_limit": {"value": inf, "source": "selftest"}})]
    for what, q, pol in cases:
        try:
            dc.decide(q, pol)
        except ValueError:
            continue
        raise AssertionError(what + " was accepted")


@check
def provider_table_holds_the_host_constants():
    """The cache lifetimes and the warm gap come from PROVIDERS, each with a source; the price vector selects the entry; an unknown host is an error."""
    a = cm.providers.PROVIDERS["anthropic"]
    assert (a["tau_main"]["value"], a["tau_sub"]["value"], a["warm_gap_s"]["value"]) == (3600.0, 300.0, 30.0) and all(v["source"] for v in a.values())
    assert cm.providers.provider_of({}) == "anthropic" and cm.providers.provider_of({"provider": "anthropic"}) == "anthropic"
    for call in (lambda: cm.providers.provider_of({"provider": "nowhere"}), lambda: cm.tau_of_tiers([None], True, "nowhere")):
        try:
            call()
        except ValueError:
            continue
        raise AssertionError("an unknown provider was accepted")
    saved = dict(cm.providers.PROVIDERS)
    try:   # a second host with other lifetimes moves the replay: the constants are not module literals
        cm.providers.PROVIDERS["testhost"] = {"tau_main": {"value": 10.0, "source": "selftest"}, "tau_sub": {"value": 10.0, "source": "selftest"}, "warm_gap_s": {"value": 5.0, "source": "selftest"}}
        assert cm.tau_of_tiers([None], True, "testhost") == [10.0]
        topo = {"sessions": [dict(role="spec-verifier", n=20)]}
        warm = pr.predict(topo, merged_policy(), PRICES).total["w"]
        other = pr.predict(topo, merged_policy(), {**PRICES, "provider": "testhost"}).total["w"]
        assert other == warm, "a 5 s gap is inside a 10 s lifetime, so the same flows"
        slow = pr.predict({"sessions": [dict(role="spec-verifier", n=20, gap_s=30)]}, merged_policy(), {**PRICES, "provider": "testhost"}).total["w"]
        assert slow > warm, "a 30 s gap outlives a 10 s lifetime: expiries rewrite the prefix"
    finally:
        cm.providers.PROVIDERS.clear()
        cm.providers.PROVIDERS.update(saved)


@check
def rows_5_to_8_ledger_replay():
    """Row 5: replay child-type residue +5.7% / +3.7%, simulator -1.3%, contested. Row 6: T=200k costs +0.85% / +1.3% over 218k, T=180k +3.6% / +4.5%,
    T=250k within noise. Row 7: per-level batching -0.54% (campaign_software). Row 8: foreground saves 0.5% / 1.8%. These come from the ledger replay and do not move with rho."""
    def chk(pol, rho, lab):
        c = dc.decide("child_type", pol)
        near(c["detail"]["replay_residue"]["campaign_software"], 0.057, 0.0005, "row 5 campaign_software")
        near(c["detail"]["replay_residue"]["campaign_research"], 0.037, 0.0005, "row 5 campaign_research")
        assert c["detail"]["simulator_text_only"] == -0.013 and c["detail"]["contested"] and c["choice"] == "subagent"
        for T, lab_c, lab_m in ((200000, 0.0085, 0.013), (180000, 0.036, 0.045)):
            r = dc.decide({"name": "compaction_threshold", "T": T}, pol)
            near(r["detail"]["extra_cost_vs_T218k"]["campaign_software"], lab_c, 0.0005, "row 6 campaign_software T=%d" % T)
            near(r["detail"]["extra_cost_vs_T218k"]["campaign_research"], lab_m, 0.0005, "row 6 campaign_research T=%d" % T)
            assert r["choice"] == "do_not_lower"
        r250 = dc.decide({"name": "compaction_threshold", "T": 250000}, pol)
        assert r250["choice"] == "keep" and all(abs(v) < 0.01 for v in r250["detail"]["extra_cost_vs_T218k"].values())
        within(r250["detail"]["closed_form_T_star"] / 1000, 256, 281.5, "row 6 closed-form T*")
        near(dc.decide("wakeup_batching", pol)["detail"]["R"]["campaign_software"]["R"], -0.0054, 0.00005, "row 7 campaign_software")
        fg = dc.decide("foreground_background", pol)["detail"]["R"]
        near(fg["campaign_software"]["R"], -0.005, 0.0005, "row 8 campaign_software")
        near(fg["campaign_research"]["R"], -0.018, 0.0005, "row 8 campaign_research")
        assert dc.decide("foreground_background", pol)["choice"] == "background"
    at_rho(chk)


@check
def rows_9_to_11_merge_cap_reviewer():
    """Row 9: merging k=2 pays above a 6% call saving, k=4 above 13%, 14-27% with review on (rho 0.10: 6.5%, 12.8% in the lab's CSV). Row 10: the cap pays below 5-8% added defects (the lab's
    own range 0.04-0.08). Row 11: lambda* about 9 with interval 6-15; a second reviewer only when lambda > lambda* strictly, ties go to on_tie (default 1)."""
    def chk(pol, rho, lab):
        k2 = dc.decide({"name": "merge_k", "k": 2, "corpus": "campaign_software"}, pol)["break_even"]
        k4 = dc.decide({"name": "merge_k", "k": 4, "corpus": "campaign_software"}, pol)["break_even"]
        near(k2, 0.06 if rho == 0.05 else 0.065, 0.0051 if rho == 0.05 else 0.0005, "row 9 k=2 " + lab)
        near(k4, 0.13 if rho == 0.05 else 0.128, 0.0051 if rho == 0.05 else 0.0005, "row 9 k=4 " + lab)
        low = dc.decide({"name": "merge_k", "k": 2, "review": True, "F": 28000}, pol)["break_even"]
        high = dc.decide({"name": "merge_k", "k": 2, "review": True, "corpus": "campaign_software"}, pol)["break_even"]
        within(low, 0.14, 0.175, "row 9 review F=28k " + lab)
        within(high, 0.265, 0.285, "row 9 review F=120.6k " + lab)
        for H in (1000, 1500):
            within(dc.decide({"name": "handback_cap", "H": H, "corpus": "campaign_software"}, pol)["break_even"], 0.03, 0.085, "row 10 H=%d %s" % (H, lab))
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


# ---- Step 3: predict --------------------------------------------------------------------------------------------------

PRICES = {"u": 4.0, "r": 0.20, "w5m": 5.0, "w1h": 8.0, "y": 20.0}   # USD per Mtok: the campaign_software Opus row of the recorded findings (input, read, write 5m, output), 1 h write at twice the input


def m6a_topology(fx):
    cols = fx["columns"]
    sessions = []
    for s in fx["sessions"]:
        calls = [dict(zip(cols, c)) for c in s["calls"]]
        sessions.append(dict(role=s["role"], calls=[dict(t=c["t_rel_s"], y=c["y"], e=c["e"], cin=c["cin"], is_comp=bool(c["is_comp"])) for c in calls]))
    return dict(sessions=sessions, p_sh=fx["p_sh_fit"])


@check
def predict_reproduces_the_m6a_scores():
    """predict() on the M6a topology (21 sequences) gives the flows behind the four testable pre-registered predictions: P1 warm mean m < 0.001,
    P2 first mean m in 0.10-0.35, P4 total r within 1% and w within 10%, P5 read share >= 0.90 and no 5 min tier in main sessions. P3 has n = 5 < 10: no test.
    Each is also compared with the value score_m6a.py measured (fixture)."""
    fx = fixture("m6a.json")
    pre = fx["preregistered"]
    topo = m6a_topology(fx)
    p = pr.predict(topo, merged_policy(), PRICES)
    assert p.model == "cache_rule_v0" and len(p.per_session) == 21 and p.interval is None
    truth = [[(c[5], c[6], c[7]) for c in s["calls"]] for s in fx["sessions"]]
    by, P, T = {}, [0.0] * 3, [0.0] * 3
    for sp, tr in zip(p.per_session, truth):
        for f, t in zip(sp.flows.calls, tr):
            s = cm.score_call(f, t)
            if s is None:
                continue
            by.setdefault(f.branch, []).append(s["m"])
            for j, v in enumerate((f.u, f.r, f.w)):
                P[j] += v
                T[j] += t[j]
    mean = {b: sum(v) / len(v) for b, v in by.items()}
    lab = fx["lab"]
    assert {b: len(v) for b, v in by.items()} == lab["n"], "branch counts differ from the lab's"
    assert min(len(by["expiry"]), len(by["compaction"])) < pre["P3_min_n"], "P3 would be testable; the lab scored it 'no test'"
    for b in by:
        close(mean[b], lab["mean_m"][b], "M6a mean m " + b, 1e-9)
    assert mean["warm"] < pre["P1"][1], "P1 miss: %r" % mean["warm"]
    assert pre["P2"][0] <= mean["first"] <= pre["P2"][1], "P2 miss: %r" % mean["first"]
    rerr, werr = P[1] / T[1] - 1, P[2] / T[2] - 1
    close(rerr, lab["total_r_error"], "M6a total r error", 1e-9)
    close(werr, lab["total_w_error"], "M6a total w error", 1e-9)
    assert pre["P4_r"][0] <= rerr <= pre["P4_r"][1] and pre["P4_w"][0] <= werr <= pre["P4_w"][1], "P4 miss: %r %r" % (rerr, werr)
    share = T[1] / sum(T)
    close(share, lab["read_share"], "M6a read share", 1e-9)
    assert share >= pre["P5a"][0], "P5a miss: %r" % share
    taus_main = {t for s in topo["sessions"] if s["role"] == "main" for t in cm.tau_of_tiers([None] * len(s["calls"]), True)}
    assert taus_main == {3600.0}, "a 5 min tier is assumed in a main session"   # P5b: the lab's tier file holds 639 main records, all 1 h
    assert fx["tier_records"]["main_5m"] == 0
    usd_true = sum(sum(c[5] * PRICES["u"] + c[6] * PRICES["r"] + c[7] * PRICES["w1h" if s["role"] == "main" else "w5m"] + c[1] * PRICES["y"] for c in s["calls"]) for s in fx["sessions"]) / 1e6
    close(p.total["usd"], usd_true, "M6a USD (port flows against the logged flows, priced the same)", 0.01)


@check
def predict_plans_a_topology_with_an_interval():
    """A planned topology: flows are non-negative, the interval brackets the point, more calls cost more, a long session compacts to the policy floor,
    a warm session with no growth cap follows the closed form, and an actual outside the interval is reported as outside."""
    pol = merged_policy()
    topo = {"sessions": [dict(role="main", n=60), dict(role="general-purpose"), dict(role="spec-verifier", n=20, brief_tokens=3000), dict(role="Plan")]}
    p = pr.predict(topo, pol, PRICES)
    lo, hi = p.interval
    assert lo <= p.total["usd"] <= hi and lo > 0
    for sp in p.per_session:
        assert sp.planned and sp.usd_low <= sp.usd <= sp.usd_high
        assert all(c.u >= 0 and c.r >= 0 and c.w >= 0 for c in sp.flows.calls)
    assert p.inside(p.total["usd"]) is True and p.inside(hi * 1.5) is False and p.inside(lo * 0.5) is False
    bigger = pr.predict({"sessions": [dict(role="general-purpose", n=80)]}, pol, PRICES).total["usd"]
    smaller = pr.predict({"sessions": [dict(role="general-purpose", n=40)]}, pol, PRICES).total["usd"]
    assert bigger > smaller
    # compaction: a long main session returns to the policy floor and never exceeds the realised threshold
    long_ = pr.predict({"sessions": [dict(role="main", n=400)]}, pol, PRICES).per_session[0].flows.calls
    floor = pol["compaction_floor"]["value"]["main"]
    comps = [c for c in long_ if c.branch == "compaction"]
    assert comps and all(c.C == floor for c in comps) and max(c.C for c in long_) < 218000 + 1
    # warm growth: with the cap out of reach the planned reads are the closed form's
    cal = pr.calibration()["roles"]["general-purpose"]
    n = 30
    f = pr.predict({"sessions": [dict(role="general-purpose", n=n)]}, pol, PRICES).per_session[0].flows
    C0, d = cal["P0"]["median"], cal["delta"]["mean"]
    first_r = min(cal["p_sh_fit"], C0)
    close(f.r, first_r + cf.warm_reads_exact(n - 1, C0, d), "planned reads vs the closed form", 1e-9)


@check
def predict_selects_the_model_from_the_policy():
    """policy.cost_model picks the implementation through REGISTRY; an unknown name, an unknown role and missing prices are errors."""
    assert set(pr.REGISTRY) == {"cache_rule_v0"}
    topo = {"sessions": [dict(role="spec-verifier")]}
    bad = merged_policy(cost_model="phase_z")
    for call, what in ((lambda: pr.predict(topo, bad, PRICES), "unknown cost_model"), (lambda: pr.predict({"sessions": [dict(role="cook")]}, merged_policy(), PRICES), "unknown role"),
                       (lambda: pr.predict(topo, merged_policy(), {"u": 1}), "missing prices"), (lambda: pr.predict({"sessions": [dict(role="main")]}, merged_policy(), PRICES), "main without n")):
        try:
            call()
        except ValueError:
            continue
        raise AssertionError(what + " was accepted")
    assert pr.predict(topo, merged_policy(), PRICES).model == "cache_rule_v0"


@check
def plugin_roles_predict_through_the_calibrated_as_policy():
    """A plugin role is predicted as the calibration role the policy maps it to, labelled measured or unmeasured; exact names work as before; an unmapped role errors and names the key to set."""
    pol = merged_policy()
    as_gp = pr.predict({"sessions": [dict(role="general-purpose", n=20)]}, pol, PRICES).per_session[0]
    impl = pr.predict({"sessions": [dict(role="implementer", n=20)]}, pol, PRICES).per_session[0]
    assert impl.usd == as_gp.usd and impl.usd_low == as_gp.usd_low and impl.role == "implementer" and (impl.calibrated_as, impl.basis) == ("general-purpose", "measured") and impl.source == "fixture"
    assert (as_gp.calibrated_as, as_gp.basis) == ("general-purpose", "measured"), "an exact name is its own calibration"
    scout = pr.predict({"sessions": [dict(role="scout", n=10)]}, pol, PRICES).per_session[0]
    assert (scout.calibrated_as, scout.basis) == ("Plan", "unmeasured")
    own = pr.predict({"sessions": [dict(role="cook", n=10, calibrated_as="Plan")]}, pol, PRICES).per_session[0]
    assert own.usd == scout.usd and (own.calibrated_as, own.basis) == ("Plan", "unmeasured"), "a session may say what it is calibrated as"
    for topo, want in (({"sessions": [dict(role="cook", n=3)]}, "calibrated_as"), ({"sessions": [dict(role="cook", n=3, calibrated_as="nobody")]}, "not a calibration role")):
        try:
            pr.predict(topo, pol, PRICES)
        except ValueError as e:
            assert want in str(e) and ("'cook'" in str(e)), str(e)
            continue
        raise AssertionError("accepted: %s" % topo)
    bad = dict(pol, calibrated_as={"value": {"implementer": {"value": "gp", "basis": "measured", "source": "x"}}, "source": "x"})
    try:
        pr.predict({"sessions": [dict(role="implementer", n=3)]}, bad, PRICES)
        raise AssertionError("a mapping to a non-calibration role was accepted")
    except ValueError as e:
        assert "not a calibration role" in str(e)
    remapped = dict(pol, calibrated_as={"value": dict(pol["calibrated_as"]["value"], implementer={"value": "Plan", "basis": "unmeasured", "source": "x"}), "source": "x"})
    assert pr.predict({"sessions": [dict(role="implementer", n=20)]}, remapped, PRICES).per_session[0].usd == pr.predict({"sessions": [dict(role="Plan", n=20)]}, pol, PRICES).per_session[0].usd


def main():
    failed = 0
    for fn in CHECKS:
        try:
            fn()
            print("PASS %s" % fn.__name__)
        except Exception as e:   # a failed check is reported, the rest still run
            failed += 1
            print("FAIL %s: %s" % (fn.__name__, e))
    print("largest relative difference from the reference numbers: %.3g (%s)" % (MAX_DIFF["value"], MAX_DIFF["where"] or "exact on every compared number"))
    print("%d/%d checks passed" % (len(CHECKS) - failed, len(CHECKS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
