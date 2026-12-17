"""The per-call cache rule and the replay of a session into token flows (u, r, w, y).

Port of the lab's replay.py `predict`/`score` and replay_refined.py's tau rule and p_sh fit
(agent-cost-theory@691002c, model.md section 2). Stdlib only.

Rule, for call t with idle gap g since the call before it:
  C_t = C_{t-1} + y_{t-1} + e_t          the context sent (e_t: text appended before the call)
  warm       g <= tau:           r = C_{t-1}              w = C_t - r      u = 0
  expiry     g >  tau:           r = min(p_sh, C_t)       w = C_t - r
  first      first call:         r = min(p_sh, C_t)       w = C_t - r
  compaction a compaction call:  C_t = cin (the floor F), r = min(p_sh, C_t), w = C_t - r   (renewal)
"""
import statistics

from .providers import pconst, DEFAULT as DEFAULT_PROVIDER
from dataclasses import dataclass, field

BRANCHES = ("warm", "expiry", "compaction", "first")


@dataclass
class CallIn:
    """One call's inputs. `tau` and `psh` override the session's when set (a logged tier, a per-role p_sh)."""
    t: float                 # seconds
    y: float                 # output tokens of this call
    e: float = 0.0           # tokens appended before the call
    cin: float = None        # context given at a compaction call (the floor F)
    is_comp: bool = False
    tau: float = None
    psh: float = None


@dataclass
class CallFlow:
    branch: str
    C: float
    u: float
    r: float
    w: float
    y: float
    gap: float = None


@dataclass
class Flows:
    calls: list = field(default_factory=list)

    def total(self, kind, branch=None):
        return sum(getattr(c, kind) for c in self.calls if branch in (None, c.branch))

    u = property(lambda s: s.total("u"))
    r = property(lambda s: s.total("r"))
    w = property(lambda s: s.total("w"))
    y = property(lambda s: s.total("y"))

    def vector(self):
        return (self.u, self.r, self.w, self.y)


def as_call(x):
    if isinstance(x, CallIn):
        return x
    return CallIn(t=x["t"], y=x["y"], e=x.get("e", 0.0), cin=x.get("cin"), is_comp=x.get("is_comp", False), tau=x.get("tau"), psh=x.get("psh"))


def _value(v, call, own):
    """A number, a callable of the call, or None (use the call's own override)."""
    if own is not None:
        return own
    return v(call) if callable(v) else v


def replay_session(calls, tau, psh):
    """Replay one session's calls in order. `calls`: CallIn or dicts with t, y, e, cin, is_comp (and tau, psh).
    `tau`, `psh`: a number, or a function of the call; a call's own tau/psh wins. Returns Flows."""
    out, C, ypr, tprev = Flows(), 0.0, 0.0, None
    for i, x in enumerate(map(as_call, calls)):
        tau_x, psh_x = _value(tau, x, x.tau), _value(psh, x, x.psh)
        gap = None if tprev is None else x.t - tprev
        if i == 0:
            br, Cn = "first", C + ypr + x.e
            P = min(psh_x, Cn)
            if x.is_comp and x.cin is not None:
                Cn = x.cin
                P = min(psh_x, Cn)
        elif x.is_comp:
            br = "compaction"
            Cn = x.cin if x.cin is not None else C + ypr + x.e
            P = min(psh_x, Cn)
        else:
            Cn = C + ypr + x.e
            if gap <= tau_x:
                br, P = "warm", C
            else:
                br, P = "expiry", min(psh_x, Cn)
        out.calls.append(CallFlow(br, Cn, 0.0, P, Cn - P, x.y, gap))
        C, ypr, tprev = Cn, x.y, x.t
    return out


def score_call(flow, truth):
    """Share m of the call's context put in the wrong kind, and the signed read error as a share of the context. truth = (u, r, w)."""
    u, r, w = truth
    C = u + r + w
    if C <= 0:
        return None
    du, dr, dw = flow.u - u, flow.r - r, flow.w - w
    return dict(m=(abs(du) + abs(dr) + abs(dw)) / (2 * C), dr_frac=dr / C, dw_frac=dw / C)


def fit_p_sh(first_reads):
    """p_sh of a role: the median first-call cache read over the sequences of that role (replay_refined.fit).
    `first_reads`: iterable of (block, role, first_read). Returns (by_role {(block, role): v}, by_block {block: v})."""
    g, gb = {}, {}
    for block, role, v in first_reads:
        g.setdefault((block, role), []).append(v)
        gb.setdefault(block, []).append(v)
    return {k: statistics.median(v) for k, v in g.items()}, {k: statistics.median(v) for k, v in gb.items()}


def tau_of_tiers(tiers, is_main, provider=DEFAULT_PROVIDER):
    """tau of each call from the logged cache tier ('1h', '5m' or None): the field, else the last one seen, else the provider's main / subagent tier.
    The two tier lifetimes come from the provider table (providers.py)."""
    t_main, t_sub = pconst(provider, "tau_main"), pconst(provider, "tau_sub")
    out, last = [], None
    for f in tiers:
        if f in ("1h", "5m"):
            last = f
        t = last if last is not None else ("1h" if is_main else "5m")
        out.append(t_main if t == "1h" else t_sub)
    return out
