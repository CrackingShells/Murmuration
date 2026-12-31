"""status: spend per agent from the state and the log the budget hook writes, and the policy keys the project overrides. Reads those files, never writes, never creates a folder."""
import itertools
import json
import os

import ledger   # the prediction ledger, read with a cap
import profile as profile_mod   # the family's profile.py (mcp_server puts it first on the path)

MAX_AGENTS = 200          # state files read
MAX_ENTRIES = 5000        # directory entries looked at
MAX_TEXT = 200            # characters of a name or a type
MAX_STATE = 1 << 16       # bytes of one state file
LOG_TAIL = 1 << 18        # bytes read from the end of the log
SCAN = ".scan.json"       # `<agent>.scan.json`, the read offset and open requests an earlier version kept in the same folder, is no agent state

TOOL = {
    "name": "status",
    "title": "Spend and policy status",
    "description": "Spend per agent as the budget hook recorded it (agent id, name, type, role, budget in USD and minutes, USD spent at the hook's last check, active seconds, running or not), "
                   "the total, and `overridden`: the policy keys the project replaced, with their sources. `lab_root` is null when the project has none of the plugin's folders. "
                   "`ledger` is the last cost prediction against its actuals (interval, ratio, inside or drift notice, missing agents) and the ledger's measures; null before the first prediction.",
    "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
    "annotations": {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
}


def read_states(folder, ctx, lab):
    """({agent_id: state}, truncated, skipped): the `<agent_id>.json` files of the folder (not the budget hook's `<agent_id>.scan.json`, which is no state and can pass MAX_STATE), at most MAX_AGENTS. A file whose realpath leaves the lab is not read (skipped counts them); one that is not a
    regular file, or is over MAX_STATE, raises ProfileError; one that is not a JSON object is left out."""
    found, truncated, skipped = {}, False, 0
    try:
        with os.scandir(folder) as it:
            entries = [e.name for e in itertools.islice(it, MAX_ENTRIES + 1)]
    except OSError:
        return found, truncated, skipped
    truncated = len(entries) > MAX_ENTRIES
    for n in sorted(n for n in entries[:MAX_ENTRIES] if n.endswith(".json") and not n.endswith(SCAN)):
        if len(found) >= MAX_AGENTS:
            return found, True, skipped
        path = os.path.join(folder, n)
        if not ctx.inside(lab, path):
            skipped += 1
            continue
        try:
            st = json.loads(profile_mod.read_capped(path, MAX_STATE).decode("utf-8-sig"))
        except ValueError:
            continue
        if isinstance(st, dict):
            found[n[:-5][:MAX_TEXT]] = st
    return found, truncated, skipped


def read_log(path):
    """({agent_id: record}, cut): from the last LOG_TAIL bytes of the log (a regular file, else ProfileError), per agent the newest `name` and `type` and the newest record with a `used`, plus the last event."""
    seen, cut = {}, False
    fd = profile_mod.open_regular(path)
    try:
        size = os.fstat(fd).st_size
        if size > LOG_TAIL:
            os.lseek(fd, size - LOG_TAIL, os.SEEK_SET)
            cut = True
        chunks, got = [], 0
        while got < LOG_TAIL:
            chunk = os.read(fd, min(1 << 16, LOG_TAIL - got))
            if not chunk:
                break
            chunks.append(chunk)
            got += len(chunk)
    except OSError as e:
        raise profile_mod.ProfileError("cannot read %s: %s" % (path, e.strerror or e))
    finally:
        os.close(fd)
    lines = b"".join(chunks).split(b"\n")
    for raw in lines[1:] if cut else lines:   # the first line of a tail may be half a line
        try:
            rec = json.loads(raw.decode("utf-8"))
        except ValueError:
            continue
        aid = rec.get("agent_id") if isinstance(rec, dict) else None
        if not isinstance(aid, str):
            continue
        cur = seen.setdefault(aid[:MAX_TEXT], {})
        for k in ("name", "type"):
            if isinstance(rec.get(k), str):
                cur[k] = rec[k][:MAX_TEXT]
        if isinstance(rec.get("used"), (int, float)) and not isinstance(rec["used"], bool):
            cur["used"], cur["frac"], cur["active_s"] = rec["used"], rec.get("frac"), rec.get("active_s")
        cur["last_event"], cur["last_event_t"] = rec.get("event"), rec.get("t")
    return seen, cut


def num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf") else None


def call(args, ctx):
    profile, overridden = ctx.merged()
    lab = ctx.lab_root()
    out = {"plugin": profile["name"], "lab_root": lab, "agents": [], "total_spent_usd": 0.0, "overridden": overridden, "truncated": False,
           "note": "spent_usd is the `used` of the hook's last record for the agent: list price since its first start, resumes included, output estimated"}
    out["skipped_outside_lab"] = 0
    out["ledger"] = None
    if lab:
        store = os.path.join(lab, profile["store"])
        logp = os.path.join(store, "harness.jsonl")
        states, out["truncated"], out["skipped_outside_lab"] = read_states(os.path.join(store, ".harness"), ctx, lab)   # the states of 0.5.0
        new, truncated, skipped = read_states(os.path.join(store, ".harness", "state"), ctx, lab)                      # and those of the hook's binary, which win
        states.update(new)
        out["truncated"], out["skipped_outside_lab"] = out["truncated"] or truncated, out["skipped_outside_lab"] + skipped
        log, cut = {}, False
        if not ctx.inside(lab, logp):
            out["skipped_outside_lab"] += 1
        elif os.path.lexists(logp):
            log, cut = read_log(logp)
        out["truncated"] = out["truncated"] or cut
        for aid in sorted(set(states) | set(log)):
            st, lg = states.get(aid, {}), log.get(aid, {})
            out["agents"].append({"agent_id": aid, "name": lg.get("name"), "type": lg.get("type"), "role": st.get("role") if isinstance(st.get("role"), str) else None,
                                  "budget_usd": num(st.get("B")), "time_min": num(st.get("T")), "spent_usd": num(lg.get("used")), "fraction": num(lg.get("frac")),
                                  "active_s": num(lg.get("active_s")) if num(lg.get("active_s")) is not None else num(st.get("acc")), "running": bool(st.get("run_open")) if st else None,
                                  "last_event": lg.get("last_event"), "last_event_t": lg.get("last_event_t")})
        out["total_spent_usd"] = round(sum(a["spent_usd"] or 0.0 for a in out["agents"]), 6)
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
            out["skipped_outside_lab"] += 1
            out["ledger"] = {"error": "%s resolves outside the lab (a symlink?): it is not read, and no tool writes through it" % lp}
    return out
