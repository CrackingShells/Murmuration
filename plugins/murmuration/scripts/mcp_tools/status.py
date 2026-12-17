"""status: spend per agent from the state and the log the budget hook writes, and the policy keys the project overrides. Reads those files, never writes, never creates a folder."""
import itertools
import json
import os

MAX_AGENTS = 200          # state files read
MAX_ENTRIES = 5000        # directory entries looked at
MAX_TEXT = 200            # characters of a name or a type
MAX_STATE = 1 << 16       # bytes of one state file
LOG_TAIL = 1 << 18        # bytes read from the end of the log

TOOL = {
    "name": "status",
    "title": "Spend and policy status",
    "description": "Spend per agent as the budget hook recorded it (agent id, name, type, role, budget in USD and minutes, USD spent at the hook's last check, active seconds, running or not), "
                   "the total, and `overridden`: the policy keys the project replaced, with their sources. `lab_root` is null when the project has none of the plugin's folders.",
    "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
    "annotations": {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
}


def read_capped(path, cap):
    with open(path, "rb") as fh:
        data = fh.read(cap + 1)
    if len(data) > cap:
        raise ValueError("over the cap")
    return data


def read_states(folder):
    """({agent_id: state}, truncated): the `<agent_id>.json` files of the folder, regular files only, at most MAX_AGENTS, a file that is not a JSON object left out."""
    found, truncated = {}, False
    try:
        with os.scandir(folder) as it:
            entries = [e.name for e in itertools.islice(it, MAX_ENTRIES + 1)]
    except OSError:
        return found, truncated
    truncated = len(entries) > MAX_ENTRIES
    names = sorted(n for n in entries[:MAX_ENTRIES] if n.endswith(".json"))
    for n in names:
        if len(found) >= MAX_AGENTS:
            return found, True
        path = os.path.join(folder, n)
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            st = json.loads(read_capped(path, MAX_STATE).decode("utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(st, dict):
            found[n[:-5][:MAX_TEXT]] = st
    return found, truncated


def read_log(path):
    """({agent_id: record}, cut): from the last LOG_TAIL bytes of the log, per agent the newest `name` and `type` and the newest record with a `used`, plus the last event."""
    seen, cut = {}, False
    try:
        with open(path, "rb") as fh:
            size = os.fstat(fh.fileno()).st_size
            if size > LOG_TAIL:
                fh.seek(size - LOG_TAIL)
                cut = True
            data = fh.read(LOG_TAIL)
    except OSError:
        return seen, cut
    lines = data.split(b"\n")
    for raw in lines[1:] if cut else lines:   # the first line of a tail may be half a line
        try:
            rec = json.loads(raw.decode("utf-8"))
        except ValueError:
            continue
        aid = rec.get("agent_id") if isinstance(rec, dict) else None
        if not isinstance(aid, str):
            continue
        cur = seen.setdefault(aid, {})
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
           "note": "spent_usd is the `used` of the hook's last record for the agent: list price since its last start, output estimated"}
    if lab:
        store = os.path.join(lab, profile["store"])
        states, out["truncated"] = read_states(os.path.join(store, ".harness"))
        log, cut = read_log(os.path.join(store, "harness.jsonl"))
        out["truncated"] = out["truncated"] or cut
        for aid in sorted(set(states) | set(log)):
            st, lg = states.get(aid, {}), log.get(aid, {})
            out["agents"].append({"agent_id": aid, "name": lg.get("name"), "type": lg.get("type"), "role": st.get("role") if isinstance(st.get("role"), str) else None,
                                  "budget_usd": num(st.get("B")), "time_min": num(st.get("T")), "spent_usd": num(lg.get("used")), "fraction": num(lg.get("frac")),
                                  "active_s": num(lg.get("active_s")) if num(lg.get("active_s")) is not None else num(st.get("acc")), "running": bool(st.get("run_open")) if st else None,
                                  "last_event": lg.get("last_event"), "last_event_t": lg.get("last_event_t")})
        out["total_spent_usd"] = round(sum(a["spent_usd"] or 0.0 for a in out["agents"]), 6)
    return out
