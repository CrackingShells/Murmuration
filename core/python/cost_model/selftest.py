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
