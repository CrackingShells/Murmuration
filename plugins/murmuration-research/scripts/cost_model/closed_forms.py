"""Closed forms of the Phase A model (model.md section 2 and explorer-w01-e findings), in tokens and in units of the input price.

These are the lab's THEOREM-level formulas. The lab's break-evens (rows 1-4, 9-11 of the synthesis) are simulator outputs and are
not derived from them; they live in fixtures/simulator.json. Here the forms serve as cross-checks and as first-order inputs.
"""
import math


def warm_reads(n, c0, delta):
    """Cache reads over n warm calls from context c0 growing by delta per call: n*c0 + delta*n^2/2 (model.md section 2, leading terms)."""
    return n * c0 + delta * n * n / 2.0


def warm_reads_exact(n, c0, delta):
    """The same sum without the continuum step: call t reads the context of call t-1, which is c0 + delta*(t-1)."""
    return n * c0 + delta * n * (n - 1) / 2.0


def expiry_rewrite(c, p_sh):
    """Tokens rewritten when the cache expires before a call of context c: c - p_sh (the shared prefix is still read)."""
    return c - min(p_sh, c)


def flow_cost(u, r, w, y, rho, alpha, o):
    """Cost of flows in units of the input price: u + rho*r + alpha*w + o*y. rho: read/input, alpha: write/input, o: output/input."""
    return u + rho * r + alpha * w + o * y


def compaction_threshold(F, delta, rho, alpha, o, S, q=0.0):
    """Renewal-reward optimum of the compaction threshold (explorer-w01-e, THEOREM): T* = F' + sqrt(2*delta*A/rho),
    with F' = F + q (q: extra re-touch after a compaction) and A = o*S + (alpha+rho)*F' (S: summary tokens). Tokens throughout."""
    Fp = F + q
    A = o * S + (alpha + rho) * Fp
    return Fp + math.sqrt(2.0 * delta * A / rho)


def child_type_first_context_penalty(p0, p_sh, rho, alpha):
    """A session child (own prefix) against a subagent child (shared prefix p_sh) pays (alpha - rho)*(p0 - p_sh) extra on its first call
    (model.md decision table, 'child type'); the hand-back flow is the offsetting term and is not here."""
    return (alpha - rho) * (p0 - p_sh)


def interp(x, xs, ys):
    """Piecewise-linear interpolation of ys over ascending xs, clamped at the ends. Returns (value, clamped)."""
    if x <= xs[0]:
        return ys[0], x < xs[0]
    if x >= xs[-1]:
        return ys[-1], x > xs[-1]
    for i in range(1, len(xs)):
        if x <= xs[i]:
            t = (x - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + t * (ys[i] - ys[i - 1]), False
