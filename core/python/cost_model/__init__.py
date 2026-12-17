"""Phase A token cost model, ported from the closed agent-cost-theory lab (commit 691002c) to stdlib Python.

replay      the per-call cache rule and the replay of a session into flows (u, r, w, y)
closed_forms, decide, predict, REGISTRY: added by the later steps of the leaf (architecture v0 section 4.2)
"""
from .replay import CallIn, CallFlow, Flows, replay_session, score_call, fit_p_sh, tau_of_tiers

__all__ = ["CallIn", "CallFlow", "Flows", "replay_session", "score_call", "fit_p_sh", "tau_of_tiers"]
