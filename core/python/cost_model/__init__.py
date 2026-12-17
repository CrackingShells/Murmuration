"""Phase A token cost model, ported from the closed agent-cost-theory lab (commit 691002c) to stdlib Python.

replay        the per-call cache rule and the replay of a session into flows (u, r, w, y)
closed_forms  the lab's closed forms (warm reads, expiry rewrite, compaction threshold), as cross-checks
decide        decide(question, policy) and QUESTIONS: the synthesis rows 1-11, numbers from fixtures/simulator.json
predict       predict(topology, policy, prices) -> Prediction, REGISTRY: the model chosen by policy.cost_model (architecture v0 section 4.2)
"""
from . import providers, replay, closed_forms, decide, predict   # the modules; use decide.decide(question, policy), predict.predict(topology, policy, prices)
from .replay import CallIn, CallFlow, Flows, replay_session, score_call, fit_p_sh, tau_of_tiers

__all__ = ["providers", "replay", "closed_forms", "decide", "predict", "CallIn", "CallFlow", "Flows", "replay_session", "score_call", "fit_p_sh", "tau_of_tiers"]
