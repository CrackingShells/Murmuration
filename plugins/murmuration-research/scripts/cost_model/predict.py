"""predict(topology, policy, prices) -> Prediction: the token flows and USD of a planned topology, with an interval.

The model is chosen by policy `cost_model` through REGISTRY; an unknown name is an error. cache_rule_v0 is the per-call cache rule model.

topology = {"sessions": [session, ...], "p_sh": {role: tokens} (optional override of the fitted shared prefix)}
session  = {"role": a calibration role ("main" | "general-purpose" | "spec-verifier" | "Plan") or a plugin role that policy `calibrated_as` maps to one,
            "calibrated_as": (optional) the calibration role to predict this session as, over the policy's mapping,
            and either "calls": [{"t", "y", "e", "cin", "is_comp"}, ...]   an observed or fully specified call list, replayed as given (no interval),
            or "n": calls planned (default: the role's median L from the calibration; "main" has none, so n is required),
               "brief_tokens": extra tokens on the first call (default 0), "gap_s": idle seconds between calls (default: the provider's warm gap)}
prices   = {"provider": host key in providers.PROVIDERS (default "anthropic"; sets the cache lifetimes and the warm gap), "u": USD per Mtok of uncached input, "r": cache read, "w": cache write (or "w5m" / "w1h"; main sessions use w1h, others w5m), "y": output}

Planned sessions: first call C0 = P0(role) + brief; then C grows by delta(role) per call (that growth already holds the previous output) until
it reaches the measured compaction threshold (218k), where the call is a compaction to the policy floor F (`compaction_floor`, main or
subagent). The flows come from replay_session, so the same per-call rule applies. The interval runs the same plan with the role's P0, L,
delta and y at their p10 (low) and p90 (high) together: a wide envelope, not a confidence level; the point uses the median P0 and L and the
mean delta and y (the sums need means). A session with an explicit call list has no interval.

Not modelled (kept out on purpose): the restart overhead K and a restart policy, wall time, the reviewer's catch rate, idle expiry in planned
sessions (gaps are warm unless gap_s says otherwise), and child-type effects. See the port report's known limits.
"""
import json
import os
from dataclasses import dataclass, field

from .replay import CallIn, Flows, replay_session, tau_of_tiers
from . import decide as _decide
from .providers import provider_of, pconst

HERE = os.path.dirname(os.path.abspath(__file__))
_CAL = {}


def calibration():
    if not _CAL:
        with open(os.path.join(HERE, "fixtures", "calibration.json")) as f:
            _CAL.update(json.load(f))
    return _CAL


@dataclass
class SessionPrediction:
    role: str
    n_calls: int
    flows: Flows
    usd: float
    usd_low: float = None
    usd_high: float = None
    planned: bool = False
    calibrated_as: str = None   # the calibration role the flows were predicted as
    basis: str = None           # "measured" (the calibration holds this role) or "unmeasured" (a proxy)
    source: str = None


@dataclass
class Prediction:
    model: str
    per_session: list = field(default_factory=list)
    total: dict = field(default_factory=dict)          # u, r, w, y tokens and usd
    interval: tuple = None                              # (low, high) USD over the planned sessions, point for the others; None if nothing is planned
    assumptions: list = field(default_factory=list)

    def inside(self, actual_usd):
        """Whether an actual cost lies in the interval (the ledger's `close` record, architecture section 4.3). None when there is no interval."""
        return None if self.interval is None else self.interval[0] <= actual_usd <= self.interval[1]


def usd_of(flows, prices, is_main):
    for k in ("u", "r", "y"):
        if k not in prices:
            raise ValueError("prices lack %r (USD per Mtok; keys u, r, w, y)" % k)
    pw = prices.get("w1h" if is_main else "w5m", prices.get("w"))
    if pw is None:
        raise ValueError("prices lack a write price (w, or w5m and w1h)")
    return (flows.u * prices["u"] + flows.r * prices["r"] + flows.w * pw + flows.y * prices["y"]) / 1e6


def plan_calls(n, P0, brief, delta, y, gap_s, floor, threshold):
    """The call list of a planned session: a first call of context P0 + brief, then growth `delta` per call, compacting to `floor` at `threshold`."""
    calls, C, t = [], P0 + brief, 0.0
    calls.append(CallIn(t=t, y=y, e=C))
    for _ in range(1, n):
        t += gap_s
        if C + delta >= threshold:
            C = floor
            calls.append(CallIn(t=t, y=y, e=0.0, cin=floor, is_comp=True))
        else:
            C += delta
            calls.append(CallIn(t=t, y=y, e=delta - y))
    return calls


def resolve_role(s, policy, cal):
    """(calibration role, basis, source) for the session `s`. A session's own `calibrated_as` wins, then an exact calibration name, then the policy's `calibrated_as` map (plugin role -> calibration role). An unmapped
    role is an error that names the key to set."""
    role = s["role"]
    if "calibrated_as" in s:
        target, basis, source = s["calibrated_as"], "unmeasured", "the topology's `calibrated_as` for this session"
        if isinstance(target, dict):
            target, basis, source = target.get("value"), target.get("basis", "unmeasured"), target.get("source", source)
    elif role in cal:
        return role, "measured", "the calibration holds this role"
    else:
        m = policy.get("calibrated_as", {}).get("value", {}) if isinstance(policy.get("calibrated_as"), dict) else {}
        if role not in m:
            raise ValueError("no calibration for role %r and no mapping: set policy key `calibrated_as` for %r (value: one of %s) in the profile or .murmuration/policy.json, or give `calibrated_as` on the session" % (
                role, role, ", ".join(sorted(cal))))
        target, basis, source = m[role]["value"], m[role]["basis"], m[role]["source"]
    if target not in cal:
        raise ValueError("role %r is calibrated as %r, which is not a calibration role; known: %s" % (role, target, ", ".join(sorted(cal))))
    if basis not in ("measured", "unmeasured"):
        raise ValueError("calibrated_as basis for role %r must be measured or unmeasured, got %r" % (role, basis))
    return target, basis, source


def cache_rule_v0(topology, policy, prices):
    cal = calibration()["roles"]
    floors = _decide.pvalue(policy, "compaction_floor")
    threshold = _decide.fixture()["realised_compaction_threshold"]["value"]
    prov = provider_of(prices)
    p_sh_over = topology.get("p_sh", {})
    pred = Prediction(model="cache_rule_v0")
    tot = dict(u=0.0, r=0.0, w=0.0, y=0.0, usd=0.0)
    lo_sum = hi_sum = 0.0
    planned_any = False
    for s in topology["sessions"]:
        role = s["role"]
        cname, basis, source = resolve_role(s, policy, cal)
        c = cal[cname]
        is_main = cname == "main"
        psh = p_sh_over.get(role, p_sh_over.get(cname, c["p_sh_fit"]))
        floor = floors["main" if is_main else "subagent"]
        if "calls" in s:
            calls = [CallIn(**x) if isinstance(x, dict) else x for x in s["calls"]]
            tau = tau_of_tiers([None] * len(calls), is_main, prov)
            fl = replay_session([CallIn(**{**c_.__dict__, "tau": tt}) for c_, tt in zip(calls, tau)], None, psh)
            usd = usd_of(fl, prices, is_main)
            sp = SessionPrediction(role, len(calls), fl, usd, usd, usd, planned=False)
            lo = hi = usd
        else:
            planned_any = True
            if "n" in s:
                n_pt = n_lo = n_hi = int(s["n"])
            elif c.get("L"):
                n_pt, n_lo, n_hi = (int(round(c["L"][k])) for k in ("median", "p10", "p90"))
            else:
                raise ValueError("role %r (calibrated as %r) has no calls-per-worker calibration: give n" % (role, cname))
            brief, gap = s.get("brief_tokens", 0.0), s.get("gap_s", pconst(prov, "warm_gap_s"))

            def run(n, P0, delta, y):
                fl = replay_session(plan_calls(n, P0, brief, delta, y, gap, floor, threshold), pconst(prov, "tau_main" if is_main else "tau_sub"), psh)
                return fl, usd_of(fl, prices, is_main)
            pt = (n_pt, c["P0"]["median"], c["delta"]["mean"], c["y"]["mean"])
            fl, usd = run(*pt)
            _, lo = run(n_lo, min(c["P0"]["p10"], pt[1]), min(c["delta"]["p10"], pt[2]), min(c["y"]["p10"], pt[3]))
            _, hi = run(n_hi, max(c["P0"]["p90"], pt[1]), max(c["delta"]["p90"], pt[2]), max(c["y"]["p90"], pt[3]))
            sp = SessionPrediction(role, n_pt, fl, usd, lo, hi, planned=True)
        sp.calibrated_as, sp.basis, sp.source = cname, basis, source
        pred.per_session.append(sp)
        for k in "urwy":
            tot[k] += getattr(sp.flows, k)
        tot["usd"] += sp.usd
        lo_sum += lo
        hi_sum += hi
    pred.total = tot
    pred.interval = (lo_sum, hi_sum) if planned_any else None
    pred.assumptions = ["restart overhead K unmeasured (bracket 3-20 calls): no restart is modelled", "idle expiry is not planned: gaps are warm unless gap_s says otherwise",
                        "the interval is the p10-p90 envelope of P0, L, delta and y taken together, not a confidence level",
                        "wall time is not in the model"]
    return pred


REGISTRY = {"cache_rule_v0": cache_rule_v0}


def predict(topology, policy, prices):
    """The prediction of the model the policy selects (`cost_model`). An unknown model name is an error."""
    name = _decide.pvalue(policy, "cost_model")
    if name not in REGISTRY:
        raise ValueError("unknown cost_model %r; known: %s" % (name, ", ".join(sorted(REGISTRY))))
    return REGISTRY[name](topology, policy, prices)
