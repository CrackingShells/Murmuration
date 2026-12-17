#!/usr/bin/env python3
"""The prediction ledger: what the cost model predicted for a level, what the spend state says it cost, and what the family can measure besides (architecture v0 section 4.3).

Python standard library only.

    ledger.py --selftest                                   check the ledger on temporary labs
    ledger.py [--lab DIR] show                              the last prediction against its actuals, and the measures so far
    ledger.py [--lab DIR] restart SESSION TRANSCRIPT [--brief-tokens N] [--brief-files N] [--segment NAME]
    ledger.py [--lab DIR] review LEAF FILE [--late]         file the verdict block of FILE (verdict.py's format); --late files a defect found after the merge, one finding per line `- area: defect`
    ledger.py [--lab DIR] merge CHILD LEAF... --calls N | --transcript FILE

The ledger is `<store>/ledger.jsonl`, one JSON object per line, append-only: nothing here rewrites or removes a line. Five record kinds:

    predict  {kind, id, level, at, model, model_version, policy_digest, policy, prices, topology, prediction, compared}
    close    {kind, id, level, at, actual, ratio, interval, inside, missing_agents, unpredicted_agents, partial, drift, notice}
    restart  {kind, session, at, brief_tokens, brief_files, K_calls, ...}
    review   {kind, leaf, at, verdict, findings, later_defects, late}
    merge    {kind, child, at, leaves, calls_per_leaf, ...}

`level` ties a predict to its close. A level is predicted once and closed once: a second predict or close of a level is refused, a close with no predict is refused.
The prediction is recorded as the model gave it, with the model's name and a digest of its code and fixtures (`model_version`) and the policy with the source of every entry.
The interval is never widened, narrowed or tuned here; the v0 interval assumes full correlation and is wide (port report, "The predict interval").

Actuals are USD only (the spend state holds no token flows): per agent, the last `used` of each run of the agent after the prediction in `<store>/harness.jsonl`.
Sessions the hooks do not track (the lead's own, `tracked: false`, and role `main`) are left out of the comparison: the interval compared is the sum of the tracked sessions' own
bounds (`compared`), and equals the model's interval when every session is tracked. A tracked session no agent matches is a `missing_agent`; the actual is then a lower bound
(`partial`). An agent no session matches is `unpredicted`. Interval edges are inclusive. A prediction with no planned session has no interval and so no verdict (`inside` null).

A close outside the interval raises a drift notice: the model, the parameter with the largest share of the miss (for phase_a_v0, each calibrated parameter taken alone to its
bound), and the advice to re-measure or swap `policy.cost_model`. Where it goes comes from the profile's `resume_brief`, not the plugin's name: a provider module
`drift_notice_<resume_brief>` beside this file files it (the research plugin ships one that writes a puzzle); with none, the notice is in the close record and `status`.
"""
import sys

sys.dont_write_bytecode = True
import datetime  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import stat  # noqa: E402
import uuid  # noqa: E402

try:
    import fcntl
except ImportError:   # Windows
    fcntl = None
    import msvcrt
import time  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)   # `python3 -I` does not put the script's folder on the path
import profile as profile_mod  # noqa: E402
import verdict as verdict_mod  # noqa: E402

LEDGER = "ledger.jsonl"
LOG = "harness.jsonl"
KINDS = ("predict", "close", "restart", "review", "merge")
CAP = 1 << 25              # bytes of the ledger or of the harness log read at once; over it is an error, never a silent cut
TRANSCRIPT_CAP = 1 << 26   # bytes of one transcript read for K
LEVEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
WRITE_TOOLS = ("Write", "Edit", "NotebookEdit", "MultiEdit")   # restart_overhead.py's progress tools
UNTRACKED_ROLES = ("main",)   # the lead's own session: the spend hooks only see subagents


class LedgerError(ValueError):
    """A record that is refused, or a ledger that cannot be read; the message says what to change."""


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")


def when(text):
    try:
        d = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.astimezone()   # a time with no offset is read as local, as `now` writes it with one


def finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def count(x):
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def ledger_path(store):
    return os.path.join(store, LEDGER)


def store_of(root, profile):
    return os.path.join(root, profile["store"])


# ------------------------------------------------------------------ records

def validate(rec):
    """The record, or LedgerError naming the first field that does not fit architecture section 4.3."""
    def need(ok, what):
        if not ok:
            raise LedgerError("%s record: %s" % (rec.get("kind"), what))
    need(isinstance(rec, dict) and rec.get("kind") in KINDS, "kind must be one of %s" % ", ".join(KINDS))
    need(when(rec.get("at")) is not None, "`at` must be an ISO time")
    k = rec["kind"]
    strs = lambda keys: [need(isinstance(rec.get(x), str) and rec[x], "`%s` must be a non-empty string" % x) for x in keys]   # noqa: E731
    interval = lambda x: x is None or (isinstance(x, list) and len(x) == 2 and all(finite(v) for v in x) and x[0] <= x[1])   # noqa: E731
    if k in ("predict", "close"):
        strs(("id", "level"))
        need(LEVEL.match(rec["level"]) is not None, "`level` must match %s" % LEVEL.pattern)
    if k == "predict":
        strs(("model", "model_version", "policy_digest"))
        need(all(isinstance(rec.get(x), dict) for x in ("policy", "prices", "topology", "prediction", "compared")), "policy, prices, topology, prediction and compared must be objects")
        p = rec["prediction"]
        need(isinstance(p.get("total"), dict) and finite(p["total"].get("usd")) and isinstance(p.get("per_session"), list) and interval(p.get("interval")), "prediction needs total.usd, per_session and a finite interval [low, high] or null")
        need(interval(rec["compared"].get("interval")) and isinstance(rec["compared"].get("sessions"), list), "compared needs sessions and an interval")
    elif k == "close":
        a = rec.get("actual")
        need(isinstance(a, dict) and finite(a.get("usd")) and a["usd"] >= 0 and isinstance(a.get("per_agent"), list), "actual needs a finite usd >= 0 and per_agent")
        need(rec.get("inside") in (True, False, None) and interval(rec.get("interval")) and (rec.get("ratio") is None or finite(rec["ratio"])), "inside, interval and ratio do not fit")
        need(all(isinstance(rec.get(x), list) for x in ("missing_agents", "unpredicted_agents")) and isinstance(rec.get("partial"), bool), "missing_agents, unpredicted_agents and partial are required")
        need((rec["inside"] is False) == isinstance(rec.get("drift"), dict), "a close outside the interval carries `drift`, and only then")
    elif k == "restart":
        strs(("session",))
        need(all(rec.get(x) is None or count(rec[x]) for x in ("brief_tokens", "brief_files", "K_calls")), "brief_tokens, brief_files and K_calls are counts or null")
        need("brief_tokens" in rec and "brief_files" in rec and "K_calls" in rec, "brief_tokens, brief_files and K_calls are required (null when unknown)")
    elif k == "review":
        strs(("leaf",))
        need(rec.get("verdict") is None or rec["verdict"] in verdict_mod.VERDICTS, "verdict is one of %s or null" % ", ".join(verdict_mod.VERDICTS))
        need(isinstance(rec.get("findings"), list) and all(isinstance(f, list) and len(f) == 2 and all(isinstance(s, str) for s in f) for f in rec["findings"]), "findings is a list of [area, defect]")
        need(count(rec.get("later_defects")) and isinstance(rec.get("late"), bool), "later_defects is a count and late a boolean")
        need(rec["late"] == (rec["verdict"] is None), "a late defect has no verdict, a review has one")
    elif k == "merge":
        strs(("child",))
        need(isinstance(rec.get("leaves"), list) and rec["leaves"] and all(isinstance(x, str) and x for x in rec["leaves"]) and len(set(rec["leaves"])) == len(rec["leaves"]), "leaves is a non-empty list of distinct names")
        need(finite(rec.get("calls_per_leaf")) and rec["calls_per_leaf"] >= 0, "calls_per_leaf must be a number >= 0")
    return rec


def dumps(rec):
    try:
        return json.dumps(rec, sort_keys=True, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError) as e:
        raise LedgerError("%s record is not JSON: %s" % (rec.get("kind"), e))


class _Lock:
    """An exclusive lock on the ledger, so that parallel writers take turns and the checks below see the line they race."""

    def __init__(self, path):
        self.path, self.fh = path, None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        side = self.path if fcntl else self.path + ".lock"
        self.fh = open(side, "a", encoding="utf-8", newline="\n")
        if fcntl:
            fcntl.flock(self.fh, fcntl.LOCK_EX)
        else:
            while True:
                try:
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.02)
        return self

    def __exit__(self, *exc):
        if not fcntl:
            self.fh.seek(0)
            msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
        self.fh.close()


def read(path, cap=CAP):
    """([record], bad): the records of the ledger in file order and the number of lines that are not a record (a torn line stays in the file, is never mended, and is not counted as a record).
    A missing ledger is empty; one over `cap`, or not a regular file, is an error."""
    if not os.path.lexists(path):
        return [], 0
    recs, bad = [], 0
    for raw in profile_mod.read_capped(path, cap).split(b"\n"):
        if not raw.strip():
            continue
        try:
            rec = json.loads(raw.decode("utf-8"))
            validate(rec)
        except (ValueError, RecursionError):
            bad += 1
            continue
        recs.append(rec)
    return recs, bad


def last(recs, kind, level=None):
    return next((r for r in reversed(recs) if r["kind"] == kind and (level is None or r.get("level") == level)), None)


def append(path, rec):
    """Validate `rec` and append it as one line; returns what was written (`at` filled in). Refused: a second predict or close of one level, a close with no predict (or with another id), a second restart of one
    (session, segment). Checked under the lock, against the whole ledger, so two writers cannot both pass."""
    rec = dict(rec)
    rec.setdefault("at", now())
    validate(rec)
    line = dumps(rec)
    with _Lock(path):
        recs, _ = read(path)
        k = rec["kind"]
        if k == "predict" and last(recs, "predict", rec["level"]):
            raise LedgerError("level %r is already predicted; predict a re-plan under a new level id" % rec["level"])
        if k == "close":
            pred = last(recs, "predict", rec["level"])
            if not pred:
                raise LedgerError("level %r has no prediction to close" % rec["level"])
            if last(recs, "close", rec["level"]):
                raise LedgerError("level %r is already closed; a level closes once" % rec["level"])
            if pred["id"] != rec["id"]:
                raise LedgerError("close id %s is not the prediction's %s" % (rec["id"], pred["id"]))
        if k == "restart" and any(r["kind"] == "restart" and r["session"] == rec["session"] and r.get("segment") == rec.get("segment") for r in recs):
            raise LedgerError("a restart of session %r (segment %r) is already filed" % (rec["session"], rec.get("segment")))
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o644)
        try:
            torn = os.fstat(fd).st_size > 0 and profile_mod.read_capped(path, CAP)[-1:] != b"\n"   # a crashed writer left half a line: start a new one, keep the old bytes
            os.write(fd, (("\n" if torn else "") + line + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    return rec


# ------------------------------------------------------------------ predict

def model_version(model):
    """A digest of the cost model's code and fixtures, so a changed model is a changed version even where its name is not."""
    h = hashlib.sha256()
    folder = os.path.join(HERE, "cost_model")
    for here, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for n in sorted(names):
            if n.endswith((".py", ".json")) and n != "selftest.py":
                h.update(os.path.relpath(os.path.join(here, n), folder).replace(os.sep, "/").encode() + b"\0")
                with open(os.path.join(here, n), "rb") as fh:
                    h.update(fh.read())
    return "%s+sha256:%s" % (model, h.hexdigest()[:12])


def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def tracked(session):
    return session.get("tracked", session["role"] not in UNTRACKED_ROLES)


def label(session):
    return session.get("label") or session["role"]


def predict_level(path, level, topology, policy, prices, at=None):
    """Run the model the policy selects, file the `predict` record and return it. `topology` is cost_model's, and each session may add `label` (what an agent is called: a profile role, a name or a type; default
    the model's role) and `tracked` (False for a session the spend hooks do not see; default: False for role `main`)."""
    import cost_model
    if not isinstance(level, str) or not LEVEL.match(level):
        raise LedgerError("level must match %s" % LEVEL.pattern)
    pred = cost_model.predict.predict(topology, policy, prices)
    flows = lambda f: {k: getattr(f, k) for k in "urwy"}   # noqa: E731
    sessions = topology["sessions"]
    per = [{"role": s.role, "label": label(t), "tracked": tracked(t), "n_calls": s.n_calls, "planned": s.planned, "usd": s.usd, "usd_low": s.usd_low, "usd_high": s.usd_high, "flows": flows(s.flows)}
           for s, t in zip(pred.per_session, sessions)]
    sel = [p for p in per if p["tracked"]]
    if all(p["tracked"] for p in per):
        cmp_iv = list(pred.interval) if pred.interval else None
    else:   # the model's interval holds the lead's own session too; compare like with like, with the model's own per-session bounds
        cmp_iv = [sum(p["usd_low"] for p in sel), sum(p["usd_high"] for p in sel)] if any(p["planned"] for p in sel) else None
    rec = {"kind": "predict", "id": "p-" + uuid.uuid4().hex[:12], "level": level, "model": pred.model, "model_version": model_version(pred.model), "policy_digest": digest(policy), "policy": policy,
           "prices": prices, "topology": topology,
           "prediction": {"per_session": per, "total": pred.total, "interval": list(pred.interval) if pred.interval else None, "assumptions": pred.assumptions},
           "compared": {"interval": cmp_iv, "sessions": [p["label"] for p in sel]}}
    if at:
        rec["at"] = at
    return append(path, rec)


# ------------------------------------------------------------------ actuals and drift

def read_log(store):
    """The records of `<store>/harness.jsonl` that are JSON objects with a parseable `t`, in file order, plus the count of lines left out. A missing log is empty."""
    path = os.path.join(store, LOG)
    if not os.path.lexists(path):
        return [], 0
    out, bad = [], 0
    for raw in profile_mod.read_capped(path, CAP).split(b"\n"):
        if not raw.strip():
            continue
        try:
            r = json.loads(raw.decode("utf-8"))
        except ValueError:
            bad += 1
            continue
        if isinstance(r, dict) and when(r.get("t")) is not None:
            out.append(r)
        else:
            bad += 1
    return out, bad


def role_of(store, aid):
    try:
        st = json.loads(profile_mod.read_capped(os.path.join(store, ".harness", "%s.json" % aid), 1 << 16).decode("utf-8-sig"))
    except (ValueError, profile_mod.ProfileError):
        return None
    return st.get("role") if isinstance(st, dict) and isinstance(st.get("role"), str) else None


def actuals(store, since, agents=None):
    """[{agent_id, name, type, role, usd, runs}] for the agents the log shows after `since` (an ISO time): an agent's spend is the sum, over its runs (a `start` begins one) that began at or after
    `since`, of the last `used` recorded in the run. `agents` limits it to those ids; one with no run after `since` comes back with usd 0 and runs 0. Sorted by first start."""
    t0 = when(since)
    recs, _ = read_log(store)
    runs = {}
    for r in recs:
        aid = r.get("agent_id")
        if not isinstance(aid, str):
            continue
        a = runs.setdefault(aid, {"name": None, "type": None, "runs": []})
        for k in ("name", "type"):
            if isinstance(r.get(k), str):
                a[k] = r[k]
        if r.get("event") == "start" and when(r["t"]) >= t0:
            a["runs"].append({"t": r["t"], "used": 0.0})
        if a["runs"] and finite(r.get("used")) and when(r["t"]) >= t0:
            a["runs"][-1]["used"] = r["used"]
    out = []
    for aid, a in runs.items():
        if (agents is not None and aid not in agents) or (agents is None and not a["runs"]):
            continue
        out.append({"agent_id": aid, "name": a["name"], "type": a["type"], "role": role_of(store, aid), "usd": round(sum(x["used"] for x in a["runs"]), 6), "runs": len(a["runs"]),
                    "first": a["runs"][0]["t"] if a["runs"] else ""})
    for aid in sorted((agents or set()) - {x["agent_id"] for x in out}):
        out.append({"agent_id": aid, "name": None, "type": None, "role": None, "usd": 0.0, "runs": 0, "first": ""})
    out.sort(key=lambda x: (x["first"], x["agent_id"]))
    for x in out:
        del x["first"]
    return out


def names_of(agent):
    t = agent.get("type") or ""
    return {x for x in (agent.get("role"), agent.get("name"), t, t.split(":")[-1]) if x}


def match_agents(labels, agents):
    """(missing, unpredicted): each label takes the first unclaimed agent that answers to it (its role, name, type or the type after the prefix); labels left over are missing, agents left over unpredicted."""
    free = list(agents)
    missing = []
    for lb in labels:
        hit = next((a for a in free if lb in names_of(a)), None)
        if hit:
            free.remove(hit)
        else:
            missing.append(lb)
    return missing, [a["agent_id"] for a in free]


def evaluate(pred, agents, actual_usd):
    """The close's verdict on `pred` (a predict record) for `actual_usd` spent by `agents`: {interval, inside, ratio, missing_agents, unpredicted_agents, partial, miss}. Edges are inclusive. `miss` is None inside or when
    there is no interval, else {side: above|below, usd: distance to the nearest edge}."""
    if not finite(actual_usd) or actual_usd < 0:
        raise LedgerError("the actual cost must be a finite number >= 0, got %r" % (actual_usd,))
    iv = pred["compared"]["interval"]
    missing, unpredicted = match_agents(pred["compared"]["sessions"], agents)
    point = sum(p["usd"] for p in pred["prediction"]["per_session"] if p["tracked"])
    inside = None if iv is None else bool(iv[0] <= actual_usd <= iv[1])
    miss = None
    if inside is False:
        above = actual_usd > iv[1]
        miss = {"side": "above" if above else "below", "usd": round(actual_usd - iv[1] if above else iv[0] - actual_usd, 6)}
    return {"interval": iv, "inside": inside, "ratio": (actual_usd / point) if point > 0 else None, "missing_agents": missing, "unpredicted_agents": unpredicted, "partial": bool(missing), "miss": miss}


def shares_phase_a_v0(pred, side):
    """{parameter: share of the miss}: each calibrated parameter (P0, L, delta, y; every role) taken alone from the point to its p90 (above) or p10 (below), the others at the point, by the model's own code."""
    from cost_model import predict as pm
    cal = pm.calibration()["roles"]
    base = pm.predict(pred["topology"], pred["policy"], pred["prices"]).total["usd"]
    key, sign = ("p90", 1) if side == "above" else ("p10", -1)
    out = {}
    for name, (field, stat) in {"P0": ("P0", "median"), "L": ("L", "median"), "delta": ("delta", "mean"), "y": ("y", "mean")}.items():
        saved = [(c[field], stat, c[field][stat]) for c in cal.values() if isinstance(c.get(field), dict) and stat in c[field] and key in c[field]]
        try:
            for d, s, _ in saved:
                d[s] = d[key]
            if saved:
                out[name] = sign * (pm.predict(pred["topology"], pred["policy"], pred["prices"]).total["usd"] - base)
        finally:
            for d, s, v in saved:
                d[s] = v
    pos = {k: v for k, v in out.items() if v > 0}
    tot = sum(pos.values())
    return {k: v / tot for k, v in sorted(pos.items(), key=lambda kv: -kv[1])} if tot > 0 else {}


ATTRIBUTION = {"phase_a_v0": shares_phase_a_v0}


def notice_text(pred, level, actual_usd, ev, shares):
    iv = ev["interval"]
    head = "Cost drift on level %s: the actual USD %.2f is %s the predicted interval [%.2f, %.2f] (model %s; point %.2f, ratio %s)." % (
        level, actual_usd, ev["miss"]["side"], iv[0], iv[1], pred["model_version"], sum(p["usd"] for p in pred["prediction"]["per_session"] if p["tracked"]), "%.2f" % ev["ratio"] if ev["ratio"] is not None else "n/a")
    parts = [head]
    if shares:
        parts.append("Parameter with the largest share of the miss: %s (%s)." % (next(iter(shares)), ", ".join("%s %.0f%%" % (k, 100 * v) for k, v in shares.items())))
    else:
        parts.append("No parameter attribution: the model %s has none, or no planned session moved." % pred["model"])
    if ev["partial"]:
        parts.append("Partial: no agent matched %s, so the actual is a lower bound." % ", ".join(ev["missing_agents"]))
    if ev["unpredicted_agents"]:
        parts.append("Agents no session predicted: %s." % ", ".join(ev["unpredicted_agents"]))
    parts.append("Re-measure the calibration of that parameter, or swap `policy.cost_model` for another model. The interval assumes full correlation and is wide, so a miss outside it is a signal, not noise.")
    return " ".join(parts)


def provider(profile):
    """The drift-notice module for the profile's `resume_brief`, or None."""
    import importlib
    name = profile.get("resume_brief") if isinstance(profile, dict) else None
    if not isinstance(name, str) or not re.match(r"^[a-z0-9_]{1,40}$", name):
        return None
    try:
        return importlib.import_module("drift_notice_" + name)
    except ImportError:
        return None


def close_level(path, store, level, profile, agents=None, at=None, root=None):
    """Close `level`: the actual spend of its agents from the spend state, the verdict against the prediction, a drift notice when outside, then the `close` record (returned).
    The agents are `agents` (ids) or, when None, the agents that started after the prediction; that is refused while another level is open, because two levels cannot share the log."""
    recs, _ = read(path)
    pred = last(recs, "predict", level)
    if not pred:
        raise LedgerError("level %r has no prediction to close" % level)
    if last(recs, "close", level):
        raise LedgerError("level %r is already closed; a level closes once" % level)
    if agents is None:
        others = [r["level"] for r in recs if r["kind"] == "predict" and r["level"] != level and not last(recs, "close", r["level"])]
        if others:
            raise LedgerError("levels %s are open besides %r: name the agents of this level (`agents`), the log cannot tell whose they are" % (", ".join(map(repr, others)), level))
    got = actuals(store, pred["at"], None if agents is None else set(agents))
    total = round(sum(a["usd"] for a in got), 6)
    ev = evaluate(pred, got, total)
    rec = {"kind": "close", "id": pred["id"], "level": level, "actual": {"usd": total, "per_agent": got}, "ratio": ev["ratio"], "interval": ev["interval"], "inside": ev["inside"],
           "missing_agents": ev["missing_agents"], "unpredicted_agents": ev["unpredicted_agents"], "partial": ev["partial"]}
    if at:
        rec["at"] = at
    if ev["inside"] is False:
        shares = ATTRIBUTION.get(pred["model"], lambda *_: {})(pred, ev["miss"]["side"])
        text = notice_text(pred, level, total, ev, shares)
        rec["drift"] = {"side": ev["miss"]["side"], "miss_usd": ev["miss"]["usd"], "parameter": next(iter(shares), None), "shares": shares, "text": text, "channel": "ledger"}
        mod = provider(profile)
        rec["notice"] = None
        if mod and root:
            filed = mod.file_notice(root, level, text)
            rec["drift"]["channel"] = filed["channel"]
            rec["notice"] = filed
    rec.setdefault("notice", None)
    return append(path, rec)


def brief_notice(path):
    """The notice a resume brief shows: the text of the newest close when it is outside the interval, else ''. A later close inside the interval ends it."""
    try:
        recs, _ = read(path)
    except profile_mod.ProfileError:
        return ""
    c = last(recs, "close")
    return c["drift"]["text"] if c and c.get("drift") else ""


def last_pair(recs):
    """The newest predict with its close (None while open), as a small summary, or None."""
    p = last(recs, "predict")
    if not p:
        return None
    c = last(recs, "close", p["level"])
    out = {"level": p["level"], "model": p["model_version"], "predicted_usd": p["prediction"]["total"]["usd"], "interval": p["compared"]["interval"], "model_interval": p["prediction"]["interval"],
           "at": p["at"], "closed": bool(c), "actual_usd": None, "ratio": None, "inside": None, "partial": None, "missing_agents": None, "drift": None}
    if c:
        out.update(actual_usd=c["actual"]["usd"], ratio=c["ratio"], inside=c["inside"], partial=c["partial"], missing_agents=c["missing_agents"], drift=c["drift"]["text"] if c.get("drift") else None)
    return out


# ------------------------------------------------------------------ K, catches, merge savings

def calls_of(transcript, cap=TRANSCRIPT_CAP):
    """[(files written, committed)] per API call of a Claude Code transcript, as restart_overhead.py reads it: the assistant records of one message id are one call, in order of first appearance;
    a call's files are the paths of its Write, Edit, NotebookEdit and MultiEdit blocks, and it commits when a Bash block's command contains `git commit`."""
    msgs = {}
    for raw in profile_mod.read_capped(transcript, cap).decode("utf-8", "replace").split("\n"):
        if '"assistant"' not in raw:
            continue
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        m = r.get("message") if isinstance(r, dict) and r.get("type") == "assistant" else None
        mid = m.get("id") if isinstance(m, dict) else None
        if not mid:
            continue
        e = msgs.setdefault(mid, [set(), False])
        for b in m.get("content") if isinstance(m.get("content"), list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                i = b.get("input") if isinstance(b.get("input"), dict) else {}
                if b.get("name") in WRITE_TOOLS:
                    e[0].add(i.get("file_path") or i.get("notebook_path") or "?")
                elif b.get("name") in ("Bash", "bash") and "git commit" in (i.get("command") or ""):
                    e[1] = True
    return [(fs, cm) for fs, cm in msgs.values()]


def k_calls(transcript, seen=()):
    """{K, progress, calls, files}: K is the number of calls before the first progress of a fresh start, which is the first write to a path not in `seen` (a path an earlier segment of the worker touched) or the first
    commit, whichever comes first, in the lab's definition (restart_overhead.py: the index of that call in the segment). K is None when the transcript has no progress (the start is censored at `calls`)."""
    seen = set(seen)
    cs = calls_of(transcript)
    for j, (fs, cm) in enumerate(cs):
        if fs - seen:
            return {"K": j, "progress": "write_new", "calls": len(cs)}
        if cm:
            return {"K": j, "progress": "commit", "calls": len(cs)}
    return {"K": None, "progress": None, "calls": len(cs)}


PATHISH = re.compile(r"(?<![\w./:~-])(?:~/|\.{1,2}/|/)?(?:[\w.-]+/)+[\w.-]*|(?<![\w./:~-])[\w-]+\.(?:py|rs|md|json|toml|ya?ml|sh|js|ts|txt|lean|csv)\b")


def brief_stats(text):
    """(brief_tokens, brief_files) estimated from a brief's text: characters over 4, and the distinct path-like tokens (a name with a slash, or a bare name with a known extension, no URL). Estimates:
    the record says so (`brief_basis`)."""
    files = {m.group(0).rstrip(".,;:)") for m in PATHISH.finditer(re.sub(r"\w+://\S+", " ", text))}
    return -(-len(text) // 4), len({f for f in files if f and f != "/"})


def first_user_text(transcript):
    for raw in profile_mod.read_capped(transcript, TRANSCRIPT_CAP).decode("utf-8", "replace").split("\n"):
        if '"user"' not in raw:
            continue
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        m = r.get("message") if isinstance(r, dict) and r.get("type") == "user" else None
        c = m.get("content") if isinstance(m, dict) else None
        if isinstance(c, str):
            return c
        if isinstance(c, list):
            return "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def file_restart(path, session, transcript, brief_tokens=None, brief_files=None, seen=(), segment="fresh", at=None):
    """File the `restart` record of one fresh start (a worker's first segment, or a hand-off's successor): K_calls from its transcript, joined to the length of its brief in tokens and the number of files the brief
    names. Brief figures not given are estimated from the transcript's first user message (`brief_basis` "estimated"). Returns the record."""
    k = k_calls(transcript, seen)
    basis = "given"
    if brief_tokens is None or brief_files is None:
        t, f = brief_stats(first_user_text(transcript))
        brief_tokens, brief_files, basis = (t if brief_tokens is None else brief_tokens), (f if brief_files is None else brief_files), "estimated"
    rec = {"kind": "restart", "session": session, "segment": segment, "brief_tokens": brief_tokens, "brief_files": brief_files, "brief_basis": basis, "K_calls": k["K"], "progress": k["progress"], "calls": k["calls"]}
    if at:
        rec["at"] = at
    return append(path, rec)


def file_review(path, leaf, text, late=False, at=None):
    """File a review from the verdict block ending `text` (verdict.parse_verdict; a malformed block is refused), or, with late=True, a defect found after the leaf merged: `text` is lines `- area: defect`,
    each one late defect. Returns the record."""
    if late:
        found = []
        for ln in text.splitlines():
            if ln.strip():
                m = re.match(r"^-[ \t]+([^:]+?):[ \t]*(\S.*)$", ln)
                if not m:
                    raise LedgerError("malformed late defect %r; expected '- <area>: <defect>'" % ln)
                found.append([m.group(1), m.group(2)])
        if not found:
            raise LedgerError("no late defect in the text")
        rec = {"kind": "review", "leaf": leaf, "verdict": None, "findings": found, "later_defects": len(found), "late": True}
    else:
        try:
            v = verdict_mod.parse_verdict(text)
        except verdict_mod.VerdictError as e:
            raise LedgerError("not a verdict block: %s" % e)
        rec = {"kind": "review", "leaf": leaf, "verdict": v.verdict, "findings": [list(f) for f in v.findings], "later_defects": 0, "late": False}
    if at:
        rec["at"] = at
    return append(path, rec)


def review_counts(recs):
    """{leaf: {reviews, fix_findings, other_findings, late_defects}}: FIX findings (reviews with verdict FIX), the findings of the other non-ACCEPT verdicts, and defects found after merge, per leaf."""
    out = {}
    for r in recs:
        if r["kind"] != "review":
            continue
        c = out.setdefault(r["leaf"], {"reviews": 0, "fix_findings": 0, "other_findings": 0, "late_defects": 0})
        if r["late"]:
            c["late_defects"] += r["later_defects"]
        else:
            c["reviews"] += 1
            c["fix_findings" if r["verdict"] == "FIX" else "other_findings"] += len(r["findings"])
    return out


def merge_saving(path, child, leaves, calls=None, transcript=None, at=None):
    """File the `merge` record of one child that held several leaves: its API calls (given, or counted in `transcript`) over the number of leaves. A child with one leaf is the baseline a merge is compared with."""
    if (calls is None) == (transcript is None):
        raise LedgerError("give the child's calls or its transcript, one of them")
    n = calls if calls is not None else len(calls_of(transcript))
    if not count(n) or not isinstance(leaves, list) or not leaves:
        raise LedgerError("calls must be a count and leaves a non-empty list")
    rec = {"kind": "merge", "child": child, "leaves": list(leaves), "calls": n, "calls_per_leaf": n / len(leaves)}
    if at:
        rec["at"] = at
    return append(path, rec)


def measures(recs):
    """What the ledger measures beyond the cost: K per fresh start with its brief, review counts per leaf, and calls per leaf of merged children against single-leaf ones."""
    ks = [{"session": r["session"], "K": r["K_calls"], "brief_tokens": r["brief_tokens"], "brief_files": r["brief_files"]} for r in recs if r["kind"] == "restart"]
    merged = [r["calls_per_leaf"] for r in recs if r["kind"] == "merge" and len(r["leaves"]) > 1]
    single = [r["calls_per_leaf"] for r in recs if r["kind"] == "merge" and len(r["leaves"]) == 1]
    mean = lambda x: sum(x) / len(x) if x else None   # noqa: E731
    return {"restarts": ks, "reviews": review_counts(recs), "merge": {"children_merged": len(merged), "calls_per_leaf_merged": mean(merged), "children_single": len(single), "calls_per_leaf_single": mean(single)}}


# ------------------------------------------------------------------ command line

def selftest():
    """Check the ledger on temporary labs; exits through an assertion."""
    import subprocess
    import tempfile
    import threading
    import shutil

    sys.path.insert(0, HERE)
    import cost_model
    from cost_model import selftest as cm_selftest   # its FIXTURE_PROFILE is the policy the tests use

    policy = cm_selftest.merged_policy()
    prices = {"u": 3.0, "r": 0.3, "w": 3.75, "y": 15.0}
    PROFILE = {"name": "t", "resume_brief": "none_such"}

    def fails(fn, *args, match="", **kw):
        try:
            fn(*args, **kw)
        except LedgerError as e:
            assert match in str(e), (match, str(e))
            return
        raise AssertionError("accepted: %s %s" % (args, kw))

    def log(store, *recs):
        with open(os.path.join(store, LOG), "a", encoding="utf-8", newline="\n") as fh:
            for r in recs:
                fh.write(json.dumps(r) + "\n")

    def run_agent(store, aid, name, typ, t, used):
        """one run: a start at t (seconds after the epoch below), then records whose last `used` counts"""
        base = datetime.datetime(2026, 12, 17, 10, 0, 0).astimezone()
        iso = lambda s: (base + datetime.timedelta(seconds=s)).isoformat(timespec="milliseconds")   # noqa: E731
        log(store, {"t": iso(t), "event": "start", "agent_id": aid, "name": name, "type": typ})
        for i, u in enumerate(used):
            log(store, {"t": iso(t + 1 + i), "event": "note", "agent_id": aid, "name": name, "type": typ, "used": u})

    T0 = datetime.datetime(2026, 12, 17, 10, 0, 0).astimezone()
    iso = lambda s: (T0 + datetime.timedelta(seconds=s)).isoformat(timespec="milliseconds")   # noqa: E731

    with tempfile.TemporaryDirectory() as tmp:
        store = os.path.join(tmp, "store")
        os.makedirs(store)
        path = ledger_path(store)
        topo = {"sessions": [{"role": "main", "n": 30}, {"role": "general-purpose", "n": 40, "label": "implementer"}, {"role": "spec-verifier", "n": 20, "label": "reviewer"}]}

        # predict: the model's output as it is, name and version, the policy with its sources, the interval untouched
        p = predict_level(path, "L1", topo, policy, prices, at=iso(0))
        want = cost_model.predict.predict(topo, policy, prices)
        assert p["model"] == "phase_a_v0" and p["model_version"].startswith("phase_a_v0+sha256:") and p["policy"] == policy and all("source" in v for v in p["policy"].values())
        assert p["prediction"]["interval"] == list(want.interval) and p["prediction"]["total"]["usd"] == want.total["usd"], "the interval is recorded as the model gave it"
        sel = [s for s in p["prediction"]["per_session"] if s["tracked"]]
        assert [s["role"] for s in sel] == ["general-purpose", "spec-verifier"] and p["compared"]["sessions"] == ["implementer", "reviewer"]
        lo, hi = p["compared"]["interval"]
        assert abs(lo - sum(s["usd_low"] for s in sel)) < 1e-12 and abs(hi - sum(s["usd_high"] for s in sel)) < 1e-12 and hi < p["prediction"]["interval"][1] and lo > 0, "compared = the tracked sessions' own bounds"
        fails(predict_level, path, "L1", topo, policy, prices, match="already predicted")
        fails(predict_level, path, "bad level", topo, policy, prices, match="level must match")
        try:
            predict_level(path, "Lx", {"sessions": [{"role": "nobody", "n": 3}]}, policy, prices)
            raise AssertionError("unknown role accepted")
        except ValueError:
            pass
        assert len(read(path)[0]) == 1, "a refused predict leaves no line"
        policy2 = json.loads(json.dumps(policy))
        policy2["cost_model"]["value"] = "nope"
        try:
            predict_level(path, "Lx", topo, policy2, prices)
            raise AssertionError("unknown model accepted")
        except ValueError as e:
            assert "unknown cost_model" in str(e)

        # drift logic on the planted level: edges inclusive, inside and outside, missing and unpredicted agents
        ag = lambda usd, typ, aid="a": {"agent_id": aid, "name": None, "type": typ, "role": None, "usd": usd}   # noqa: E731
        both = [ag(1, "x:implementer", "a"), ag(1, "x:reviewer", "b")]
        for actual, inside, side in ((lo, True, None), (hi, True, None), ((lo + hi) / 2, True, None), (lo - 1e-6, False, "below"), (hi + 1e-6, False, "above"), (0.0, False, "below")):
            ev = evaluate(p, both, actual)
            assert ev["inside"] is inside and (ev["miss"] or {}).get("side") == side and not ev["missing_agents"] and not ev["partial"], (actual, ev)
        ev = evaluate(p, both[:1], (lo + hi) / 2)
        assert ev["missing_agents"] == ["reviewer"] and ev["partial"] and ev["inside"] is True, "a missing agent is reported even inside the interval"
        ev = evaluate(p, both + [ag(1, "x:scout", "c")], hi)
        assert ev["unpredicted_agents"] == ["c"] and not ev["missing_agents"]
        for bad in (float("nan"), float("inf"), -1.0, "5", None, True):
            fails(evaluate, p, both, bad, match="finite")
        assert evaluate(p, [], 0.0)["missing_agents"] == ["implementer", "reviewer"]

        # close inside: planted actuals from the spend state, no notice, no drift
        mid_each = (lo + hi) / 4
        run_agent(store, "a1", "impl-1", "x:implementer", 10, [mid_each / 2, mid_each])
        run_agent(store, "a2", "rev-1", "x:reviewer", 20, [mid_each / 3, mid_each])
        c = close_level(path, store, "L1", PROFILE, at=iso(100))
        assert c["inside"] is True and "drift" not in c and abs(c["actual"]["usd"] - 2 * mid_each) < 1e-5 and [a["agent_id"] for a in c["actual"]["per_agent"]] == ["a1", "a2"], c
        assert c["interval"] == p["compared"]["interval"] and c["id"] == p["id"] and c["ratio"] > 0
        fails(close_level, path, store, "L1", PROFILE, match="already closed")
        fails(append, path, dict(c), match="already closed")
        fails(close_level, path, store, "nope", PROFILE, match="no prediction")
        assert len(read(path)[0]) == 2 and brief_notice(path) == ""

        # close outside: the notice names the model and the parameter, is filed by the profile's provider
        class Prov:
            filed = []

            @staticmethod
            def file_notice(root, level, text):
                Prov.filed.append((root, level, text))
                return {"channel": "puzzle", "path": "p"}
        sys.modules["drift_notice_fake"] = Prov
        pred2 = predict_level(path, "L2", topo, policy, prices, at=iso(200))
        hi2 = pred2["compared"]["interval"][1]
        run_agent(store, "b1", "impl-2", "x:implementer", 210, [hi2 * 2])   # one agent far above the interval; the reviewer never ran
        c2 = close_level(path, store, "L2", {"name": "t", "resume_brief": "fake"}, at=iso(300), root=tmp)
        d = c2["drift"]
        assert c2["inside"] is False and d["side"] == "above" and d["channel"] == "puzzle" and c2["notice"]["channel"] == "puzzle" and Prov.filed == [(tmp, "L2", d["text"])]
        assert pred2["model_version"] in d["text"] and "swap `policy.cost_model`" in d["text"] and d["parameter"] in ("P0", "L", "delta", "y") and abs(sum(d["shares"].values()) - 1) < 1e-9, d
        assert c2["missing_agents"] == ["reviewer"] and c2["partial"] and "Partial" in d["text"] and c2["actual"]["usd"] == round(hi2 * 2, 6)
        assert [a["agent_id"] for a in c2["actual"]["per_agent"]] == ["b1"], "L1's agents began before L2's prediction and are not L2's"
        assert brief_notice(path) == d["text"]
        # no provider: the notice stays in the close record
        pred3 = predict_level(path, "L3", topo, policy, prices, at=iso(400))
        c3 = close_level(path, store, "L3", {"name": "t", "resume_brief": "none_such"}, at=iso(500), root=tmp)
        assert c3["inside"] is False and c3["drift"]["side"] == "below" and c3["drift"]["channel"] == "ledger" and c3["notice"] is None and c3["actual"]["usd"] == 0.0 and c3["partial"], c3
        assert brief_notice(path) == c3["drift"]["text"]
        # a later close inside ends the brief notice
        predict_level(path, "L4", {"sessions": [{"role": "general-purpose", "n": 40, "label": "implementer"}]}, policy, prices, at=iso(600))
        l4 = read(path)[0][-1]
        run_agent(store, "d1", "impl-4", "x:implementer", 610, [(l4["compared"]["interval"][0] + l4["compared"]["interval"][1]) / 2])
        c4 = close_level(path, store, "L4", PROFILE, at=iso(700))
        assert c4["inside"] is True and brief_notice(path) == "" and last_pair(read(path)[0])["inside"] is True
        # two open levels: implicit attribution is refused, explicit works
        predict_level(path, "L5", topo, policy, prices, at=iso(800))
        predict_level(path, "L6", topo, policy, prices, at=iso(801))
        fails(close_level, path, store, "L5", PROFILE, match="open besides")
        c5 = close_level(path, store, "L5", PROFILE, agents=["zzz"], at=iso(900))
        assert c5["actual"]["per_agent"][0]["runs"] == 0 and c5["actual"]["usd"] == 0.0
        # a resumed agent: runs after the prediction add up
        run_agent(store, "e1", "impl-6", "x:implementer", 1000, [1.0])
        run_agent(store, "e1", "impl-6", "x:implementer", 1100, [0.5, 0.75])
        assert actuals(store, iso(990))[-1] == {"agent_id": "e1", "name": "impl-6", "type": "x:implementer", "role": None, "usd": 1.75, "runs": 2}
        # all-explicit call lists: no interval, no verdict, no drift
        pe = predict_level(path, "L7", {"sessions": [{"role": "general-purpose", "calls": [{"t": 0, "y": 100, "e": 5000}, {"t": 10, "y": 100, "e": 1000}]}]}, policy, prices, at=iso(1200))
        assert pe["compared"]["interval"] is None
        c7 = close_level(path, store, "L7", PROFILE, agents=["e1"], at=iso(1300))
        assert c7["inside"] is None and "drift" not in c7

        # the ledger is append-only and torn lines are kept, not mended; parallel writers do not interleave or both pass a check
        before = open(path, "rb").read()
        with open(path, "ab") as fh:
            fh.write(b'{"kind":"revi')
        leaf_text = "verdict: FIX\nfindings:\n- core/x.py: a defect\n- area: b"
        threads = [threading.Thread(target=lambda i=i: file_review(path, "leaf%d" % i, leaf_text)) for i in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        after = open(path, "rb").read()
        assert after.startswith(before + b'{"kind":"revi\n'), "history is untouched and the torn line is kept"
        recs, bad = read(path)
        assert bad == 1 and sum(r["kind"] == "review" for r in recs) == 8
        races, wins = [], []
        def racer():
            try:
                predict_level(path, "RACE", topo, policy, prices)
                wins.append(1)
            except LedgerError:
                races.append(1)
        ts = [threading.Thread(target=racer) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert len(wins) == 1 and len(races) == 5, "one writer wins a level"
        small = os.path.join(store, "small.jsonl")
        append(small, {"kind": "merge", "child": "c", "leaves": ["a"], "calls_per_leaf": 3})
        try:
            read(small, cap=10)
            raise AssertionError("over the cap")
        except profile_mod.ProfileError:
            pass
        for bad_rec in ({"kind": "bogus"}, {"kind": "close", "id": "x", "level": "L", "actual": {"usd": -1, "per_agent": []}}, {"kind": "merge", "child": "c", "leaves": [], "calls_per_leaf": 1},
                        {"kind": "merge", "child": "c", "leaves": ["a", "a"], "calls_per_leaf": 1}, {"kind": "restart", "session": "s", "brief_tokens": -1, "brief_files": 0, "K_calls": 1},
                        {"kind": "review", "leaf": "l", "verdict": "MAYBE", "findings": [], "later_defects": 0, "late": False}, {"kind": "merge", "child": "c", "leaves": ["a"], "calls_per_leaf": float("nan")}):
            fails(append, small, bad_rec)
        if hasattr(os, "mkfifo"):
            os.mkfifo(os.path.join(store, "fifo.jsonl"))
            try:
                read(os.path.join(store, "fifo.jsonl"))
                raise AssertionError("a FIFO was read as a ledger")
            except profile_mod.ProfileError:
                pass

        # K as restart_overhead.py defines it: calls before the first write to a new path, or a commit
        def asst(mid, *blocks):
            return json.dumps({"type": "assistant", "message": {"id": mid, "content": list(blocks)}})
        tool = lambda name, **inp: {"type": "tool_use", "name": name, "input": inp}   # noqa: E731
        tr = os.path.join(tmp, "t.jsonl")
        lines = [json.dumps({"type": "user", "message": {"content": "Implement the leaf in core/python/ledger.py; the contract is core/profile.schema.json, see https://x.y/a/b. Use colgrep."}}),
                 asst("m1", tool("Read", file_path="/a")), asst("m1", tool("Grep", pattern="x")),   # one call, two records
                 asst("m2", {"type": "text", "text": "thinking"}), asst("m3", tool("Bash", command="ls")),
                 asst("m4", tool("Edit", file_path="/w/new.py")), asst("m5", tool("Bash", command="git commit -m x"))]
        open(tr, "w").write("\n".join(lines) + "\n")
        assert k_calls(tr) == {"K": 3, "progress": "write_new", "calls": 5}, k_calls(tr)
        assert k_calls(tr, seen={"/w/new.py"}) == {"K": 4, "progress": "commit", "calls": 5}, "a path an earlier segment wrote is not progress"
        open(tr, "w").write("\n".join([lines[0], asst("m1", tool("Bash", command="git commit -am y; ls")), asst("m2", tool("Write", file_path="/a"))]) + "\n")
        assert k_calls(tr) == {"K": 0, "progress": "commit", "calls": 2}, "the first call may be the progress: K = 0"
        open(tr, "w").write("\n".join([lines[0], asst("m1", tool("Read", file_path="/a")), asst("m2", tool("Write", file_path="/a"), tool("Bash", command="git commit"))]) + "\n")
        assert k_calls(tr)["progress"] == "write_new" and k_calls(tr)["K"] == 1, "write wins over commit in one call, as in the lab"
        open(tr, "w").write("\n".join([lines[0], asst("m1", tool("Read", file_path="/a"))]) + "\n")
        assert k_calls(tr) == {"K": None, "progress": None, "calls": 1}
        open(tr, "w").write("\n".join(lines) + "\n")
        r1 = file_restart(path, "s1", tr, at=iso(2000))
        assert (r1["K_calls"], r1["brief_files"], r1["brief_basis"]) == (3, 2, "estimated") and r1["brief_tokens"] > 0, r1
        r2 = file_restart(path, "s2", tr, brief_tokens=1234, brief_files=5, at=iso(2001))
        assert (r2["brief_tokens"], r2["brief_files"], r2["brief_basis"]) == (1234, 5, "given")
        fails(file_restart, path, "s2", tr, match="already filed")
        assert file_restart(path, "s2", tr, seen={"/w/new.py"}, segment="resume-1")["K_calls"] == 4
        assert brief_stats("see core/a.py, ~/x/y and b.md (https://a.b/c/d) or e.") == (14, 3)
        try:
            file_restart(path, "s3", os.path.join(tmp, "absent.jsonl"))
            raise AssertionError("missing transcript")
        except profile_mod.ProfileError:
            pass

        # reviews from parsed verdicts, late defects, counts per leaf; merge savings
        file_review(path, "leafA", "prose\nverdict: FIX\nfindings:\n- a: one\n- b: two", at=iso(3000))
        file_review(path, "leafA", "verdict: ACCEPT\n", at=iso(3001))
        file_review(path, "leafB", "verdict: DRIFT\nfindings:\n- c: d", at=iso(3002))
        file_review(path, "leafA", "- x.py: broke later\n- y.py: and this", late=True, at=iso(3003))
        fails(file_review, path, "leafA", "verdict: MAYBE\n", match="not a verdict block")
        fails(file_review, path, "leafA", "no block", match="not a verdict block")
        fails(file_review, path, "leafA", "not a defect line", late=True, match="malformed late")
        rc = review_counts(read(path)[0])
        assert rc["leafA"] == {"reviews": 2, "fix_findings": 2, "other_findings": 0, "late_defects": 2} and rc["leafB"] == {"reviews": 1, "fix_findings": 0, "other_findings": 1, "late_defects": 0}, rc
        mr = merge_saving(path, "child1", ["a", "b", "c"], calls=60, at=iso(3100))
        assert mr["calls_per_leaf"] == 20
        merge_saving(path, "child2", ["a"], transcript=tr, at=iso(3101))
        fails(merge_saving, path, "c", ["a"], match="one of them")
        m = measures(read(path)[0])
        assert m["merge"]["calls_per_leaf_merged"] == 20 and m["merge"]["calls_per_leaf_single"] == 5 and len(m["restarts"]) == 3 and m["reviews"]["leafA"]["late_defects"] == 2

        # the command line reads the same ledger
        lab = os.path.join(tmp, "lab")
        os.makedirs(os.path.join(lab, "__m__"))
        plug = os.path.join(tmp, "plug")
        os.makedirs(plug)
        prof = {"name": "t", "prefix": "t:", "marker": "__m__", "store": "__m__", "scratch": "__m__", "roles": {"w": {"budget_usd": 1, "time_min": 1, "model": "sonnet", "handback_check": "none"}},
                "other_role": {"budget_usd": 1, "time_min": 1, "source": "s"}, "resume_brief": "none_such", "policy": policy}
        json.dump(prof, open(os.path.join(plug, "profile.json"), "w"))
        shutil.copy(os.path.join(HERE, "profile.schema.json") if os.path.exists(os.path.join(HERE, "profile.schema.json")) else os.path.join(HERE, "..", "profile.schema.json"), os.path.join(plug, "profile.schema.json"))
        env = dict(os.environ, CLAUDE_PLUGIN_ROOT=plug)
        cp = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--lab", lab, "merge", "k", "a", "b", "--calls", "10"], env=env, capture_output=True, text=True)
        assert cp.returncode == 0, cp.stderr
        cp = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--lab", lab, "show"], env=env, capture_output=True, text=True)
        assert cp.returncode == 0 and '"calls_per_leaf_merged": 5.0' in cp.stdout, cp.stdout + cp.stderr
        cp = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--lab", lab, "review", "leaf", os.path.join(tmp, "absent")], env=env, capture_output=True, text=True)
        assert cp.returncode == 1 and "Traceback" not in cp.stderr
    print("PASS ledger")


def _utf8_stdio():
    for stream, extra in ((sys.stdin, {}), (sys.stdout, {"newline": "\n"}), (sys.stderr, {"newline": "\n"})):
        try:
            stream.reconfigure(encoding="utf-8", **extra)
        except (AttributeError, ValueError, OSError):
            pass


def main(argv):
    _utf8_stdio()
    if argv == ["--selftest"]:
        selftest()
        return 0
    import argparse
    ap = argparse.ArgumentParser(prog="ledger.py", add_help=True)
    ap.add_argument("--lab", help="the project folder (default: found from the current directory by the profile's marker)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    r = sub.add_parser("restart")
    r.add_argument("session")
    r.add_argument("transcript")
    r.add_argument("--brief-tokens", type=int)
    r.add_argument("--brief-files", type=int)
    r.add_argument("--segment", default="fresh")
    v = sub.add_parser("review")
    v.add_argument("leaf")
    v.add_argument("file")
    v.add_argument("--late", action="store_true")
    m = sub.add_parser("merge")
    m.add_argument("child")
    m.add_argument("leaves", nargs="+")
    m.add_argument("--calls", type=int)
    m.add_argument("--transcript")
    a = ap.parse_args(argv)
    try:
        import handback
        hp = handback.hook_profile()
        if hp["problem"]:
            raise LedgerError("no readable profile.json (CLAUDE_PLUGIN_ROOT): %s" % hp["cause"])
        root = a.lab or handback.lab_root({"cwd": os.getcwd()})
        if not root or not os.path.isdir(os.path.join(root, hp["marker"])):
            raise LedgerError("not inside a project with a %s folder" % hp["marker"])
        path = ledger_path(os.path.join(root, hp["store"]))
        if a.cmd == "show":
            recs, bad = read(path)
            out = {"last": last_pair(recs), "measures": measures(recs), "lines_not_read": bad}
        elif a.cmd == "restart":
            out = file_restart(path, a.session, a.transcript, a.brief_tokens, a.brief_files, segment=a.segment)
        elif a.cmd == "review":
            with open(a.file, encoding="utf-8") as fh:
                out = file_review(path, a.leaf, fh.read(), late=a.late)
        else:
            out = merge_saving(path, a.child, a.leaves, calls=a.calls, transcript=a.transcript)
    except (LedgerError, profile_mod.ProfileError, OSError) as e:
        print("ledger.py: %s" % e, file=sys.stderr)
        return 1
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
