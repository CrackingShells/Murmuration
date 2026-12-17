"""Token cost model of a multi-agent session (the per-call cache rule), in stdlib Python.

replay        the per-call cache rule and the replay of a session into flows (u, r, w, y)
closed_forms  closed forms (warm reads, expiry rewrite, compaction threshold), as cross-checks
decide        decide(question, policy) and QUESTIONS: the policy questions, rows 1-11, numbers from fixtures/simulator.json
predict       predict(topology, policy, prices) -> Prediction, REGISTRY: the model chosen by policy.cost_model
"""
from . import providers, replay, closed_forms, decide, predict   # the modules; use decide.decide(question, policy), predict.predict(topology, policy, prices)
from .replay import CallIn, CallFlow, Flows, replay_session, score_call, fit_p_sh, tau_of_tiers

__all__ = ["providers", "replay", "closed_forms", "decide", "predict", "CallIn", "CallFlow", "Flows", "replay_session", "score_call", "fit_p_sh", "tau_of_tiers"]
