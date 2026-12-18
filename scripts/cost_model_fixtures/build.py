"""Regenerate the cost-model fixtures from the lab of recorded sessions they were fitted on (read-only).

    python3 -I -B scripts/cost_model_fixtures/build.py LAB_ROOT SCRATCH_DIR [replay|simulator|calibration|m6a ...]

LAB_ROOT is the root of that lab. Nothing is written there: the lab's replay scripts are imported with
bytecode off and run on a copy of a few ledger rows under SCRATCH_DIR. The outputs land in core/python/cost_model/fixtures/, with the lab's corpus names and report paths replaced by neutral ones (RENAMES).
"""
import csv, json, os, statistics, sys

sys.dont_write_bytecode = True
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "core", "python", "cost_model", "fixtures")
RENAMES = [   # applied in order to every key and string of an output; the numbers are not touched
    ("agent-cost-theory@691002c __instrumenta__/replay.py", "replay.py"),
    ("agent-cost-theory@691002c; ", ""),
    ("__reports__/wave-02/explorer-w02-a/calibration.csv", "the recorded calibration table"),
    ("__reports__/wave-01/explorer-w01-a/calls.csv", "the recorded call ledger"),
    ("__reports__/wave-02/author-w02-4/m6a_calls.csv", "the recorded M6a calls"),
    ("__reports__/wave-02/author-w02-1/breakeven_c9.csv", "the recorded break-even table"),
    ("__reports__/wave-01/explorer-w01-e/00-findings_v0.md", "the recorded findings"),
    ("__reports__/wave-02/reproducer-w02-4/null_checks.csv, rq2_results.csv", "the recorded null checks and paired results"),
    ("reproducer-w02-4's coarser grid", "a coarser grid"),
    ("claim text of w02-c9", "claim text"),
    ("synthesis.md row 5 (the lab's text; the run that produced it is not in the committed CSVs I could find)", "the lab's text for row 5; the run that produced it is not in the recorded tables"),
    ("no claim id exists for this check; it is cited to the wave-01 report only", "no claim exists for this check; it is cited to the recorded findings only"),
    ("w02-c9", "breakeven_simulation"), ("w02-c8", "compaction_floors"), ("w02-c10", "ledger_replay"),
    ("wave-01 ledger", "recorded ledger"),
    ("Candler", "campaign_software"), ("Murmuration", "campaign_research"),
]


def neutral(x):
    """`x` (parsed JSON) with RENAMES applied to its keys and strings."""
    if isinstance(x, str):
        for a, b in RENAMES:
            x = x.replace(a, b)
        return x
    if isinstance(x, dict):
        return {neutral(k): neutral(v) for k, v in x.items()}
    if isinstance(x, list):
        return [neutral(v) for v in x]
    return x
LAB = SCR = None
R = RR = None
REAL = [("Candler", "68a13898", "a5a851d392"), ("Candler", "eaf7417c", "a825c2af3a")]   # (corpus, session prefix, agent prefix)


def dump(name, obj):
    with open(os.path.join(HERE, name), "w") as f:
        json.dump(neutral(obj), f, separators=(",", ":"), sort_keys=True)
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

W2 = "__reports__/wave-02/"


def num(x):
    return float(x) if x not in ("", None) else None


def build_simulator():
    """Numbers only the Wolfram simulator or the lab's ledger-replay engine produced, as data. Read from the lab's committed CSVs; the few
    that exist only in claim text or the synthesis are typed here with their location. The port never recomputes them."""
    bk = "author-w02-1/breakeven_c9.csv"
    tags = {"D7b": "restart_vs_compaction_K", "D8": "scout_drop", "D6b": "second_reviewer_lambda_star", "D7c": "handback_cap"}
    rows = list(csv.DictReader(open(os.path.join(LAB, W2, bk))))
    be = {}
    for r in rows:
        d, v = r["decision"], r["variant"]
        key = {"D7b": "d7b", "D8": "d8", "D6b": "d6b"}.get(d)
        if d == "D3":
            key = "d3_" + v.replace("=", "").replace(", ", "_").replace(" (review on)", "_review").replace(" ", "")
        elif d == "D4":
            key = "d4_" + v.split(",")[0].replace("=", "").lower()
        elif d == "D7c":
            key = "d7c_" + v.split(",")[0].replace("=", "").lower()
        rho = float(r["price"].split()[0].replace("rho", ""))
        be.setdefault(key, dict(decision=d, variant=v, parameter=r["parameter"], rows=[]))["rows"].append(
            dict(F=float(r["F"]), rho=rho, value=num(r["break_even"]), se=num(r["se"]), in_grid=r["in_grid"] == "true", note=r["verdict"],
                 range=[num(r["range_lo"]), num(r["range_hi"])], range_label=r["range_label"]))
    be["d6b"]["bootstrap95"] = {"28000": [6.4, 15.4], "120600": [6.0, 14.7]}
    be["d6b"]["note"] = "interval and escape counts (64 one reviewer, 37 two, of 640 leaves) are from the claim text of w02-c9, not the CSV; the CSV has no rho=0.10 row; the lab calls lambda* F-independent"
    for v in be.values():
        v["rows"].sort(key=lambda x: (x["F"], x["rho"]))
    nc = {}
    for r in csv.DictReader(open(os.path.join(LAB, W2, "reproducer-w02-4/null_checks.csv"))):
        nc[(r["check"], r["block"], r["arm"])] = r
    q = lambda c, b, a, col="mean": float(nc[(c, b, a)][col])
    thr = {}
    for blk in ("Candler", "Murmuration"):
        thr[blk] = {str(T): dict(extra=q("paired_vs_T218k", blk, "D7a_T%dk%s" % (T, "_rulei" if T in (150, 180, 200) else "")),
                                 lo90=q("paired_vs_T218k", blk, "D7a_T%dk%s" % (T, "_rulei" if T in (150, 180, 200) else ""), "lo90"),
                                 hi90=q("paired_vs_T218k", blk, "D7a_T%dk%s" % (T, "_rulei" if T in (150, 180, 200) else ""), "hi90"))
                    for T in (150, 180, 200, 250, 300)}
    rq = {}
    for r in csv.DictReader(open(os.path.join(LAB, W2, "reproducer-w02-4/rq2_results.csv"))):
        if r["variant"] == "with_heldout_error":
            rq[(r["decision"], r["block"])] = dict(R=float(r["R_median"]), lo90=float(r["pct_lo90"]), hi90=float(r["pct_hi90"]))
    sweep = {blk: {c: q("D1a_sweep_h=s_xc=0", blk, "C0s=%d" % c, "mean") for c in (0, 20000, 50000, 81000, 140000)} for blk in ("Candler", "Murmuration")}
    ledger = dict(
        claim="w02-c10", report=W2 + "reproducer-w02-4/null_checks.csv, rq2_results.csv",
        note="paired replay-engine results (rq2_counterfactuals.py on the 15 MB wave-01 ledger); relative extra cost of the alternative against the baseline",
        compaction_threshold_vs_T218k=thr,
        child_type_session_vs_subagent={"replay_residue_zero_added_first_context": {b: sweep[b][0] for b in sweep},
                                        "sweep_by_borrowed_first_context": {b: {str(c): v for c, v in sweep[b].items()} for b in sweep},
                                        "headline_D1a_sub2session": {b: rq[("D1a_sub2session", b)] for b in ("Candler", "Murmuration")},
                                        "simulator_text_only_difference": dict(value=-0.013, source="synthesis.md row 5 (the lab's text; the run that produced it is not in the committed CSVs I could find)")},
        wakeup_batching_per_level=dict(zip(("Candler", "Murmuration"), [rq[("D2b_batch_per_level", b)] for b in ("Candler", "Murmuration")])),
        background_to_foreground={b: rq[("D2a_bg2fg", b)] for b in ("Candler", "Murmuration")})
    out = dict(
        source="agent-cost-theory@691002c; numbers produced by the Wolfram simulator (breakeven) or the lab's replay engine (ledger); no Wolfram at build or run time",
        breakeven=dict(claim="w02-c9", report=W2 + bk, columns="value is the break-even of `parameter`; rho 0.05 is the Opus/Sonnet row, 0.10 the Haiku row; null value means no root",
                       decisions=be),
        turn_limit_second_reading=dict(claim="w02-c9", value=6.3, F=120600, rho=0.05, note="reproducer-w02-4's coarser grid (claim text); the author's 7.26 is read as 'roughly 6 to 7'"),
        ledger=ledger,
        floors=dict(claim="w02-c8", main={"Candler": 120600, "Murmuration": 105600}, subagent={"Candler": 77800, "Murmuration": 76800},
                    note="measured post-compaction floors F; the D7b grid also has 28k (old band) and 122k"),
        closed_form_check=dict(claim=None, claim_note="no claim id exists for this check; it is cited to the wave-01 report only",
                               report="__reports__/wave-01/explorer-w01-e/00-findings_v0.md lines 16 and 34",
                               inputs=dict(F=122000, q=17000, S=5700, o=5, rho=0.05, alpha=1.25, delta=2400), T_star_range_k=[256, 281]),
        realised_compaction_threshold=dict(value=218000, claim="w02-c10", note="the threshold the logged runs realised; the baseline arm of the paired runs"))
    dump("simulator.json", out)
    print("simulator.json:", len(be), "break-even blocks")


def pct(vals, p):
    v = sorted(vals)
    k = (len(v) - 1) * p
    i = int(k)
    return v[i] if i + 1 >= len(v) else v[i] + (k - i) * (v[i + 1] - v[i])


def wave01_candler():
    """The pre-M6a Candler sequences of the wave-01 ledger (read-only) and the p_sh fit of score_m6a.py, with an empty tier file."""
    tier = os.path.join(SCR, "tier_empty.csv")
    os.makedirs(SCR, exist_ok=True)
    if not os.path.exists(tier):
        open(tier, "w").write("session,agent,ts,tier\n")
    seqs, _ = RR.load([os.path.join(LAB, "__reports__/wave-01/explorer-w01-a")], tier)
    seqs = [s for s in seqs if s["block"] == "Candler"]
    fp, fb, cnt = RR.fit(seqs)
    assert len({s["cluster"] for s in seqs}) == 13
    return seqs, fp, fb, cnt, tier


def build_calibration():
    """Per-role inputs of predict(): first-call context P0, calls per worker L, output y, shared prefix p_sh from calibration.csv (explorer-w02-a,
    Candler rows where they exist), the per-call context growth delta from the pre-M6a Candler ledger (explorer-w01-a), and the fitted p_sh per role."""
    cal = list(csv.DictReader(open(os.path.join(LAB, W2, "explorer-w02-a/calibration.csv"))))

    def row(param, role, corpus):
        for r in cal:
            if r["parameter"] == param and r["role"] == role and r["corpus"] == corpus and r["model"] == "ALL" and r["trigger"] in ("", "ALL", "none"):
                return dict(mean=float(r["mean"]), median=float(r["median"]), p10=float(r["p10"]), p90=float(r["p90"]), n=int(r["n"]), corpus=corpus)
        return None
    names = {"main": "main:none", "general-purpose": "general-purpose", "spec-verifier": "spec-verifier", "Plan": "Plan"}
    seqs, fp, fb, cnt, tier = wave01_candler()
    roles = {}
    for role, cname in names.items():
        d = {}
        for key, param in (("P0", "P0_first_call_context"), ("L", "L_calls_per_worker_seg1"), ("y", "y_output_per_call"), ("p_sh_read", "p_sh_first_call_read")):
            d[key] = row(param, cname, "Candler") or row(param, cname, "ALL")
        grow = []
        for s in seqs:
            if s["role"] != role:
                continue
            for i, x in enumerate(s["inp"]):
                if i > 0 and not x["is_comp"]:
                    grow.append(x["e"] + s["inp"][i - 1]["y"])
        d["delta"] = dict(mean=sum(grow) / len(grow), median=pct(grow, .5), p10=pct(grow, .1), p90=pct(grow, .9), n=len(grow), corpus="Candler", source="wave-01 ledger, C_t - C_(t-1) of non-first, non-compaction calls")
        d["p_sh_fit"] = fp.get(("Candler", role), 0.0)
        d["p_sh_fit_n"] = cnt.get(("Candler", role), 0)
        roles[role] = d
    dump("calibration.json", dict(source="__reports__/wave-02/explorer-w02-a/calibration.csv (P0, L, y, p_sh_read) and __reports__/wave-01/explorer-w01-a/calls.csv (delta, p_sh_fit via replay_refined.fit)",
                                  roles=roles, p_sh_fallback=fb["Candler"] if "Candler" in fb else fb,
                                  note="main has no L row: the caller gives its call count; Plan has no first-call cache read, so p_sh_fit is 0 (the fit has no Plan sequence)"))
    print("calibration.json:", list(roles))


def build_m6a():
    """The M6a topology (21 sequences, 983 calls) as score_m6a.py loads it, with the truth per call and the lab's own P1-P5 scores, plus the pre-M6a p_sh fit."""
    import random
    src = os.path.join(LAB, W2, "author-w02-4/m6a_calls.csv")
    rd = csv.DictReader(open(src))
    rows = [c for c in rd if "Candler-m6a-" in c["project"] and c["model"] != "<synthetic>"]
    tmp = os.path.join(SCR, "m6a_in")
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "calls.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, rd.fieldnames)
        w.writeheader()
        for c in rows:
            c = dict(c)
            c["project"] = c["project"].replace("Candler-m6a-", "Candler-M6A-")
            w.writerow(c)
    tier = os.path.join(SCR, "tier_empty.csv")
    if not os.path.exists(tier):
        open(tier, "w").write("session,agent,ts,tier\n")
    seqs, _ = RR.load([tmp], tier)
    _, fp, fb, cnt, _ = wave01_candler()
    sc = RR.score_set(seqs, fp, fb)
    by = {}
    for r in sc:
        by.setdefault(r["branch"], []).append(r["sc"]["m"])
    P = [sum(r["pred"][j] for r in sc) for j in range(3)]
    T = [sum(r["true"][j] for r in sc) for j in range(3)]
    exp = dict(mean_m={b: sum(v) / len(v) for b, v in by.items()}, n={b: len(v) for b, v in by.items()},
               total_r_error=P[1] / T[1] - 1, total_w_error=P[2] / T[2] - 1, read_share=T[1] / sum(T), true_u_r_w=T)
    lab = {r["pred"] + "|" + r["quantity"]: r for r in csv.DictReader(open(os.path.join(LAB, W2, "author-w02-4/p_scores.csv")))}
    for k, v in (("P1|mean m, warm", exp["mean_m"]["warm"]), ("P2|mean m, first", exp["mean_m"]["first"]), ("P4|block total r error", exp["total_r_error"]),
                 ("P4|block total w error", exp["total_w_error"]), ("P5a|read share of u+r+w", exp["read_share"])):
        assert abs(float(lab[k]["measured"]) - v) <= 5e-6 * max(1.0, abs(v)) + 1e-9, (k, lab[k]["measured"], v)   # the committed p_scores.csv, to its own rounding
    sessions = []
    for s in sorted(seqs, key=lambda s: s["key"]):
        t0 = s["inp"][0]["t"]
        sessions.append(dict(role=s["role"], is_main=s["key"][2] == "main",
                             calls=[[round(x["t"] - t0, 3), int(x["y"]), int(x["e"]), None if x["cin"] is None else int(x["cin"]), int(x["is_comp"]),
                                     int(t[0]), int(t[1]), int(t[2])] for x, t in zip(s["inp"], s["tr"])]))
    dump("m6a.json", dict(source="__reports__/wave-02/author-w02-4/m6a_calls.csv through replay_refined.load (empty tier file); p_sh fit and scores as score_m6a.py",
                          columns=["t_rel_s", "y", "e", "cin", "is_comp", "u", "r", "w"], p_sh_fit={r: v for (b, r), v in fp.items() if b == "Candler"},
                          p_sh_fallback=fb["Candler"] if "Candler" in fb else fb, sessions=sessions, lab=exp,
                          tier_records=dict(main_5m=0, sub_5m=1293, main_1h=639, source="p_scores.csv P5b note"),
                          preregistered=dict(P1=[0, 0.001], P2=[0.10, 0.35], P4_r=[-0.01, 0.01], P4_w=[-0.10, 0.10], P5a=[0.90, 1.0], P5b=[0, 0], P3_min_n=10)))
    print("m6a.json:", len(sessions), "sequences", sum(len(s["calls"]) for s in sessions), "calls")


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
