"""ledger_close: close a predicted level with the actual spend and raise a drift notice when it leaves the interval. One of the two tools that write."""
import ledger
import profile as profile_mod
from mcp_tools import ledger_predict

TOOL = {
    "name": "ledger_close",
    "title": "Close a level against the spend state",
    "description": "Close a predicted level: tokens and USD per agent from `murmuration usage` (the agents that started after the prediction, or the ids in `agents`), the ratio to the prediction, and whether it lies inside the interval "
                   "(edges inclusive). Outside it raises a drift notice (the model, the parameter with the largest share of the miss, re-measure or swap `policy.cost_model`) filed where the profile says: a puzzle in a research lab, "
                   "the notice in the close record, `status` and the resume brief otherwise. The verdict compares the agents a predicted session matches; spend of other agents is `unpredicted_usd`, reported apart. The lead's own session is not tracked and is listed in `excluded`. Predicted agents that never ran are `missing_agents` and agents still running are `partial_agents`; both make the actual a lower bound. When the cost model changed since the prediction, the verdict stands but nothing is attributed. A level closes once. A matched agent whose cost is not wholly known makes `actual_usd` null (`actual_usd_priced` is the known part): no verdict and no drift notice. Without a usable binary the level stays open. "
                   "`restarts` files a K record per fresh start from its transcript; `merges` a calls-per-leaf record per child that held several leaves.",
    "inputSchema": {"type": "object", "required": ["level"], "additionalProperties": False, "properties": {
        "level": {"type": "string", "minLength": 1, "maxLength": 100},
        "agents": {"type": "array", "maxItems": 100, "items": {"type": "string", "minLength": 1, "maxLength": 200}, "description": "Agent ids of this level; required while another level is open."},
        "restarts": {"type": "array", "maxItems": 50, "items": {"type": "object", "required": ["session", "transcript_path"], "additionalProperties": False, "properties": {
            "session": {"type": "string", "minLength": 1, "maxLength": 200}, "transcript_path": {"type": "string", "minLength": 1, "maxLength": 1000},
            "brief_tokens": {"type": "integer", "minimum": 0}, "brief_files": {"type": "integer", "minimum": 0}, "segment": {"type": "string", "minLength": 1, "maxLength": 50}}}},
        "merges": {"type": "array", "maxItems": 50, "items": {"type": "object", "required": ["child", "leaves"], "additionalProperties": False, "properties": {
            "child": {"type": "string", "minLength": 1, "maxLength": 200}, "leaves": {"type": "array", "minItems": 1, "maxItems": 50, "items": {"type": "string", "minLength": 1, "maxLength": 200}},
            "calls": {"type": "integer", "minimum": 0}, "transcript_path": {"type": "string", "minLength": 1, "maxLength": 1000}}}}}},
    "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
}


def call(args, ctx):
    profile = ctx.merged()[0]
    store = ledger_predict.store_of(ctx)
    path = ledger.ledger_path(store)
    rec = ledger.close_level(path, store, args["level"], profile, agents=args.get("agents"), root=ctx.lab_root())
    filed, errors = [], []
    for kind, items in (("restart", args.get("restarts", [])), ("merge", args.get("merges", []))):
        for it in items:
            try:
                if kind == "restart":
                    r = ledger.file_restart(path, it["session"], it["transcript_path"], it.get("brief_tokens"), it.get("brief_files"), segment=it.get("segment", "fresh"))
                else:
                    r = ledger.merge_saving(path, it["child"], it["leaves"], calls=it.get("calls"), transcript=it.get("transcript_path"))
                filed.append({"kind": kind, "id": it.get("session") or it["child"], "K_calls": r.get("K_calls"), "calls_per_leaf": r.get("calls_per_leaf")})
            except (ledger.LedgerError, profile_mod.ProfileError, OSError) as e:   # the close is filed; a record that cannot be is reported, not hidden
                errors.append("%s %s: %s" % (kind, it.get("session") or it["child"], e))
    return {"closed": True, "level": rec["level"], "actual_usd": rec["actual"]["usd"], "actual_usd_priced": rec["actual"]["usd_priced"], "per_agent": rec["actual"]["per_agent"], "ratio": rec["ratio"], "interval": rec["interval"], "inside": rec["inside"],
            "missing_agents": rec["missing_agents"], "unpredicted_agents": rec["unpredicted_agents"], "unpredicted_usd": rec["unpredicted_usd"], "partial": rec["partial"],
            "partial_agents": rec["partial_agents"], "excluded": rec["excluded"], "notes": rec["notes"], "model_version": rec["model_version"], "drift": rec.get("drift"), "notice_filed": rec["notice"], "filed": filed, "errors": errors}
