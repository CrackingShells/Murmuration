"""Regenerate the cost-model fixtures from the closed Phase A lab (read-only; no Wolfram).

    python3 -I -B core/python/cost_model/fixtures/build.py LAB_ROOT SCRATCH_DIR [replay|simulator|calibration|m6a ...]

LAB_ROOT is agent-cost-theory at commit 691002c. Nothing is written there: the lab's replay scripts are imported with
bytecode off and run on a copy of a few ledger rows under SCRATCH_DIR. The outputs land beside this file.
"""
import csv, json, os, statistics, sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
LAB = SCR = None
R = RR = None
REAL = [("Candler", "68a13898", "a5a851d392"), ("Candler", "eaf7417c", "a825c2af3a")]   # (corpus, session prefix, agent prefix)


def dump(name, obj):
    with open(os.path.join(HERE, name), "w") as f:
        json.dump(obj, f, separators=(",", ":"), sort_keys=True)
        f.write("\n")


def lab_modules():
    global R, RR
    sys.path.insert(0, os.path.join(LAB, "__instrumenta__"))
    import replay as R_, replay_refined as RR_
    R, RR = R_, RR_


def synthetic():
    """Two invented sessions: S1 on a fixed tau and p_sh, S2 with a tau and p_sh per call. Together they hit first, warm, expiry and compaction."""
    gaps = [0, 20, 15, 30, 25, 4000, 10, 12, 20, 9, 30, 45, 20, 5000, 7, 20, 3500, 15]
    comp_at = {9}
    s1, t = [], 1_700_000_000.0
    for i, g in enumerate(gaps):
        t += g
        c = dict(t=t, y=300.0 + 40 * i, e=(20000.0 if i == 0 else 1500.0 + 100 * i), cin=None, is_comp=False)
        if i in comp_at:
            c.update(is_comp=True, cin=118000.0, e=0.0)
        s1.append(c)
    s2, t = [], 1_700_100_000.0
    for i, g in enumerate([0, 5, 250, 310, 20, 600, 40, 3700, 30, 20]):
        t += g
        s2.append(dict(t=t, y=250.0 + 10 * i, e=(12000.0 if i == 0 else 900.0 + 50 * i), cin=None, is_comp=(i == 5),
                       tau=(3600.0 if i < 5 else 300.0), psh=(20000.0 if i % 2 == 0 else 15000.0)))
        if i == 5:
            s2[-1].update(cin=40000.0, e=0.0)
    return [dict(name="synthetic_main_fixed", tau=3600.0, psh=46000.0, calls=s1), dict(name="synthetic_per_call", tau=None, psh=None, calls=s2)]


def run_lab_predict(seq, tau, psh):
    tf = tau if tau is not None else (lambda x: x["tau"])
    pf = psh if psh is not None else (lambda x: x["psh"])
    out = R.predict([dict(c) for c in seq], tf, pf)
    return [dict(branch=p["branch"], C=p["C_hat"], u=p["u_hat"], r=p["r_hat"], w=p["w_hat"], gap=p["gap"]) for p in out]


def real_ledger_dir():
    """Copy the two chosen sequences' rows of the lab's wave-01 ledger to SCR/mini/calls.csv, with an empty tier file (tau = main 1 h, subagent 5 min)."""
    src = os.path.join(LAB, "__reports__/wave-01/explorer-w01-a/calls.csv")
    rd = csv.DictReader(open(src))
    rows = [c for c in rd if any(c["corpus"] == a and c["session"].startswith(b) and c["agent"].startswith(d) for a, b, d in REAL)]
    d = os.path.join(SCR, "mini")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "calls.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, rd.fieldnames)
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(SCR, "tier_empty.csv"), "w") as f:
        f.write("session,agent,ts,tier\n")
    return d, os.path.join(SCR, "tier_empty.csv")


def build_replay():
    cases = []
    for s in synthetic():
        s["expected"] = run_lab_predict(s["calls"], s["tau"], s["psh"])
        cases.append(s)
    d, tier = real_ledger_dir()
    seqs, _ = RR.load([d], tier)
    fp, fb, cnt = RR.fit(seqs)
    rows = RR.score_set(seqs, fp, fb)
    per = {}
    for r in rows:
        per.setdefault(r["key"], []).append(r)
    real = []
    for i, s in enumerate(sorted(seqs, key=lambda s: len(s["inp"]))):
        psh = fp.get((s["block"], s["role"]), fb[s["block"]])
        calls = [dict(t=x["t"], y=x["y"], e=x["e"], cin=x["cin"], is_comp=x["is_comp"], tau=x["tau"]) for x in s["inp"]]
        exp = run_lab_predict(calls, None, psh) if False else [dict(branch=p["branch"], C=p["C_hat"], u=p["u_hat"], r=p["r_hat"], w=p["w_hat"], gap=p["gap"])
                                                                for p in R.predict([dict(c) for c in calls], lambda x: x["tau"], lambda x, v=psh: v)]
        sc = [R.score(dict(u_hat=e["u"], r_hat=e["r"], w_hat=e["w"]), t) for e, t in zip(exp, s["tr"])]
        real.append(dict(name="real_%d_%s_%dcalls" % (i + 1, s["role"] or "main", len(calls)), role=s["role"], block=s["block"], psh=psh, tau=None, calls=calls, expected=exp,
                         truth=[list(t) for t in s["tr"]], score_m=[x["m"] for x in sc], score_dr_frac=[x["dr_frac"] for x in sc]))
    # the first-call read the fit used, per sequence, so the port's fit can be checked
    fit_in = [dict(block=s["block"], role=s["role"], first_read=s["tr"][0][1]) for s in seqs]
    dump("replay.json", dict(source="agent-cost-theory@691002c __instrumenta__/replay.py predict/score and replay_refined.py load/fit/score_set, run on the rows named in build.py",
                             cases=cases + real, fit_inputs=fit_in, fit_expected=dict(by_role={"%s|%s" % k: v for k, v in fp.items()}, by_block=fb)))
    print("replay.json:", len(cases + real), "cases;", sum(len(c["calls"]) for c in cases + real), "calls")


def main(argv):
    global LAB, SCR
    LAB, SCR = argv[1], argv[2]
    os.makedirs(SCR, exist_ok=True)
    lab_modules()
    todo = argv[3:] or ["replay", "simulator", "calibration", "m6a"]
    for name in todo:
        globals()["build_" + name]()


if __name__ == "__main__":
    main(sys.argv)
