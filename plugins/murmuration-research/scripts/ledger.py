#!/usr/bin/env python3
"""The prediction ledger: what the cost model predicted for a level, what the spend state says it cost, and what the family can measure besides.

Python standard library only.

    ledger.py --selftest                                   check the ledger on temporary labs
    ledger.py [--lab DIR] show                              the last prediction against its actuals, and the measures so far
    ledger.py [--lab DIR] restart SESSION TRANSCRIPT [--brief-tokens N] [--brief-files N] [--segment NAME]
    ledger.py [--lab DIR] review LEAF FILE [--late]         file the verdict block of FILE (verdict.py's format); --late files a defect found after the merge, one finding per line `- area: defect`
    ledger.py [--lab DIR] merge CHILD LEAF... --calls N | --transcript FILE

The ledger is `<store>/ledger.jsonl`, one JSON object per line, append-only: nothing here rewrites or removes a line. Five record kinds:

    predict  {kind, id, level, at, model, model_version, policy_digest, policy, prices, topology, prediction, compared}
    close    {kind, id, level, at, model_version, actual, unpredicted_usd, excluded, ratio, interval, inside, missing_agents, unpredicted_agents, partial, partial_agents, notes, drift, notice}
    restart  {kind, session, at, brief_tokens, brief_tokens_basis, brief_files, brief_files_basis, K_calls, ...}   (a basis is `given` or `estimated`, per figure)
    review   {kind, leaf, at, verdict, findings, later_defects, late}
    merge    {kind, child, at, leaves, calls_per_leaf, ...}

`level` ties a predict to its close. A level is predicted once and closed once: a second predict or close of a level is refused, a close with no predict is refused.
The prediction is recorded as the model gave it, with the model's name and a digest of its code and fixtures (`model_version`) and the policy with the source of every entry.
The interval is never widened, narrowed or tuned here; the v0 interval assumes full correlation and is wide (port report, "The predict interval").

Actuals are USD only (the spend state holds no token flows): per agent, what `used` in `<store>/harness.jsonl` gained during the agent's runs after the prediction (`used` carries over a resume).
Sessions the hooks do not track (the lead's own, `tracked: false`, and role `main`) are left out of the comparison and listed in `excluded` with the reason: the interval compared is the sum of the tracked
sessions' own bounds (`compared`), and equals the model's interval when every session is tracked. The decision compares only the agents a predicted session matches: an agent matches a session when its role equals the session's role AND the session's label is its leaf (from the registry's
`agents.jsonl`, joined by agent id; the path or its last component, the slug), its name, its type or the type after the prefix (a session with no label is labelled by its role). A leaf's implementer and reviewer therefore take their own sessions. Spend of an agent no session matches
is reported on its own (`unpredicted_usd`, `unpredicted_agents`), never added to the actual and never attributed to a parameter. A tracked session no agent matches is a `missing_agent`; an agent still running at
close makes the close `partial`. Interval edges are inclusive. The model's name and digest are compared again at close: when the model changed since the prediction, the inside or outside call stands (the
stored interval) but no attribution or advice is given. A prediction with no planned session has no interval and so no verdict (`inside` null).

A close outside the interval raises a drift notice: the model, the parameter with the largest share of the miss (for cache_rule_v0, each calibrated parameter taken alone to its
bound), and the advice to re-measure or swap `policy.cost_model`. Where it goes comes from the profile's `resume_brief`, not the plugin's name: a provider module
`drift_notice_<resume_brief>` beside this file files it (the research plugin ships one that writes a puzzle); with none, the notice is in the close record and `status`. The notice is filed after the close has passed its checks, under the ledger lock, so a level
raises one notice however many closes race. The ledger is opened without following symlinks and must lie inside its store; over CAP bytes an append is refused (no rotation in v0).
"""
import sys

sys.dont_write_bytecode = True
import datetime  # noqa: E402
import errno  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import stat  # noqa: E402
import subprocess  # noqa: E402
import uuid  # noqa: E402

try:
    import fcntl
except ImportError:   # Windows
    fcntl = None
    import msvcrt
import time  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)   # `python3 -I` does not put the script's folder on the path
import build_manifest  # noqa: E402
import profile as profile_mod  # noqa: E402
import verdict as verdict_mod  # noqa: E402

LEDGER = "ledger.jsonl"
LOG = "harness.jsonl"
KINDS = ("predict", "close", "restart", "review", "merge")
CAP = 1 << 25              # bytes of the ledger or of the harness log read at once; over it is an error, never a silent cut
TRANSCRIPT_CAP = 1 << 26   # bytes of one transcript read for K
USAGE_TIMEOUT = 60         # seconds `murmuration usage` may take
LEVEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
WRITE_TOOLS = ("Write", "Edit", "NotebookEdit", "MultiEdit")   # the tools whose use counts as progress when K is counted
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
    """The record, or LedgerError naming the first field that does not fit the record format."""
    def need(ok, what):
        if not ok:
            raise LedgerError("%s record: %s" % (rec.get("kind") if isinstance(rec, dict) else type(rec).__name__, what))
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
        need(all(isinstance(rec.get(x), list) for x in ("missing_agents", "unpredicted_agents", "partial_agents", "excluded", "notes")) and isinstance(rec.get("partial"), bool) and rec["partial"] == bool(rec["partial_agents"] or rec["missing_agents"]),
             "missing_agents, unpredicted_agents, partial_agents, excluded, notes and partial are required, partial being whether an agent is missing or still running")
        need(finite(rec.get("unpredicted_usd")) and isinstance(rec.get("model_version"), str) and rec["model_version"], "unpredicted_usd and model_version are required")
        need((rec["inside"] is False) == isinstance(rec.get("drift"), dict), "a close outside the interval carries `drift`, and only then")
    elif k == "restart":
        strs(("session",))
        need(all(rec.get(x) is None or count(rec[x]) for x in ("brief_tokens", "brief_files", "K_calls")), "brief_tokens, brief_files and K_calls are counts or null")
        need(all(rec.get(x) in (None, "given", "estimated") for x in ("brief_tokens_basis", "brief_files_basis")), "a brief figure's basis is `given` or `estimated`")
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


def guard(path):
    """The ledger is not followed through a link and lies inside its store (the folder it is in, symlinks resolved): LedgerError otherwise."""
    if os.path.islink(path):
        raise LedgerError("%s is a symlink; the ledger is never read or written through a link" % path)
    real, store = os.path.realpath(path), os.path.realpath(os.path.dirname(path) or ".")
    if os.path.dirname(real) != store:
        raise LedgerError("%s resolves outside its store %s" % (path, store))


def _read_nofollow(path, cap):
    """The bytes of the ledger, opened without following a link (the open and the regular-file check are on one descriptor); over `cap` is a ProfileError, as for every capped read."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0))
    except OSError as e:
        if e.errno == getattr(errno, "ELOOP", -1):
            raise LedgerError("%s is a symlink; the ledger is never read or written through a link" % path)
        raise profile_mod.ProfileError("cannot read %s: %s" % (path, e.strerror or e))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise profile_mod.ProfileError("%s is not a regular file" % path)
        chunks, got = [], 0
        while got <= cap:
            chunk = os.read(fd, min(1 << 16, cap + 1 - got))
            if not chunk:
                break
            chunks.append(chunk)
            got += len(chunk)
    finally:
        os.close(fd)
    if got > cap:
        raise profile_mod.ProfileError("%s is over the %d byte cap" % (path, cap))
    return b"".join(chunks)


def read(path, cap=CAP):
    """([record], bad): the records of the ledger in file order and the number of lines that are not a record (a torn line stays in the file, is never mended, and is not counted as a record).
    A missing ledger is empty; one over `cap`, a symlink, or not a regular file, is an error."""
    if not os.path.lexists(path):
        return [], 0
    guard(path)
    recs, bad = [], 0
    for raw in _read_nofollow(path, cap).split(b"\n"):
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


def append(path, rec, finish=None):
    """Validate `rec` and append it as one line; returns what was written (`at` filled in). Refused: a second predict or close of one level, a close with no predict (or with another id), a second restart of one
    (session, segment), a second merge of one child, an append that would take the ledger over CAP bytes (nothing is rotated in v0: archive the file), a ledger that is a symlink or outside its store. Checked under
    the lock, against the whole ledger, so two writers cannot both pass.
    `finish(rec, recs)`, when given, builds the record under the lock once the level checks have passed (`rec` is then a stub: kind, level, at) and returns the whole record, which is validated and checked again;
    a close computes its verdict and files its drift notice there, so only a close that is accepted files one. What is raised there writes nothing."""
    rec = dict(rec)
    rec.setdefault("at", now())
    if not finish:
        validate(rec)
    guard(path)
    with _Lock(path):
        recs, _ = read(path)
        for stage in (1, 2):
            k = rec["kind"]
            if k == "predict" and last(recs, "predict", rec["level"]):
                raise LedgerError("level %r is already predicted; predict a re-plan under a new level id" % rec["level"])
            if k == "close":
                pred = last(recs, "predict", rec["level"])
                if not pred:
                    raise LedgerError("level %r has no prediction to close" % rec["level"])
                if last(recs, "close", rec["level"]):
                    raise LedgerError("level %r is already closed; a level closes once" % rec["level"])
                if rec.get("id", pred["id"]) != pred["id"]:
                    raise LedgerError("close id %s is not the prediction's %s" % (rec["id"], pred["id"]))
            if k == "restart" and any(r["kind"] == "restart" and r["session"] == rec["session"] and r.get("segment") == rec.get("segment") for r in recs):
                raise LedgerError("a restart of session %r (segment %r) is already filed" % (rec["session"], rec.get("segment")))
            if k == "merge" and any(r["kind"] == "merge" and r["child"] == rec["child"] for r in recs):
                raise LedgerError("a merge of child %r is already filed" % rec["child"])
            if stage == 1:
                if not finish:
                    break
                rec = validate(finish(dict(rec), recs))
        line = dumps(rec) + "\n"
        size = os.stat(path).st_size if os.path.lexists(path) else 0
        if size + len(line.encode("utf-8")) + 1 > CAP:
            raise LedgerError("ledger %s is %d bytes and this record would take it over the %d byte (%d MiB) cap: nothing more is appended and nothing is rotated in v0; archive the file and start a new one" % (path, size, CAP, CAP >> 20))
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o644)
        try:
            torn = os.fstat(fd).st_size > 0 and _read_nofollow(path, CAP + (1 << 20))[-1:] != b"\n"   # a crashed writer left half a line: start a new one, keep the old bytes
            os.write(fd, (("\n" if torn else "") + line).encode("utf-8"))
        finally:
            os.close(fd)
    return rec


def full_notice(path, margin=1 << 20):
    """A warning text when the ledger is within `margin` bytes of the cap (appends are then about to be refused), else ''. Never raises."""
    try:
        size = os.stat(path).st_size
    except OSError:
        return ""
    if size + margin <= CAP:
        return ""
    return "The ledger %s holds %d of its %d bytes: at the cap every append is refused (no rotation in v0). Archive it and start a new file." % (path, size, CAP)


# ------------------------------------------------------------------ predict

def model_version(model, folder=None):
    """A digest of the cost model's code and fixtures (every .py except the selftest, and every .json: the calibration and the simulator's numbers), so a changed model is a changed version even where
    its name is not."""
    h = hashlib.sha256()
    folder = folder or os.path.join(HERE, "cost_model")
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
    """Run the model the policy selects, file the `predict` record and return it. `topology` is cost_model's, and each session may add `label` (what the agent is called: its leaf, its name, its type or the type after the prefix; default
    the session's role; the agent must also be of the session's role to match) and `tracked` (False for a session the spend hooks do not see; default: False for role `main`)."""
    import cost_model
    if not isinstance(level, str) or not LEVEL.match(level):
        raise LedgerError("level must match %s" % LEVEL.pattern)
    pred = cost_model.predict.predict(topology, policy, prices)
    flows = lambda f: {k: getattr(f, k) for k in "urwy"}   # noqa: E731
    sessions = topology["sessions"]
    per = [{"role": s.role, "label": label(t), "tracked": tracked(t), "n_calls": s.n_calls, "planned": s.planned, "usd": s.usd, "usd_low": s.usd_low, "usd_high": s.usd_high, "flows": flows(s.flows),
            "calibrated_as": s.calibrated_as, "basis": s.basis, "calibration_source": s.source}
           for s, t in zip(pred.per_session, sessions)]
    sel = [p for p in per if p["tracked"]]
    if all(p["tracked"] for p in per):
        cmp_iv = list(pred.interval) if pred.interval else None
    else:   # the model's interval holds the lead's own session too; compare like with like, with the model's own per-session bounds
        cmp_iv = [sum(p["usd_low"] for p in sel), sum(p["usd_high"] for p in sel)] if any(p["planned"] for p in sel) else None
    rec = {"kind": "predict", "id": "p-" + uuid.uuid4().hex[:12], "level": level, "model": pred.model, "model_version": model_version(pred.model), "policy_digest": digest(policy), "policy": policy,
           "prices": prices, "topology": topology,
           "prediction": {"per_session": per, "total": pred.total, "interval": list(pred.interval) if pred.interval else None, "assumptions": pred.assumptions},
           "compared": {"interval": cmp_iv, "sessions": [p["label"] for p in sel]},
           "calibration": {p["role"]: {"value": p["calibrated_as"], "basis": p["basis"], "source": p["calibration_source"]} for p in per}}
    if at:
        rec["at"] = at
    return append(path, rec)


# ------------------------------------------------------------------ actuals and drift

AT_WORK = ("start", "note", "raise", "stop", "halt", "deny")   # the log's lines that only an agent at work causes; others (`named`, `leaf_report_unchecked`) can follow its `end`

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


def query_usage(store, since=None, read_only=False):
    """What `murmuration usage` answers for `store`, from the ISO time `since` when given: the one place in the scripts that calls it. {"unavailable": why} when it cannot be had.
    `read_only` keeps the query from writing the store."""
    exe = build_manifest.host_binary(build_manifest.PLUGIN_ROOT)
    argv = [exe, "usage", "--store", store] + (["--since", since] if since else []) + (["--read-only"] if read_only else [])
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=USAGE_TIMEOUT)
        if p.returncode:
            return {"unavailable": "%s exited %d: %s" % (exe, p.returncode, p.stderr.decode("utf-8", "replace").strip()[:500])}
        out = json.loads(p.stdout.decode("utf-8"))
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return {"unavailable": "%s: %s" % (exe, e)}
    return out if isinstance(out, dict) and out.get("format") == 2 else {"unavailable": "%s answered in another format: it does not match these scripts" % exe}


def role_of(store, aid):
    path = os.path.join(store, ".harness", "state", "%s.json" % aid)
    if not os.path.lexists(path):   # a state of 0.5.0
        path = os.path.join(store, ".harness", "%s.json" % aid)
    try:
        st = json.loads(profile_mod.read_capped(path, 1 << 16).decode("utf-8-sig"))
    except (ValueError, profile_mod.ProfileError):
        return None
    return st.get("role") if isinstance(st, dict) and isinstance(st.get("role"), str) else None


def leaves_of(store):
    """{agent_id: leaf} from `<store>/agents.jsonl`, the registry's file: the last line of an id counts (the registry completes a line by appending it again). {} when the file is missing or unreadable.
    The spend log carries no leaf; the registry is where the brief's `leaf:` line is kept."""
    path = os.path.join(store, "agents.jsonl")
    if not os.path.lexists(path):
        return {}
    try:
        data = profile_mod.read_capped(path, CAP)
    except profile_mod.ProfileError:
        return {}
    out = {}
    for raw in data.split(b"\n"):
        try:
            r = json.loads(raw.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(r, dict) and isinstance(r.get("id"), str):
            out[r["id"]] = r["leaf"] if isinstance(r.get("leaf"), str) and r["leaf"] else None
    return out


def actuals(store, since, agents=None):
    """[{agent_id, name, type, role, leaf, usd, runs, running}] for the agents the log shows after `since` (an ISO time). The log's `used` is the agent's spend since its first start, carried over every resume
    (a `start` with `base_usd` opens a new count), so a run (a `start` begins one) costs what `used` gained during it, and an agent's spend is the sum over its runs that began at or after `since`.
    `running` is an agent with a sign of work after its last `end` since then: its spend is partial. `agents` limits it to those ids; one with no run after `since` comes back with usd 0 and runs 0.
    Sorted by first start."""
    t0 = when(since)
    recs, _ = read_log(store)
    runs = {}
    for r in recs:
        aid = r.get("agent_id")
        if not isinstance(aid, str):
            continue
        a = runs.setdefault(aid, {"name": None, "type": None, "runs": [], "used": 0.0, "running": False})
        for k in ("name", "type"):
            if isinstance(r.get(k), str):
                a[k] = r[k]
        event, new = r.get("event"), when(r["t"]) >= t0
        if event == "start":
            if "base_usd" in r:
                a["used"] = 0.0
            if new:
                a["runs"].append({"t": r["t"], "usd": 0.0})
        if finite(r.get("used")):
            if a["runs"] and new:
                a["runs"][-1]["usd"] += max(0.0, r["used"] - a["used"])
            a["used"] = r["used"]
        if a["runs"] and new and (event == "end" or event in AT_WORK):
            a["running"] = event != "end"
    out, leaf = [], leaves_of(store)
    for aid, a in runs.items():
        if (agents is not None and aid not in agents) or (agents is None and not a["runs"]):
            continue
        out.append({"agent_id": aid, "name": a["name"], "type": a["type"], "role": role_of(store, aid), "leaf": leaf.get(aid), "usd": round(sum(x["usd"] for x in a["runs"]), 6), "runs": len(a["runs"]),
                    "running": a["running"], "first": a["runs"][0]["t"] if a["runs"] else ""})
    for aid in sorted((agents or set()) - {x["agent_id"] for x in out}):
        out.append({"agent_id": aid, "name": None, "type": None, "role": None, "leaf": leaf.get(aid), "usd": 0.0, "runs": 0, "running": False, "first": ""})
    out.sort(key=lambda x: (x["first"], x["agent_id"]))
    for x in out:
        del x["first"]
    return out


def agent_role(agent):
    """The role of an agent record: the spend state's `role`, else the type after the plugin's prefix (`x:implementer` is `implementer`; `Explore` is `Explore`)."""
    return agent.get("role") or (agent.get("type") or "").split(":")[-1] or None


def names_of(agent):
    """What a label may call an agent: its leaf (from the registry) as written, or the leaf's last path component (its slug: `leaf.py` names a leaf's worktree by it), its name, its type, or the type
    after the prefix."""
    t, leaf = agent.get("type") or "", agent.get("leaf") or ""
    slug = leaf.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return {x for x in (leaf, slug, agent.get("name"), t, t.split(":")[-1]) if x}


def answers(session, agent):
    """A predicted session `(role, label)` is answered by an agent of that role the label calls: the role AND (the label is the role, or one of `names_of`). The role alone is too coarse (a
    leaf's implementer and its reviewer share the leaf); the label alone is too loose (an agent of another role could claim it)."""
    role, lb = session
    return agent_role(agent) == role and (lb == role or lb in names_of(agent))


def match_agents(sessions, agents):
    """(missing, matched, unpredicted): each session `(role, label)` takes the first unclaimed agent that answers to it (see `answers`). Labels left over are `missing` (names), the agents that took
    one are `matched` (records) and the agents left over are `unpredicted` (records)."""
    free = list(agents)
    missing, matched = [], []
    for session in sessions:
        hit = next((a for a in free if answers(session, a)), None)
        if hit:
            free.remove(hit)
            matched.append(hit)
        else:
            missing.append(session[1])
    return missing, matched, free


def evaluate(pred, agents):
    """The close's verdict on `pred` (a predict record) for what `agents` spent: {actual_usd, interval, inside, ratio, missing_agents, unpredicted_agents, unpredicted_usd, partial_agents, partial, miss}.
    The call inside or outside compares the agents a predicted session matches, and only those; spend of an agent no session names is `unpredicted_usd` on its own, never in `actual_usd` and never
    attributed to a parameter. Edges are inclusive. `partial_agents` are matched agents still running, `partial` is any of those or a predicted agent that is missing (the actual is a lower bound). `miss` is None
    inside or without an interval, else {side: above|below, usd: distance to the nearest edge}."""
    iv = pred["compared"]["interval"]
    missing, matched, unpredicted = match_agents([(p["role"], p["label"]) for p in pred["prediction"]["per_session"] if p["tracked"]], agents)
    actual = sum(a["usd"] for a in matched)
    if not finite(actual) or actual < 0:
        raise LedgerError("the actual cost must be a finite number >= 0, got %r" % (actual,))
    point = sum(p["usd"] for p in pred["prediction"]["per_session"] if p["tracked"])
    inside = None if iv is None else bool(iv[0] <= actual <= iv[1])
    miss = None
    if inside is False:
        above = actual > iv[1]
        miss = {"side": "above" if above else "below", "usd": round(actual - iv[1] if above else iv[0] - actual, 6)}
    partial_agents = [a["agent_id"] for a in matched if a.get("running")]
    return {"actual_usd": actual, "interval": iv, "inside": inside, "ratio": (actual / point) if point > 0 else None, "missing_agents": missing, "unpredicted_agents": [a["agent_id"] for a in unpredicted],
            "unpredicted_usd": sum(a["usd"] for a in unpredicted), "partial_agents": partial_agents, "partial": bool(missing or partial_agents), "miss": miss, "matched": matched}


def shares_cache_rule_v0(pred, side):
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


ATTRIBUTION = {"cache_rule_v0": shares_cache_rule_v0}


def excluded_of(pred):
    """[{label, why}] for the sessions the comparison leaves out: the ones the spend hooks cannot see (the lead's own)."""
    return [{"label": p["label"], "why": "the spend log covers subagents only, so the lead's own session (%s) is not in the actual or in the compared interval" % p["role"]}
            for p in pred["prediction"]["per_session"] if not p["tracked"]]


def coverage_text(ev, excluded):
    """The sentences that say what the comparison does not cover, shared by every notice."""
    parts = []
    if excluded:
        parts.append("Not compared: %s." % "; ".join("%s (%s)" % (x["label"], x["why"]) for x in excluded))
    if ev["unpredicted_agents"]:
        parts.append("Unpredicted spend, reported apart and not in the actual or the attribution: USD %.2f by %s." % (ev["unpredicted_usd"], ", ".join(ev["unpredicted_agents"])))
    if ev["missing_agents"]:
        parts.append("Predicted but absent: %s." % ", ".join(ev["missing_agents"]))
    if ev["partial_agents"]:
        parts.append("Partial: still running at close, so its spend so far only: %s." % ", ".join(ev["partial_agents"]))
    if ev["partial"]:
        parts.append("The actual is a lower bound.")
    return parts


def notice_text(pred, level, ev, shares, excluded, version_now):
    iv = ev["interval"]
    head = "Cost drift on level %s: the actual USD %.2f of the predicted agents is %s the predicted interval [%.2f, %.2f] (model %s; point %.2f, ratio %s)." % (
        level, ev["actual_usd"], ev["miss"]["side"], iv[0], iv[1], pred["model_version"], sum(p["usd"] for p in pred["prediction"]["per_session"] if p["tracked"]), "%.2f" % ev["ratio"] if ev["ratio"] is not None else "n/a")
    parts = [head]
    if version_now != pred["model_version"]:
        parts.append("The model changed between predict and close (%s, now %s): the call above uses the interval stored with the prediction, and there is no attribution or advice, since the current model is not the one that predicted." % (
            pred["model_version"], version_now))
    else:
        if shares:
            parts.append("Parameter with the largest share of the miss: %s (%s)." % (next(iter(shares)), ", ".join("%s %.0f%%" % (k, 100 * v) for k, v in shares.items())))
        else:
            parts.append("No parameter attribution: the model %s has none, or no planned session moved." % pred["model"])
    parts += coverage_text(ev, excluded)
    proxies = sorted({"%s (as %s)" % (p["label"], p["calibrated_as"]) for p in pred["prediction"]["per_session"] if p["tracked"] and p.get("basis") == "unmeasured"})
    if proxies:
        parts.append("Predicted through unmeasured proxies: %s. An unmeasured calibration is a reason to measure that role, not to tune the model." % ", ".join(proxies))
    if version_now == pred["model_version"]:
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
    """Close `level`: the spend of its agents from the spend state, the verdict on the matched agents against the stored interval, a drift notice when outside, then the `close` record (returned).
    The agents are `agents` (ids) or, when None, the agents that started after the prediction; that is refused while another level is open, because two levels cannot share the log.
    All of it runs under the ledger lock after the level checks, and the notice is filed only after the close is accepted, so racing closes give one close and one notice. When the model's name or digest at
    close differs from the one that predicted, the verdict stands but nothing is attributed or advised, and the notice and `notes` say so."""
    def finish(rec, recs):
        pred = last(recs, "predict", level)
        if agents is None:
            others = [r["level"] for r in recs if r["kind"] == "predict" and r["level"] != level and not last(recs, "close", r["level"])]
            if others:
                raise LedgerError("levels %s are open besides %r: name the agents of this level (`agents`), the log cannot tell whose they are" % (", ".join(map(repr, others)), level))
        got = actuals(store, pred["at"], None if agents is None else set(agents))
        ev = evaluate(pred, got)
        now_version = model_version(pred["model"])
        excl = excluded_of(pred)
        notes = []
        if now_version != pred["model_version"]:
            notes.append("the model changed between predict (%s) and close (%s): the verdict uses the stored interval; no attribution, no advice" % (pred["model_version"], now_version))
        if excl:
            notes.append("main thread excluded: %s" % excl[0]["why"])
        if ev["partial_agents"]:
            notes.append("agents still running at close: %s" % ", ".join(ev["partial_agents"]))
        rec.update({"id": pred["id"], "model_version": now_version, "actual": {"usd": ev["actual_usd"], "per_agent": [a for a in got]}, "unpredicted_usd": ev["unpredicted_usd"], "excluded": excl,
                    "ratio": ev["ratio"], "interval": ev["interval"], "inside": ev["inside"], "missing_agents": ev["missing_agents"], "unpredicted_agents": ev["unpredicted_agents"],
                    "partial": ev["partial"], "partial_agents": ev["partial_agents"], "notes": notes, "notice": None})
        if ev["inside"] is False:
            shares = ATTRIBUTION.get(pred["model"], lambda *_: {})(pred, ev["miss"]["side"]) if now_version == pred["model_version"] else {}
            text = notice_text(pred, level, ev, shares, excl, now_version)
            rec["drift"] = {"side": ev["miss"]["side"], "miss_usd": ev["miss"]["usd"], "parameter": next(iter(shares), None), "shares": shares, "text": text, "channel": "ledger"}
            mod = provider(profile)
            if mod and root:
                filed = mod.file_notice(root, level, text)
                rec["drift"]["channel"] = filed["channel"]
                rec["notice"] = filed
        return rec
    stub = {"kind": "close", "level": level}
    if at:
        stub["at"] = at
    return append(path, stub, finish=finish)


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

SEGMENT_TRIGGERS = ("meta", "peer_message", "task_notification", "user_prompt", "peer_subagent_handback", "scheduled", "host_synthetic")   # the causes that start a new segment


def _trigger_of(user, first):
    """The cause of the call that answers `user` (a user record), classified as the lab's ledger schema does, first match wins; `first` says it is the first user record of a subagent file."""
    content = user.get("message", {}).get("content") if isinstance(user.get("message"), dict) else None
    origin = user.get("origin") if isinstance(user.get("origin"), dict) else {}
    turn = user.get("turnOrigin")
    if user.get("isCompactSummary"):
        return "compaction_summary"
    if isinstance(content, list) and content and isinstance(content[0], dict) and content[0].get("type") == "tool_result":
        return "tool_result"
    if origin.get("kind") == "peer":
        return "peer_subagent_handback" if str(origin.get("body", "")).startswith("[Subagent hand-back]") else "peer_message"
    if origin.get("kind") == "task-notification" or turn == "task_notification":
        return "task_notification"
    if turn in ("scheduled", "host_synthetic", "auto_continuation"):
        return turn
    if first:
        return "spawn_prompt"
    if origin.get("kind") == "human" or turn in ("human", "sdk"):
        return "user_prompt"
    return "meta" if user.get("isMeta") else "user_prompt"   # the lab files a plain user record with no origin as `other` (a cause that starts no segment); here it is a prompt


def calls_of(transcript, cap=TRANSCRIPT_CAP):
    """[{trigger, tools, files, commit}] per API call of a Claude Code transcript. The assistant records of one message id are one call, in order of first appearance. `trigger` is
    the cause (see _trigger_of: the user record the call answers, found up the parent chain past attachments and system records); `tools` is whether the call used a tool; `files` are the paths of its Write,
    Edit, NotebookEdit and MultiEdit blocks; `commit` is a Bash block whose command contains `git commit`. The first call after a compaction boundary (it re-reads the summary) is left out, as the lab leaves
    out `is_compaction`. Only lines that start `{"parentUuid"` are read, as in the lab."""
    by, calls, order, agentic, first_user, compact = {}, {}, [], False, None, False
    for raw in profile_mod.read_capped(transcript, cap).decode("utf-8", "replace").split("\n"):
        if not raw.startswith('{"parentUuid"'):
            continue
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(r, dict):
            continue
        t = r.get("type")
        if isinstance(r.get("uuid"), str) and t in ("user", "assistant", "attachment", "system"):
            by[r["uuid"]] = r
        agentic = agentic or bool(r.get("agentId"))
        if t == "system" and r.get("subtype") == "compact_boundary":
            compact = True
        elif t == "user" and first_user is None:
            first_user = r.get("uuid")
        elif t == "assistant":
            m = r.get("message")
            mid = m.get("id") if isinstance(m, dict) else None
            if not mid:
                continue
            if mid not in calls:
                cur, hops = by.get(r.get("parentUuid")), 0
                while cur is not None and cur.get("type") in ("attachment", "system") and hops < 100000:
                    cur, hops = by.get(cur.get("parentUuid")), hops + 1
                if cur is None:
                    trig = "spawn_prompt" if agentic else "root"
                elif cur.get("type") == "assistant":
                    trig = "continuation"
                else:
                    trig = _trigger_of(cur, agentic and cur.get("uuid") == first_user)
                calls[mid] = {"trigger": trig, "tools": False, "files": set(), "commit": False, "compaction": compact}
                compact = False
                order.append(mid)
            e = calls[mid]
            for b in m.get("content") if isinstance(m.get("content"), list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    e["tools"] = True
                    i = b.get("input") if isinstance(b.get("input"), dict) else {}
                    if b.get("name") in WRITE_TOOLS:
                        e["files"].add(i.get("file_path") or i.get("notebook_path") or "?")
                    elif b.get("name") in ("Bash", "bash") and "git commit" in (i.get("command") or ""):
                        e["commit"] = True
    return [{k: calls[m][k] for k in ("trigger", "tools", "files", "commit")} for m in order if not calls[m]["compaction"]]


def segments(calls, seen=()):
    """The segments of one worker's calls (as calls_of returns them, compaction calls out), with their K: a segment starts at the first call and at a call that a resume cause
    (SEGMENT_TRIGGERS) opened after a call that used no tool, that is, after the worker stopped to wait. K is the 0-based index, in its segment, of the first call that writes a path no earlier segment of the worker
    touched (`seen` adds paths known from elsewhere) or commits; None when the segment ends first: it is censored, never a fresh start. Rows: {seg, kind (fresh, resume_fix on meta or peer_message, else resume_wake),
    trigger, seg_calls, prev_calls, K, prog_type, prev_files}."""
    segs = []
    for i, c in enumerate(calls):
        if i == 0 or (c["trigger"] in SEGMENT_TRIGGERS and not calls[i - 1]["tools"]):
            segs.append([])
        segs[-1].append(c)
    seen, prev, out = set(seen), 0, []
    for si, sg in enumerate(segs):
        k, pt, nf = None, "", set()
        for j, c in enumerate(sg):
            if k is None:
                if c["files"] - seen:
                    k, pt = j, "write_new"
                elif c["commit"]:
                    k, pt = j, "commit"
            nf |= c["files"]
        out.append({"seg": si + 1, "kind": "fresh" if si == 0 else ("resume_fix" if sg[0]["trigger"] in ("meta", "peer_message") else "resume_wake"), "trigger": sg[0]["trigger"], "seg_calls": len(sg),
                    "prev_calls": prev, "K": k, "prog_type": pt, "prev_files": len(seen)})
        seen |= nf
        prev = len(sg)
    return out


def k_calls(transcript, seen=()):
    """{K, progress, calls, segments}: K of the transcript's first segment (a fresh start: the calls before its first progress, see `segments`), the kind of progress (write_new or commit), the calls in that segment
    and the number of segments. K is None, and `progress` None, when the segment ends (at the next user prompt or wake-up) with no progress: the start is censored at `calls`."""
    sg = segments(calls_of(transcript), seen)
    if not sg:
        return {"K": None, "progress": None, "calls": 0, "segments": 0}
    f = sg[0]
    return {"K": f["K"], "progress": f["prog_type"] or None, "calls": f["seg_calls"], "segments": len(sg)}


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
    """File the `restart` record of one fresh start (a worker's first segment, or a hand-off's successor): K_calls from its transcript (see `segments`), joined to the length of its brief in tokens and the number of
    files the brief names. A figure not given is estimated from the transcript's first user message; each figure carries its own basis (`brief_tokens_basis`, `brief_files_basis`: given or estimated), so a record
    that mixes the two says which is which. Returns the record."""
    k = k_calls(transcript, seen)
    tb = fb = "given"
    if brief_tokens is None or brief_files is None:
        t, f = brief_stats(first_user_text(transcript))
        if brief_tokens is None:
            brief_tokens, tb = t, "estimated"
        if brief_files is None:
            brief_files, fb = f, "estimated"
    rec = {"kind": "restart", "session": session, "segment": segment, "brief_tokens": brief_tokens, "brief_tokens_basis": tb, "brief_files": brief_files, "brief_files_basis": fb,
           "K_calls": k["K"], "progress": k["progress"], "calls": k["calls"]}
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

    def run_agent(store, aid, name, typ, t, used, end=True, resumed=False):
        """one run, as the budget hook logs it: a start at t (seconds after the epoch below), with `base_usd` unless resumed, records whose `used` runs on from the agent's earlier runs, then its end unless it is still running"""
        base = datetime.datetime(2026, 12, 17, 10, 0, 0).astimezone()
        iso = lambda s: (base + datetime.timedelta(seconds=s)).isoformat(timespec="milliseconds")   # noqa: E731
        log(store, dict({"t": iso(t), "event": "start", "agent_id": aid, "name": name, "type": typ}, **({"resumed": True} if resumed else {"base_usd": 0.0})))
        for i, u in enumerate(used):
            log(store, {"t": iso(t + 1 + i), "event": "note", "agent_id": aid, "name": name, "type": typ, "used": u})
        if end:
            log(store, {"t": iso(t + 1 + len(used)), "event": "end", "agent_id": aid, "name": name, "type": typ, "used": used[-1] if used else 0.0})

    T0 = datetime.datetime(2026, 12, 17, 10, 0, 0).astimezone()
    iso = lambda s: (T0 + datetime.timedelta(seconds=s)).isoformat(timespec="milliseconds")   # noqa: E731

    with tempfile.TemporaryDirectory() as tmp:
        store = os.path.join(tmp, "store")
        os.makedirs(store)
        path = ledger_path(store)
        topo = {"sessions": [{"role": "main", "n": 30}, {"role": "implementer", "n": 40}, {"role": "reviewer", "n": 20}]}

        # predict: the model's output as it is, name and version, the policy with its sources, the interval untouched
        p = predict_level(path, "L1", topo, policy, prices, at=iso(0))
        want = cost_model.predict.predict(topo, policy, prices)
        assert p["model"] == "cache_rule_v0" and p["model_version"].startswith("cache_rule_v0+sha256:") and p["policy"] == policy and all("source" in v for v in p["policy"].values())
        assert p["prediction"]["interval"] == list(want.interval) and p["prediction"]["total"]["usd"] == want.total["usd"], "the interval is recorded as the model gave it"
        sel = [s for s in p["prediction"]["per_session"] if s["tracked"]]
        assert [s["role"] for s in sel] == ["implementer", "reviewer"] and [s["calibrated_as"] for s in sel] == ["general-purpose", "spec-verifier"] and p["compared"]["sessions"] == ["implementer", "reviewer"]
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
        two = lambda total: [ag(total / 2, "x:implementer", "a"), ag(total / 2, "x:reviewer", "b")]   # noqa: E731
        for actual, inside, side in ((lo, True, None), (hi, True, None), ((lo + hi) / 2, True, None), (lo - 1e-6, False, "below"), (hi + 1e-6, False, "above"), (0.0, False, "below")):
            ev = evaluate(p, two(actual))
            assert ev["inside"] is inside and (ev["miss"] or {}).get("side") == side and not ev["missing_agents"] and not ev["partial"] and ev["actual_usd"] == actual, (actual, ev)
        ev = evaluate(p, two((lo + hi) / 2)[:1])
        assert ev["missing_agents"] == ["reviewer"] and ev["partial"] and ev["actual_usd"] == (lo + hi) / 4, "a missing agent is reported and makes the actual partial"
        # the decision compares the matched agents only: spend of an agent no session names is reported apart, in no total and in no attribution
        ev = evaluate(p, two(hi) + [ag(5 * hi, "Explore", "c")])
        assert ev["inside"] is True and ev["actual_usd"] == hi and ev["unpredicted_agents"] == ["c"] and ev["unpredicted_usd"] == 5 * hi and not ev["missing_agents"] and not ev["partial"], ev
        ev = evaluate(p, two(hi) + [dict(ag(1, "x:scout", "r"), running=True)])
        assert ev["partial_agents"] == [] and not ev["partial"], "an unpredicted agent still running does not make the comparison partial"
        ev = evaluate(p, [dict(ag(hi / 2, "x:implementer", "a"), running=True), ag(hi / 2, "x:reviewer", "b")])
        assert ev["partial_agents"] == ["a"] and ev["partial"] and not ev["missing_agents"]
        fails(evaluate, p, [ag(float("nan"), "x:implementer", "a")], match="finite")
        assert evaluate(p, [])["missing_agents"] == ["implementer", "reviewer"]

        # close inside: planted actuals from the spend state, no notice, no drift
        mid_each = (lo + hi) / 4
        run_agent(store, "a1", "impl-1", "x:implementer", 10, [mid_each / 2, mid_each])
        run_agent(store, "a2", "rev-1", "x:reviewer", 20, [mid_each / 3, mid_each])
        c = close_level(path, store, "L1", PROFILE, at=iso(100))
        assert c["inside"] is True and "drift" not in c and abs(c["actual"]["usd"] - 2 * mid_each) < 1e-5 and [a["agent_id"] for a in c["actual"]["per_agent"]] == ["a1", "a2"], c
        assert c["interval"] == p["compared"]["interval"] and c["id"] == p["id"] and c["ratio"] > 0
        assert c["model_version"] == p["model_version"] and c["unpredicted_usd"] == 0 and c["unpredicted_agents"] == [] and not c["partial"] and c["partial_agents"] == [], c
        assert [e["label"] for e in c["excluded"]] == ["main"] and "lead's own" in c["excluded"][0]["why"] and any("main thread excluded" in n for n in c["notes"]), "the close says what it leaves out"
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
        assert c2["missing_agents"] == ["reviewer"] and c2["partial"] and "Predicted but absent: reviewer" in d["text"] and "lower bound" in d["text"] and c2["actual"]["usd"] == round(hi2 * 2, 6)
        assert "Not compared: main" in d["text"] and "lead's own session" in d["text"], "the notice says in one sentence that the main thread is out"
        assert [a["agent_id"] for a in c2["actual"]["per_agent"]] == ["b1"], "L1's agents began before L2's prediction and are not L2's"
        assert brief_notice(path) == d["text"]
        # `used` runs on over a resume, so a run costs what it added; a start with `base_usd` is a new count (the hook lost its state); bookkeeping lines after an end do not mean running
        again = os.path.join(tmp, "again")
        os.makedirs(again)
        run_agent(again, "r1", "n", "x:implementer", 10, [1.0])
        run_agent(again, "r1", "n", "x:implementer", 20, [1.25, 1.5], resumed=True)
        log(again, {"t": iso(30), "event": "leaf_report_unchecked", "agent_id": "r1"}, {"t": iso(31), "event": "named", "agent_id": "r1"})
        assert [(a["usd"], a["runs"], a["running"]) for a in actuals(again, iso(0))] == [(1.5, 2, False)]
        assert [(a["usd"], a["runs"]) for a in actuals(again, iso(15))] == [(0.5, 1)], "what was spent before `since` stays before it"
        run_agent(again, "r1", "n", "x:implementer", 40, [0.25], end=False)
        assert [(a["usd"], a["running"]) for a in actuals(again, iso(0))] == [(1.75, True)]
        # no provider: the notice stays in the close record
        pred3 = predict_level(path, "L3", topo, policy, prices, at=iso(400))
        c3 = close_level(path, store, "L3", {"name": "t", "resume_brief": "none_such"}, at=iso(500), root=tmp)
        assert c3["inside"] is False and c3["drift"]["side"] == "below" and c3["drift"]["channel"] == "ledger" and c3["notice"] is None and c3["actual"]["usd"] == 0.0 and c3["partial"], c3
        assert brief_notice(path) == c3["drift"]["text"]
        # a later close inside ends the brief notice
        predict_level(path, "L4", {"sessions": [{"role": "implementer", "n": 40}]}, policy, prices, at=iso(600))
        l4 = read(path)[0][-1]
        run_agent(store, "d1", "impl-4", "x:implementer", 610, [(l4["compared"]["interval"][0] + l4["compared"]["interval"][1]) / 2])
        c4 = close_level(path, store, "L4", PROFILE, at=iso(700))
        assert c4["inside"] is True and brief_notice(path) == "" and last_pair(read(path)[0])["inside"] is True
        # a session predicted through an unmeasured proxy: the record keeps the mapping and its label, and the drift notice says it is a reason to measure, not to tune
        predict_level(path, "L12", {"sessions": [{"role": "scout", "n": 40, "label": "impl-12"}]}, policy, prices, at=iso(1300))
        l12 = read(path)[0][-1]
        assert l12["calibration"]["scout"]["basis"] == "unmeasured" and l12["calibration"]["scout"]["value"] == "Plan" and l12["prediction"]["per_session"][0]["calibrated_as"] == "Plan"
        run_agent(store, "e12", "impl-12", "x:scout", 1310, [l12["compared"]["interval"][1] * 3])
        c12 = close_level(path, store, "L12", PROFILE, at=iso(1320))
        assert c12["inside"] is False and "unmeasured proxies: impl-12 (as Plan)" in c12["drift"]["text"] and "not to tune" in c12["drift"]["text"], c12["drift"]["text"]
        assert "unmeasured proxies" not in c3["drift"]["text"], "a session predicted as a measured role carries no proxy sentence"
        # the verifier's case: one predicted implementer inside the interval, an unrelated Explore agent at twice the high edge: the close is inside, the other spend is reported on its own
        predict_level(path, "L8", {"sessions": [{"role": "implementer", "n": 40}]}, policy, prices, at=iso(1400))
        l8 = last(read(path)[0], "predict", "L8")
        mid8 = (l8["compared"]["interval"][0] + l8["compared"]["interval"][1]) / 2
        run_agent(store, "g1", "impl-8", "x:implementer", 1410, [mid8])
        run_agent(store, "g2", "scout-8", "Explore", 1420, [2 * l8["compared"]["interval"][1]], end=False)
        c8 = close_level(path, store, "L8", {"name": "t", "resume_brief": "fake"}, agents=["g1", "g2"], at=iso(1500), root=tmp)
        assert c8["inside"] is True and "drift" not in c8 and abs(c8["actual"]["usd"] - mid8) < 1e-5 and c8["unpredicted_agents"] == ["g2"] and abs(c8["unpredicted_usd"] - 2 * l8["compared"]["interval"][1]) < 1e-5, c8
        assert abs(sum(a["usd"] for a in c8["actual"]["per_agent"] if a["agent_id"] == "g1") - mid8) < 1e-5 and c8["partial_agents"] == [] and not c8["partial"], "the unpredicted agent is not the comparison's"
        assert len(Prov.filed) == 1, "no notice for a close inside"
        # an outside close with unpredicted spend: attribution is of the matched spend, the unpredicted spend has its own sentence; a matched agent still running is partial and the close says so
        predict_level(path, "L9", {"sessions": [{"role": "implementer", "n": 40}]}, policy, prices, at=iso(1600))
        l9 = last(read(path)[0], "predict", "L9")
        run_agent(store, "h1", "impl-9", "x:implementer", 1610, [3 * l9["compared"]["interval"][1]], end=False)
        run_agent(store, "h2", "scout-9", "Explore", 1620, [10.0])
        c9 = close_level(path, store, "L9", {"name": "t", "resume_brief": "fake"}, agents=["h1", "h2"], at=iso(1700), root=tmp)
        assert c9["inside"] is False and c9["partial"] and c9["partial_agents"] == ["h1"] and c9["unpredicted_usd"] == 10.0 and c9["actual"]["usd"] == round(3 * l9["compared"]["interval"][1], 6), c9
        t9 = c9["drift"]["text"]
        assert "Unpredicted spend, reported apart and not in the actual or the attribution: USD 10.00 by h2" in t9 and "still running at close" in t9 and "h1" in t9 and any("still running" in n for n in c9["notes"]), t9
        assert c9["drift"]["parameter"] in ("P0", "L", "delta", "y") and len(Prov.filed) == 2

        # the key: the session's role AND (leaf | name | type). The leaf comes from the registry's file by agent id, the last line of an id counting
        with open(os.path.join(store, "agents.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
            for r in ({"id": "k1", "leaf": None}, {"id": "k2", "leaf": "/w/leaf-a"}, {"id": "k3", "leaf": "/w/leaf-a"}, {"id": "k4", "leaf": "/w/leaf-b"}, {"id": "k1", "leaf": "/w/leaf-a"}, {"id": "k5", "leaf": "/w/leaf-b"}):
                fh.write(json.dumps(r) + "\n")
            fh.write("not json\n")
        assert leaves_of(store) == {"k1": "/w/leaf-a", "k2": "/w/leaf-a", "k3": "/w/leaf-a", "k4": "/w/leaf-b", "k5": "/w/leaf-b"}, leaves_of(store)
        # a leaf label matches; a leaf shared by an implementer and a reviewer gives each its own session, whatever the order the agents ran in
        predict_level(path, "K1", {"sessions": [{"role": "implementer", "n": 40, "label": "/w/leaf-a"}, {"role": "reviewer", "n": 20, "label": "/w/leaf-a"}]}, policy, prices, at=iso(2000))
        run_agent(store, "k2", "rev-a", "x:reviewer", 2010, [0.5])
        run_agent(store, "k1", "impl-a", "x:implementer", 2020, [1.5])
        run_agent(store, "k4", "impl-b", "x:implementer", 2030, [0.25])   # another leaf's implementer: no session names it
        ck1 = close_level(path, store, "K1", PROFILE, agents=["k1", "k2", "k4"], at=iso(2100))
        assert ck1["missing_agents"] == [] and ck1["unpredicted_agents"] == ["k4"] and abs(ck1["actual"]["usd"] - 2.0) < 1e-9 and abs(ck1["unpredicted_usd"] - 0.25) < 1e-9, ck1
        assert {a["agent_id"]: a["leaf"] for a in ck1["actual"]["per_agent"]} == {"k1": "/w/leaf-a", "k2": "/w/leaf-a", "k4": "/w/leaf-b"}
        pk = last(read(path)[0], "predict", "K1")
        one = lambda sessions, got: match_agents(sessions, got)[1]   # noqa: E731
        reviewer, implementer = dict(ag(1, "x:reviewer", "k2"), leaf="/w/leaf-a"), dict(ag(1, "x:implementer", "k1"), leaf="/w/leaf-a")
        assert [a["agent_id"] for a in one([("implementer", "/w/leaf-a"), ("reviewer", "/w/leaf-a")], [reviewer, implementer])] == ["k1", "k2"], "each session takes the agent of its own role"
        # a role mismatch no longer matches: a reviewer of the leaf does not answer the leaf's implementer session, nor an implementer a reviewer session
        predict_level(path, "K2", {"sessions": [{"role": "implementer", "n": 40, "label": "/w/leaf-b"}]}, policy, prices, at=iso(2200))
        run_agent(store, "k5", "rev-b", "x:reviewer", 2210, [0.75])
        ck2 = close_level(path, store, "K2", PROFILE, agents=["k5"], at=iso(2300))
        assert ck2["missing_agents"] == ["/w/leaf-b"] and ck2["unpredicted_agents"] == ["k5"] and ck2["actual"]["usd"] == 0.0 and ck2["partial"], ck2
        assert match_agents([("implementer", "reviewer")], [dict(ag(1, "x:reviewer", "z"), role="reviewer")])[0] == ["reviewer"], "the role is no longer a label for another role's agents"
        assert match_agents([("implementer", "implementer")], [ag(1, "Explore", "z")])[0] == ["implementer"] and match_agents([("Explore", "Explore")], [ag(1, "Explore", "z")])[0] == []
        assert [a["agent_id"] for a in one([("implementer", "implementer")], [dict(ag(1, "x:builder", "z"), role="implementer")])] == ["z"], "the state's role wins over the type's"
        # name labels, as the research plugin uses them (no leaves): the role and the dispatch name
        with open(os.path.join(store, "agents.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("")
        predict_level(path, "K3", {"sessions": [{"role": "implementer", "n": 40, "label": "impl-w1-a"}, {"role": "reviewer", "n": 20, "label": "x:reviewer"}, {"role": "implementer", "n": 40}]}, policy, prices, at=iso(2400))
        run_agent(store, "m1", "impl-w1-a", "x:implementer", 2410, [0.5])
        run_agent(store, "m2", "rev-w1-a", "x:reviewer", 2420, [0.5])
        run_agent(store, "m3", "impl-w1-b", "x:implementer", 2430, [0.5])
        ck3 = close_level(path, store, "K3", PROFILE, agents=["m1", "m2", "m3"], at=iso(2500))
        assert ck3["missing_agents"] == [] and ck3["unpredicted_agents"] == [] and abs(ck3["actual"]["usd"] - 1.5) < 1e-9, ck3   # a name, a type, and the role itself as the label

        # the slug: the leaf's last component names it as well as the path does, as `leaf.py` and `ledger.py review` name a leaf
        with open(os.path.join(store, "agents.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
            for r in ({"id": "n1", "leaf": "/work-worktrees/leaf-a"}, {"id": "n2", "leaf": "/work-worktrees/leaf-a/"}, {"id": "n3", "leaf": "C:\\w\\leaf-c"}):
                fh.write(json.dumps(r) + "\n")
        predict_level(path, "K4", {"sessions": [{"role": "implementer", "n": 40, "label": "leaf-a"}, {"role": "reviewer", "n": 20, "label": "leaf-a"}, {"role": "implementer", "n": 40, "label": "C:\\w\\leaf-c"}]}, policy, prices, at=iso(2600))
        run_agent(store, "n1", "impl-a", "x:implementer", 2610, [0.5])
        run_agent(store, "n2", "rev-a", "x:reviewer", 2620, [0.5])
        run_agent(store, "n3", "impl-c", "x:implementer", 2630, [0.5])
        ck4 = close_level(path, store, "K4", PROFILE, agents=["n1", "n2", "n3"], at=iso(2700))
        assert ck4["missing_agents"] == [] and ck4["unpredicted_agents"] == [] and abs(ck4["actual"]["usd"] - 1.5) < 1e-9, ck4
        assert names_of({"leaf": "/w/leaf-a", "type": "x:reviewer", "name": "r"}) == {"/w/leaf-a", "leaf-a", "r", "x:reviewer", "reviewer"} and names_of({"leaf": None, "type": None, "name": None}) == set()
        assert match_agents([("implementer", "leaf-b")], [dict(ag(1, "x:implementer", "z"), leaf="/w/leaf-a")])[0] == ["leaf-b"], "a slug of another leaf does not match"

        # the model changed between predict and close: the call stands on the stored interval, no attribution, no advice, the version used is stored
        predict_level(path, "L10", {"sessions": [{"role": "implementer", "n": 40}]}, policy, prices, at=iso(1800))
        l10 = last(read(path)[0], "predict", "L10")
        run_agent(store, "i1", "impl-10", "x:implementer", 1810, [3 * l10["compared"]["interval"][1]])
        real_version, real_attr = globals()["model_version"], dict(ATTRIBUTION)
        try:
            globals()["model_version"] = lambda model, folder=None: model + "+sha256:changedmodel"
            ATTRIBUTION["cache_rule_v0"] = lambda *a: (_ for _ in ()).throw(AssertionError("attribution ran under a changed model"))
            c10 = close_level(path, store, "L10", {"name": "t", "resume_brief": "fake"}, agents=["i1"], at=iso(1900), root=tmp)
        finally:
            globals()["model_version"] = real_version
            ATTRIBUTION.update(real_attr)
        assert c10["inside"] is False and c10["drift"]["side"] == "above" and c10["drift"]["parameter"] is None and c10["drift"]["shares"] == {}, c10
        assert c10["model_version"] == "cache_rule_v0+sha256:changedmodel" and c10["model_version"] != l10["model_version"] and any("model changed" in n for n in c10["notes"])
        assert "model changed between predict and close" in c10["drift"]["text"] and "swap `policy.cost_model`" not in c10["drift"]["text"] and "largest share" not in c10["drift"]["text"], c10["drift"]["text"]

        # racing closes: one close line, one notice
        class Slow:
            filed = []

            @staticmethod
            def file_notice(root, level, text):
                time.sleep(0.05)
                Slow.filed.append(level)
                return {"channel": "puzzle", "path": "p"}
        sys.modules["drift_notice_slow"] = Slow
        predict_level(path, "L11", topo, policy, prices, at=iso(2100))
        outcomes = []

        def closer():
            try:
                close_level(path, store, "L11", {"name": "t", "resume_brief": "slow"}, agents=[], root=tmp)
                outcomes.append("closed")
            except LedgerError as e:
                outcomes.append("refused: " + str(e)[:30])
        ts = [threading.Thread(target=closer) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert outcomes.count("closed") == 1 and len(outcomes) == 4 and Slow.filed == ["L11"], (outcomes, Slow.filed)
        assert sum(1 for r in read(path)[0] if r["kind"] == "close" and r["level"] == "L11") == 1
        # a close that is refused files nothing
        n_filed = len(Slow.filed)
        fails(close_level, path, store, "L11", {"name": "t", "resume_brief": "slow"}, agents=[], root=tmp, match="already closed")
        fails(close_level, path, store, "L404", {"name": "t", "resume_brief": "slow"}, agents=[], root=tmp, match="no prediction")
        assert len(Slow.filed) == n_filed

        # two open levels: implicit attribution is refused, explicit works
        predict_level(path, "L5", topo, policy, prices, at=iso(800))
        predict_level(path, "L6", topo, policy, prices, at=iso(801))
        fails(close_level, path, store, "L5", PROFILE, match="open besides")
        c5 = close_level(path, store, "L5", PROFILE, agents=["zzz"], at=iso(900))
        assert c5["actual"]["per_agent"][0]["runs"] == 0 and c5["actual"]["usd"] == 0.0
        # a resumed agent: runs after the prediction add up
        run_agent(store, "e1", "impl-6", "x:implementer", 1000, [1.0])
        run_agent(store, "e1", "impl-6", "x:implementer", 1100, [0.5, 0.75])
        assert [a for a in actuals(store, iso(990)) if a["agent_id"] == "e1"] == [{"agent_id": "e1", "name": "impl-6", "type": "x:implementer", "role": None, "leaf": None, "usd": 1.75, "runs": 2, "running": False}]
        run_agent(store, "e2", "impl-7", "x:implementer", 1150, [0.5], end=False)
        assert [a["running"] for a in actuals(store, iso(1140)) if a["agent_id"] == "e2"] == [True], "no `end` after the last start: still running"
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
        fails(validate, [1], match="list record")
        allbad = os.path.join(store, "allbad.jsonl")
        open(allbad, "w", encoding="utf-8", newline="\n").write("garbage\n[1]\n{\"kind\":\n")
        assert read(allbad) == ([], 3), "a ledger of bad lines reads as no records and a count"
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

        # a ledger that is a symlink is refused, read or written, and one that resolves outside its store too; the file behind it is untouched
        if hasattr(os, "symlink"):
            store2 = os.path.join(tmp, "store2")
            os.makedirs(store2)
            target = os.path.join(tmp, "elsewhere.jsonl")
            open(target, "w", encoding="utf-8", newline="\n").write("keep\n")
            link = ledger_path(store2)
            os.symlink(target, link)
            fails(read, link, match="symlink")
            fails(append, link, {"kind": "merge", "child": "c", "leaves": ["a"], "calls_per_leaf": 3}, match="symlink")
            fails(predict_level, link, "L1", topo, policy, prices, match="symlink")
            assert open(target, encoding="utf-8").read() == "keep\n"
            os.unlink(link)
            os.symlink(os.path.join(tmp, "absent_target.jsonl"), link)   # dangling
            fails(append, link, {"kind": "merge", "child": "c", "leaves": ["a"], "calls_per_leaf": 3}, match="symlink")
            assert not os.path.exists(os.path.join(tmp, "absent_target.jsonl"))
            os.unlink(link)
            real_dir = os.path.join(tmp, "real_store")
            os.makedirs(real_dir)
            os.symlink(real_dir, os.path.join(tmp, "linked_store"))
            append(ledger_path(os.path.join(tmp, "linked_store")), {"kind": "merge", "child": "c", "leaves": ["a"], "calls_per_leaf": 3})   # the store itself may be reached through a link
            assert len(read(ledger_path(real_dir))[0]) == 1

        # the model version covers the fixtures: a changed calibration is a changed model
        cm = os.path.join(tmp, "cm")
        shutil.copytree(os.path.join(HERE, "cost_model"), cm, ignore=shutil.ignore_patterns("__pycache__"))
        v0 = model_version("cache_rule_v0", cm)
        assert v0 == model_version("cache_rule_v0"), "the copy is the model"
        fixtures_json = sorted(os.path.join(h, n) for h, _, ns in os.walk(cm) for n in ns if n.endswith(".json"))
        assert fixtures_json, "the cost model has fixtures to hash"
        for fx_path in fixtures_json:
            orig = open(fx_path, "rb").read()
            open(fx_path, "wb").write(orig + b" ")
            assert model_version("cache_rule_v0", cm) != v0, "an edit to %s does not change the model version" % os.path.basename(fx_path)
            open(fx_path, "wb").write(orig)
        assert model_version("cache_rule_v0", cm) == v0
        open(os.path.join(cm, "selftest.py"), "ab").write(b"# a test edit\n")
        assert model_version("cache_rule_v0", cm) == v0, "the model's own selftest is not the model"
        open(os.path.join(cm, "closed_forms.py"), "ab").write(b"# a code edit\n")
        assert model_version("cache_rule_v0", cm) != v0

        # the cap: a refused append says which cap and which file, writes nothing, files no notice; status-side warning near the cap
        capped = os.path.join(store, "capped.jsonl")
        append(capped, {"kind": "merge", "child": "c1", "leaves": ["a"], "calls_per_leaf": 3})
        size = os.path.getsize(capped)
        real_cap = CAP
        try:
            globals()["CAP"] = size + 20
            fails(append, capped, {"kind": "merge", "child": "c2", "leaves": ["a", "b"], "calls_per_leaf": 3}, match="capped.jsonl")
            try:
                append(capped, {"kind": "merge", "child": "c2", "leaves": ["a", "b"], "calls_per_leaf": 3})
            except LedgerError as e:
                assert str(CAP) in str(e) and "cap" in str(e) and "rotated" in str(e), str(e)
            assert os.path.getsize(capped) == size, "a refused append leaves the file as it was"
            assert "capped.jsonl" in full_notice(capped, margin=100) and full_notice(capped, margin=1) == ""
        finally:
            globals()["CAP"] = real_cap
        append(capped, {"kind": "merge", "child": "c2", "leaves": ["a", "b"], "calls_per_leaf": 3})   # under the real cap it goes in
        assert full_notice(capped) == ""

        # K: calls before the first write to a new path, or a commit, in a segment cut at the prompts
        def transcript(*items):
            """lines of a transcript: each record's parent is the one before it. items: ("u", text, extra), ("a", message id, *blocks), ("sys", subtype)"""
            lines, prev = [], None
            for n, it in enumerate(items):
                uid = "u%d" % n
                if it[0] == "u":
                    body = {"type": "user", "message": {"content": it[1]}}
                    body.update(it[2] if len(it) > 2 else {})
                elif it[0] == "a":
                    body = {"type": "assistant", "message": {"id": it[1], "content": list(it[2:])}}
                else:
                    body = {"type": "system", "subtype": it[1]}
                lines.append(json.dumps(dict([("parentUuid", prev), ("uuid", uid)], **body)))
                prev = uid
            return lines
        tool = lambda name, **inp: {"type": "tool_use", "name": name, "input": inp}   # noqa: E731
        text = {"type": "text", "text": "thinking"}
        human = {"origin": {"kind": "human"}}
        brief = "Implement the leaf in core/python/ledger.py; the contract is core/profile.schema.json, see https://x.y/a/b. Use colgrep."
        tr = os.path.join(tmp, "t.jsonl")

        def write_tr(*items):
            open(tr, "w", encoding="utf-8", newline="\n").write("\n".join(transcript(*items)) + "\n")
        full = (("u", brief, human), ("a", "m1", tool("Read", file_path="/a")), ("a", "m1", tool("Grep", pattern="x")),   # one call, two records
                ("a", "m2", text), ("a", "m3", tool("Bash", command="ls")), ("a", "m4", tool("Edit", file_path="/w/new.py")), ("a", "m5", tool("Bash", command="git commit -m x")))
        write_tr(*full)
        assert k_calls(tr) == {"K": 3, "progress": "write_new", "calls": 5, "segments": 1}, k_calls(tr)
        assert k_calls(tr, seen={"/w/new.py"}) == {"K": 4, "progress": "commit", "calls": 5, "segments": 1}, "a path an earlier segment wrote is not progress"
        write_tr(full[0], ("a", "m1", tool("Bash", command="git commit -am y; ls")), ("a", "m2", tool("Write", file_path="/a")))
        assert k_calls(tr) == {"K": 0, "progress": "commit", "calls": 2, "segments": 1}, "the first call may be the progress: K = 0"
        write_tr(full[0], ("a", "m1", tool("Read", file_path="/a")), ("a", "m2", tool("Write", file_path="/a"), tool("Bash", command="git commit")))
        assert k_calls(tr)["progress"] == "write_new" and k_calls(tr)["K"] == 1, "write wins over commit in one call, as in the lab"
        write_tr(full[0], ("a", "m1", tool("Read", file_path="/a")))
        assert k_calls(tr) == {"K": None, "progress": None, "calls": 1, "segments": 1}
        # segments: a prompt after a call that used no tool starts one; a start with no progress before the next prompt is censored, not fresh
        write_tr(full[0], ("a", "m1", tool("Read", file_path="/a")), ("a", "m2", text), ("u", "now fix it", human), ("a", "m3", tool("Write", file_path="/w/x.py")))
        assert k_calls(tr) == {"K": None, "progress": None, "calls": 2, "segments": 2}, k_calls(tr)
        sg = segments(calls_of(tr))
        assert [(x["kind"], x["trigger"], x["seg_calls"], x["K"], x["prev_files"]) for x in sg] == [("fresh", "user_prompt", 2, None, 0), ("resume_wake", "user_prompt", 1, 0, 0)], sg
        write_tr(full[0], ("a", "m1", tool("Read", file_path="/a")), ("u", "and this", human), ("a", "m3", tool("Write", file_path="/w/x.py")))
        assert k_calls(tr) == {"K": 1, "progress": "write_new", "calls": 2, "segments": 1}, "a prompt after a call that used a tool is not a resume"
        write_tr(full[0], ("a", "m1", text), ("u", "<peer>", {"origin": {"kind": "peer", "body": "hello"}}), ("a", "m2", tool("Edit", file_path="/p")), ("a", "m3", text),
                 ("u", "<peer>", {"origin": {"kind": "peer", "body": "[Subagent hand-back] done"}}), ("a", "m4", text))
        assert [(x["kind"], x["trigger"]) for x in segments(calls_of(tr))] == [("fresh", "user_prompt"), ("resume_fix", "peer_message"), ("resume_wake", "peer_subagent_handback")]
        # compaction: the call that follows a boundary is not counted
        write_tr(full[0], ("a", "m1", tool("Read", file_path="/a")), ("sys", "compact_boundary"), ("u", "summary", {"isCompactSummary": True}), ("a", "m2", tool("Read", file_path="/b")),
                 ("a", "m3", tool("Write", file_path="/w/y.py")))
        assert len(calls_of(tr)) == 2 and k_calls(tr)["K"] == 1, "the compaction call is out, as the lab drops is_compaction"
        # recorded inputs and the expected segments of a few workers, compaction workers among them
        fx = json.load(open(os.path.join(HERE, "ledger_fixtures", "restart_overhead.json"), encoding="utf-8"))
        same = total = 0
        for w in fx["workers"]:
            cs = [{"trigger": t, "tools": bool(u), "commit": bool(c), "files": set(f)} for t, u, c, f, comp in w["calls"] if not comp]
            got = [[x["seg"], x["kind"], x["trigger"], x["seg_calls"], x["prev_calls"], x["K"], x["prog_type"], x["prev_files"]] for x in segments(cs)]
            same += sum(1 for g, wa in zip(got, w["want"]) if g == wa) if len(got) == len(w["want"]) else 0
            total += len(w["want"])
        assert total >= 20 and same == total and any(comp for w in fx["workers"] for *_, comp in w["calls"]) and sum(1 for w in fx["workers"] if any(c[4] for c in w["calls"])) >= 3, (same, total)
        print("K fixture: %d/%d segments of %d workers equal to the recorded ones" % (same, total, len(fx["workers"])))
        write_tr(*full)
        r1 = file_restart(path, "s1", tr, at=iso(2000))
        assert (r1["K_calls"], r1["brief_files"], r1["brief_tokens_basis"], r1["brief_files_basis"]) == (3, 2, "estimated", "estimated") and r1["brief_tokens"] > 0 and "brief_basis" not in r1, r1
        r2 = file_restart(path, "s2", tr, brief_tokens=1234, brief_files=5, at=iso(2001))
        assert (r2["brief_tokens"], r2["brief_files"], r2["brief_tokens_basis"], r2["brief_files_basis"]) == (1234, 5, "given", "given")
        r3 = file_restart(path, "s4", tr, brief_tokens=500, at=iso(2002))
        assert (r3["brief_tokens"], r3["brief_tokens_basis"], r3["brief_files"], r3["brief_files_basis"]) == (500, "given", 2, "estimated"), "each figure says where it comes from"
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
        fails(merge_saving, path, "child1", ["a", "b"], calls=5, match="already filed")
        fails(merge_saving, path, "child2", ["a"], calls=5, match="already filed")
        assert sum(1 for r in read(path)[0] if r["kind"] == "merge") == 2, "a second merge of a child writes nothing"
        m = measures(read(path)[0])
        assert m["merge"]["calls_per_leaf_merged"] == 20 and m["merge"]["calls_per_leaf_single"] == 5 and len(m["restarts"]) == 4 and m["reviews"]["leafA"]["late_defects"] == 2

        # the command line reads the same ledger
        lab = os.path.join(tmp, "lab")
        os.makedirs(os.path.join(lab, "__m__"))
        plug = os.path.join(tmp, "plug")
        os.makedirs(plug)
        prof = {"name": "t", "prefix": "t:", "marker": "__m__", "store": "__m__", "scratch": "__m__", "roles": {"w": {"budget_usd": 1, "time_min": 1, "model": "sonnet", "handback_check": "none"}},
                "other_role": {"budget_usd": 1, "time_min": 1, "source": "s"}, "resume_brief": "none_such", "policy": policy}
        json.dump(prof, open(os.path.join(plug, "profile.json"), "w", encoding="utf-8", newline="\n"))
        shutil.copy(os.path.join(HERE, "profile.schema.json") if os.path.exists(os.path.join(HERE, "profile.schema.json")) else os.path.join(HERE, "..", "profile.schema.json"), os.path.join(plug, "profile.schema.json"))
        env = dict(os.environ, CLAUDE_PLUGIN_ROOT=plug)
        cp = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--lab", lab, "merge", "k", "a", "b", "--calls", "10"], env=env, capture_output=True, text=True, encoding="utf-8")
        assert cp.returncode == 0, cp.stderr
        cp = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--lab", lab, "show"], env=env, capture_output=True, text=True, encoding="utf-8")
        assert cp.returncode == 0 and '"calls_per_leaf_merged": 5.0' in cp.stdout, cp.stdout + cp.stderr
        cp = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--lab", lab, "review", "leaf", os.path.join(tmp, "absent")], env=env, capture_output=True, text=True, encoding="utf-8")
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
