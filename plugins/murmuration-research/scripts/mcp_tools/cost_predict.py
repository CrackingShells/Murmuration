"""cost_predict: `cost_model.predict` for a planned topology under the merged policy and a price vector."""

NUM = {"type": "number", "minimum": 0}
TOOL = {
    "name": "cost_predict",
    "title": "Predict a topology's cost",
    "description": "Token flows (u uncached input, r cache read, w cache write, y output), USD and an interval for a planned set of sessions, from the cost model the policy selects (`cost_model`). "
                   "A session is {role, calibrated_as (optional), n calls | calls: [{t, y, e, cin, is_comp}], brief_tokens, gap_s}; `prices` are USD per million tokens: u, r, y and w (or w5m and w1h). "
                   "A role the calibration does not hold is predicted through the policy key `calibrated_as` (plugin role -> calibration role, labelled measured or unmeasured). The interval is the p10-p90 envelope of the calibration, not a confidence level; it is null when every session is given as a call list.",
    "inputSchema": {"type": "object", "required": ["topology", "prices"], "additionalProperties": False, "properties": {
        "topology": {"type": "object", "required": ["sessions"], "additionalProperties": False, "properties": {
            "sessions": {"type": "array", "minItems": 1, "maxItems": 32, "items": {"type": "object", "required": ["role"], "additionalProperties": False, "properties": {
                "role": {"type": "string", "minLength": 1, "maxLength": 100, "description": "A calibration role (general-purpose, spec-verifier, Plan, main) or a plugin role the policy key `calibrated_as` maps to one."},
                "calibrated_as": {"type": "string", "minLength": 1, "maxLength": 100, "description": "Predict this session as that calibration role instead of the policy's mapping (labelled unmeasured)."},
                "n": {"type": "integer", "minimum": 1, "maximum": 1000},
                "brief_tokens": NUM, "gap_s": NUM,
                "calls": {"type": "array", "minItems": 1, "maxItems": 2000, "items": {"type": "object", "required": ["t", "y"], "additionalProperties": False, "properties": {
                    "t": NUM, "y": NUM, "e": NUM, "cin": NUM, "is_comp": {"type": "boolean"}, "tau": NUM, "psh": NUM}}}}}},
            "p_sh": {"type": "object", "additionalProperties": NUM, "description": "Override of the fitted shared prefix, tokens by role."}}},
        "prices": {"type": "object", "required": ["u", "r", "y"], "additionalProperties": False, "properties": {
            "provider": {"type": "string", "maxLength": 50}, "u": NUM, "r": NUM, "y": NUM, "w": NUM, "w5m": NUM, "w1h": NUM}}}},
    "annotations": {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
}


def call(args, ctx):
    import cost_model
    policy = ctx.merged()[0]["policy"]
    try:
        pred = cost_model.predict.predict(args["topology"], policy, args["prices"])
    except (ValueError, KeyError, TypeError) as e:   # input the schema cannot rule out: an unknown role, a missing price, an unknown call key
        raise ValueError("cannot predict: %s: %s" % (type(e).__name__, e))
    flows = lambda f: {k: getattr(f, k) for k in "urwy"}   # noqa: E731
    return {"model": pred.model,
            "per_session": [{"role": s.role, "n_calls": s.n_calls, "planned": s.planned, "usd": s.usd, "usd_low": s.usd_low, "usd_high": s.usd_high, "flows": flows(s.flows),
                             "calibrated_as": s.calibrated_as, "basis": s.basis, "calibration_source": s.source} for s in pred.per_session],
            "total": pred.total, "interval": list(pred.interval) if pred.interval else None, "assumptions": pred.assumptions}
