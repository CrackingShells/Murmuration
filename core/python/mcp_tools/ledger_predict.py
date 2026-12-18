"""ledger_predict: run the cost model for a level about to be dispatched and file the `predict` record in the ledger. One of the two tools that write (an append of one line)."""
import copy
import os

from mcp_tools import cost_predict   # the same topology and prices as cost_predict takes
import ledger

_schema = copy.deepcopy(cost_predict.TOOL["inputSchema"])
_session = _schema["properties"]["topology"]["properties"]["sessions"]["items"]
_session["properties"]["label"] = {"type": "string", "minLength": 1, "maxLength": 100, "description": "What the agent will be called: a profile role, a dispatch name or an agent type. Default: the role."}
_session["properties"]["tracked"] = {"type": "boolean", "description": "False for a session the spend hooks do not see (the lead's own). Default: false for role main, true otherwise."}
_schema["required"] = ["level"] + _schema["required"]
_schema["properties"] = dict({"level": {"type": "string", "minLength": 1, "maxLength": 100, "description": "An id for the level or wave, new in this ledger; the close names the same one."}}, **_schema["properties"])

TOOL = {
    "name": "ledger_predict",
    "title": "Record a level's cost prediction",
    "description": "Before a level or wave is dispatched: predict its cost with the model `policy.cost_model` selects and append a `predict` record to the ledger (topology, prices, the merged policy with its sources, model name and version, "
                   "flows, USD and interval, as the model gave them). A level id is predicted once; `ledger_close` closes it against the spend state. The record is returned. Appends one line to <store>/ledger.jsonl.",
    "inputSchema": _schema,
    "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
}


def store_of(ctx):
    profile = ctx.merged()[0]
    lab = ctx.lab_root()
    if not lab:
        raise ValueError("this project has no %s folder: no lab, no ledger" % profile["marker"])
    return os.path.join(lab, profile["store"])


def call(args, ctx):
    profile = ctx.merged()[0]
    try:
        rec = ledger.predict_level(ledger.ledger_path(store_of(ctx)), args["level"], args["topology"], profile["policy"], args["prices"])
    except (KeyError, TypeError) as e:
        raise ValueError("cannot predict: %s: %s" % (type(e).__name__, e))
    return {"recorded": True, "level": rec["level"], "id": rec["id"], "model": rec["model_version"], "predicted_usd": rec["prediction"]["total"]["usd"],
            "interval": rec["prediction"]["interval"], "compared": rec["compared"], "calibration": rec["calibration"], "assumptions": rec["prediction"]["assumptions"]}
