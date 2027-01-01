"""status: what each agent of the lab ran and spent, as `murmuration usage` answers it, the last prediction, and the policy keys the user's or the project's policy file overrides. Reads, never writes, never creates a folder."""
import os

import ledger   # the prediction ledger, read with a cap, and the query of the store
import profile as profile_mod   # the family's profile.py (mcp_server puts it first on the path)

MAX_AGENTS = 200          # agents listed, the latest to start

TOOL = {
    "name": "status",
    "title": "Spend and policy status",
    "description": "Per agent: id, name, type, role, leaf, limits (USD and minutes), runs, running or not, requests, tokens by kind, USD at list price, and `totals` with what `not_counted` leaves out. "
                   "A `usd` of null is not known (never 0): `usd_priced` is the part that is, `unpriced_requests` and `unpriced_tokens` what has no price, tokens null for an agent only the old log records. "
                   "`unavailable` says why there are no figures, and `agents` is then null. `overridden` is the policy keys the user's or the project's policy.json replaced, with their sources; `lab_root` is null when the project has none of the plugin's folders. "
                   "`ledger` is the last cost prediction against its actuals (interval, ratio, inside or drift notice, missing agents) and the ledger's measures; null before the first prediction.",
    "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
    "annotations": {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
}


def call(args, ctx):
    profile, overridden = ctx.merged()
    lab = ctx.lab_root()
    out = {"plugin": profile["name"], "lab_root": lab, "agents": [], "overridden": overridden, "ledger": None}
    if lab:
        store = os.path.join(lab, profile["store"])
        if os.path.isdir(store):
            usage = ledger.query_usage(store, read_only=True)
            if "unavailable" in usage:
                out.update(agents=None, unavailable=usage["unavailable"])
            else:
                out.update(usage, agents=usage["agents"][-MAX_AGENTS:], truncated=usage["truncated"] or len(usage["agents"]) > MAX_AGENTS)
        lp = ledger.ledger_path(store)
        if ctx.inside(lab, lp):
            try:
                recs, bad = ledger.read(lp)
            except (profile_mod.ProfileError, ledger.LedgerError) as e:   # over the cap, a symlink or not a regular file: say so, keep the spend report
                recs, bad, out["ledger"] = [], 0, {"error": str(e)}
            if recs or bad:
                out["ledger"] = {"last": ledger.last_pair(recs), "measures": ledger.measures(recs), "bad_lines": bad}
                if bad and not recs:
                    out["ledger"]["notice"] = "All %d lines of the ledger are unreadable: none is a record, so nothing is predicted, closed or measured. Archive the file or repair it." % bad
            full = ledger.full_notice(lp)
            if full:
                out["ledger"] = dict(out.get("ledger") or {}, full=full)
        elif os.path.lexists(lp):
            out["ledger"] = {"error": "%s resolves outside the lab (a symlink?): it is not read, and no tool writes through it" % lp}
    return out
