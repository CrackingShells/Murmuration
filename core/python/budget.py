#!/usr/bin/env python3
"""Give each worker of a Murmuration plugin a budget in USD and in minutes and send it plain notes that get denser towards the limit and go on past it.

Runs as a hook on SubagentStart, PreToolUse(Agent), PostToolBatch, PostToolUse and SubagentStop. It reads the hook JSON from
stdin. It does nothing outside an initialized lab (a folder with `<store>/`), for the main thread (except the dispatch
record below), and for any agent whose type is not `<prefix><role>` (the profile's `prefix` and `roles`).

  SubagentStart  `additionalContext`: the two budgets (USD B, minutes T) and the contract, in the same plain tone as the notes: a note
                 arrives at 50, 75, 87.5 and 93.75 percent of the larger of the two fractions and at every check from 100 percent;
                 from 100 percent the worker finishes if one or two more steps do it, else hands back with its case, and the PI,
                 who holds the money, decides whether to resume it with more. A resumed worker's run clock restarts (the idle gap
                 does not count); the platform does not deliver a SubagentStart `additionalContext` to a resumed worker (1 of 1 resumes), so none is sent.
  PreToolUse     On the `Agent` tool (the PI dispatching a worker): the brief's `Budget:` and `Time:` lines are put in a short-lived
  (Agent)        file, because the transcript of a new worker does not exist yet at SubagentStart; the start note reads the file. A
                 figure below the floor (USD 0.30, 3 minutes) is logged as a `warn` line and left as it is.
  PostToolBatch  The check. It fires once per batch of tool calls, after all have returned and before the next model request
                 (measured: 109 of 109 batches in 15 headless runs, foreground and background, single and parallel calls,
                 failed and denied calls included; PostToolUse does not fire for a failed or a denied call and fires once per call). It sends
                 at most one `additionalContext` note with the current figures: when the larger fraction has passed the next of
                 0.5, 0.75, 0.875, 0.9375 (one note however many thresholds were skipped), and at every check from 1.0.
                 Below 1.0 the note is the line `Spent X of USD Y (Z%); t of T min (W%)` and nothing else; from 1.0 the line is
                 followed by one sentence (finish, or hand back and ask). A batch that holds the hand-back call gets no note.
  PostToolUse    The hard ceiling only. From 1.5 of the larger fraction: `decision: block` with the line and "hand back now" (the
                 agent can still call the hand-back tool, which is never blocked), once per batch (the lock and the request count
                 make parallel calls send one). `decision: block` on PostToolBatch is not used for this: measured, it ends the
                 worker like `continue: false` (the run stops, no hand-back, no SubagentStop). After HALT_AFTER earlier blocks,
                 `continue: false`: the backstop; measured earlier to lose the hand-back, so a backstop and not the stop.
  SubagentStop   one `end` line in the log, and the run's active time is closed.

The fractions. USD / B and active minutes / T. Active minutes are the minutes between SubagentStart and SubagentStop of each run, summed:
the idle gap between a hand-back and the resume does not count. B is in USD and T in minutes: the defaults per role are the profile's
`roles.<role>.budget_usd` and `time_min` (research: explorer 3.0 and 20, author 3.0 and 20, reproducer 2.0 and 15, proof-adversary 2.0 and 15; any other role of the plugin
2.0 and 15). A line of exactly the form `Budget: USD <number>`, and one of the form `Time: min <number>`, in the agent's first user message
(its brief) replace the defaults. The floor is no budget under USD 0.30 and no time under 3 minutes: with about USD 0.03 to 0.04 for the first
request of a worker, a smaller budget is used up before any note can come. A figure below it is logged, not changed.

The raise. A later message from the coordinator (the PI) with a line `Budget: USD x` or `Time: min t` grants that much more from that moment.
In the worker's transcript (measured) a message that resumes a stopped worker is a user record with `origin.kind == "coordinator"`, and a
message to a worker that is still running is an `attachment` of type `queued_command` with the same origin; a peer's message has `origin.kind == "peer"`.
The limit becomes the limit becomes
max(limit, spend at the message) + x and likewise for the minutes, so the worker is never over budget straight after a raise. The
figures are cumulative; the schedule restarts above the new fraction. A message from anyone else, a tool result, and the brief are not raises. A
resume without such a line changes nothing: the worker keeps its spend and its limits.

Spend is the list price of the tokens in the subagent's transcript: input, cache read, cache write for 5 minutes and for 1 hour, which are
exact, and output. In `auto` permission mode the transcript holds only 6 to 15 percent of the output as a count, so the recorded output is a
lower bound there (the log's `used_recorded`). The thresholds use the larger of the recorded count and an estimate from the message content
(`CHARS_PER_TOKEN`); the log's `used` is that figure and `basis` says so. The price table is the one `lab_status.py` uses
(https://platform.claude.com/docs/en/about-claude/pricing, fetched 2026-12-28); the selftest checks that the two agree.

State per agent: `<store>/.harness/<agent_id>.json` (git-ignored by a `.gitignore` inside the folder), updated under a file lock and
replaced atomically. Log, one JSON line per `start`, `warn`, `raise`, `note`, `stop`, `halt`, `end`, `named` and `deny` (the deny is written by
`handback.py`): `<store>/harness.jsonl`. `frac` is USD / B, `t_frac` is minutes / T, `which` names the budget that decided.

Names. A SubagentStart event carries `agent_id`, `agent_type` and the session's fields (`session_id`, `transcript_path`, `cwd`, `prompt_id`, `scratchpad_dir`) and nothing that
is particular to one dispatch, so a start is paired with a dispatch record only by arrival order. The answer of the Agent tool (PostToolUse, `tool_response.agentId`) does tie them:
when it comes before the start (a background dispatch), `bind` moves the record to `.harness/names/<agent_id>.json` and the start takes it by id. When a start has to take the oldest record
and records of other names are in play, its `start` line carries `name_unconfirmed: true` and `name_candidates` (the names, comma-joined) and the id-based name stands in; when the answer
comes after the start, one `named` line (`agent_id`, `name`, `type`) says who the agent is.

A hook runs only between tool calls: one tool call that runs for 10 minutes cannot be interrupted, and the time is checked when it returns.
The script never fails an agent: anything unexpected is dropped and it exits 0 with no output.

Usage:
    budget.py              read a hook event from stdin
    budget.py --selftest   check the script on a temporary project
"""
import os
import sys
import time

try:
    import fcntl
except ImportError:   # Windows: `locked` uses msvcrt instead
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import handback  # noqa: E402  (a sibling script: one place that finds the lab, the agent's name, and writes the log)

BINARY = handback.BINARY   # a Windows fd is text mode unless told otherwise

loads, dumps = handback.loads, handback.dumps   # `json`, `re`, `datetime`, `glob` load only on the paths that need them

PROFILE = handback.hook_profile()   # the plugin's profile.json: the agent prefix and the role tables below (research defaults when it cannot be read, logged once per lab)
DEFAULT = {role: v[0] for role, v in PROFILE["roles"].items()}
OTHER_ROLE = PROFILE["other"][0]   # the budget of a role the profile does not list (profile `other_role`)
# Starting values chosen from a few observed worker run times, not tuned: put `Time: min <n>` in a brief to set one.
TIME_DEFAULT = {role: v[1] for role, v in PROFILE["roles"].items()}   # minutes
OTHER_TIME = PROFILE["other"][1]
FLOOR_USD, FLOOR_MIN = 0.30, 3.0
TIME_LINE = handback.Lazy(r"^Time: min (\d+(?:\.\d+)?)[ \t]*$", "M")
BRIEF_LINE = handback.Lazy(r"^Budget: USD (\d+(?:\.\d+)?)[ \t]*$", "M")
SCHEDULE = (0.5, 0.75, 0.875, 0.9375)   # the notes below 1.0
OVER_AT, HARD_AT = 1.0, 1.5
HALT_AFTER = 3   # the backstop needs this many earlier ceiling blocks: an agent that hands back and then writes its report is not halted
PENDING_TTL = 600   # seconds a dispatch record waits for its SubagentStart
LOCK_POLL = 0.005   # seconds between tries for the state lock on Windows
OVER_SENTENCE = ("If one or two more steps finish the result, finish it. Otherwise hand back now: what you have, "
                 "what is missing, and what more budget would buy.")

# USD per million tokens: input, output, cache read, cache write 5 minutes, cache write 1 hour.
# The rows of `lab_status.PRICES`; [source: https://platform.claude.com/docs/en/about-claude/pricing, fetched 2026-12-28].
PRICES = {
    "claude-opus-5-6": (4.0, 20.0, 0.20, 5.0, 8.0),
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0, 8.0),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10, 2.5, 4.0),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5, 4.0),
    "claude-fable-5-2": (8.0, 40.0, 0.20, 10.0, 16.0),
    "claude-fable-5-1": (10.0, 50.0, 0.25, 12.5, 20.0),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125, 0.20),
}
LONG_HAIKU = (0.50, 2.50, 0.05, 0.625, 1.0)  # Haiku 5.5 above 100,000 prompt tokens
PRICE_FOR_UNKNOWN = "claude-opus-5-5"  # a model with no row is priced at the highest common row, and counted
# The transcript keeps an output count taken at the start of the stream, 6 to 15 percent of the real one in `auto` mode,
# but the full content of each message. Output is therefore the larger of the recorded count and the content length divided by
# CHARS_PER_TOKEN: 1.3 is the median (1.26, rounded) ratio of content characters (text plus the JSON of tool inputs) to the exact output
# tokens of 7 sonnet worker runs (range 0.96 to 1.52). It is an ESTIMATE; set it to 0 to count the recorded output only.
CHARS_PER_TOKEN = 1.3
BASIS = "input and cache exact; output = max(recorded, content chars / %s)" % CHARS_PER_TOKEN if CHARS_PER_TOKEN else "input and cache exact; output as recorded (a lower bound in auto mode)"


def price_row(model):
    """The price row of a model name: the name itself, else the name without a trailing `-YYYYMMDD`."""
    if model in PRICES:
        return model
    import re
    return re.sub(r"-\d{8}$", "", model or "")


def usd_of(model, req):
    """USD of one API request at list price; `req` holds the max of each usage field over its records."""
    p = PRICES.get(price_row(model))
    if p is None:
        p = PRICES[PRICE_FOR_UNKNOWN]
    elif model.startswith("claude-haiku-5-5") and req["in"] + req["cr"] + req["cw"] > 100000:
        p = LONG_HAIKU
    cw5 = req["cw5"] + max(0, req["cw"] - req["cw5"] - req["cw1"])  # a write with no recorded split is charged at the 5 minute rate
    usd = (req["in"] * p[0] + req["out"] * p[1] + req["cr"] * p[2] + cw5 * p[3] + req["cw1"] * p[4]) / 1e6
    return usd * (2.0 if req["fast"] else 1.0)


def block_text(block):
    """What a content block adds to the output: its text or thinking, or the JSON of a tool call's input."""
    return dumps(block["input"], sort_keys=True) if "input" in block else str(block.get("text") or block.get("thinking") or "")


def plain_text(content):
    """The text of a user message, or None when it carries a tool result (a tool's output is never a message from the PI)."""
    if isinstance(content, str):
        return content
    blocks = [b for b in content or [] if isinstance(b, dict)]
    if any(b.get("type") == "tool_result" for b in blocks):
        return None
    return "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")


def epoch(stamp):
    import datetime
    try:
        return datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class _Cold(Exception):
    """The saved resume point cannot be trusted: read the transcript from its start."""


SCAN_FORMAT = 2
SCAN_MIN = 1 << 16   # a transcript under 64 KiB is read whole, and no resume point is kept for it: the read costs less than the file
SCAN_KEEP = 8        # the last requests stay open (whole, with their content blocks): a streamed request spans a few records
SCAN_WINDOW = 4096   # the bytes before the offset that must be as they were. The host only appends to a transcript; a rewrite in place (same inode) is caught when it touches these bytes, and not before them
ROW = 24             # bytes of a closed request in `<agent>.scan.bin`: key hash with the live and unpriced bits, cost, recorded cost (little endian)


def scan_sig():
    """What the figures of a closed request depend on: if one of these changes, the saved costs are stale."""
    return "%d|%s|%s|%s|%s" % (SCAN_FORMAT, CHARS_PER_TOKEN, PRICE_FOR_UNKNOWN, ";".join("%s=%s" % (m, ",".join(repr(x) for x in PRICES[m])) for m in sorted(PRICES)),
                               ",".join(repr(x) for x in LONG_HAIKU))


def key_hash(key, live, unpriced):
    """64 bits for a request key: crc32 and adler32 of its UTF-8 (None apart), the two low bits replaced by the live and unpriced flags. A clash costs a cold read, nothing else."""
    import zlib
    raw = b"\x00" if key is None else b"\x01" + str(key).encode("utf-8", "surrogatepass")
    return (((zlib.adler32(raw) << 32) | zlib.crc32(raw)) & ~3) | live | (unpriced << 1)


def figures_of(r):
    """(cost, recorded cost, live, unpriced) of one merged request; the first two are USD, the others 0 or 1."""
    est = dict(r, out=max(r["out"], int(sum(len(b) for b in r["blocks"]) / CHARS_PER_TOKEN) if CHARS_PER_TOKEN else 0))
    live = r["model"] != "<synthetic>" or r["in"] + r["out"] + r["cr"] + r["cw"] != 0
    return (usd_of(r["model"], est), usd_of(r["model"], r), int(live), int(live and price_row(r["model"]) not in PRICES))


def scan_from(path, prev):
    """The scan, from the resume point `prev` (as `scan_load` gives it) or from the start.

    Returns (seen, resume) with `resume` the point to save; (None, None) when the file cannot be read. Raises _Cold when `prev` does not fit the file.
    A line that is not JSON is skipped. A last line with no newline yet is still being written: it is left for the next call."""
    import collections
    import struct
    import zlib
    tail, brief, raises, off, closed = {}, None, [], 0, dict(hashes=[], costs=[], recs=[], live=0, unpriced=0, crc=0)
    if prev:
        tail, brief, raises, closed = prev["tail"], prev["brief"], prev["raises"], prev["closed"]
    shut = set(closed["hashes"])
    try:
        with open(path, "rb") as fh:
            ident = os.fstat(fh.fileno())
            prefix = b""
            if prev:
                off = prev["off"]
                if ident.st_size < off or (ident.st_dev, ident.st_ino) != (prev["dev"], prev["ino"]):
                    raise _Cold
                if off:
                    win = min(off, SCAN_WINDOW)
                    fh.seek(off - win)
                    prefix = fh.read(win)
                    if len(prefix) != win or prefix[-1:] != b"\n" or zlib.crc32(prefix) != prev["tailcrc"]:
                        raise _Cold
            start, acc = off, dict(brief=brief)
            recent, rlen = collections.deque([prefix]), len(prefix)
            for raw in fh:
                if not raw.endswith(b"\n"):   # a line still being written: the next call reads it
                    break
                off += len(raw)
                recent.append(raw)
                rlen += len(raw)
                while rlen - len(recent[0]) >= SCAN_WINDOW:
                    rlen -= len(recent.popleft())
                text_ = raw.decode("utf-8", "replace")
                for line in text_.replace("\r\n", "\n").replace("\r", "\n").split("\n")[:-1] if "\r" in text_ else (text_,):   # a lone CR ends a line too
                    try:
                        _read_line(line, tail, closed, shut, raises, acc)
                    except ValueError:
                        continue
            read = fh.tell() - start
            brief = acc["brief"]
    except (OSError, ValueError):
        return None, None
    figs = [figures_of(r) for r in tail.values()]
    costs = closed["costs"] + [f[0] for f in figs]
    out = [dict(x=r["x"], t=r["t"], ts=r["ts"], usd_at=sum(costs[:r["n"]])) for r in raises]
    live, unpriced = closed["live"] + sum(f[2] for f in figs), closed["unpriced"] + sum(f[3] for f in figs)
    seen = dict(brief=brief, usd=sum(costs), usd_recorded=sum(closed["recs"] + [f[1] for f in figs]), requests=live, unpriced=unpriced, raises=out)
    rows, shut_live, shut_unpriced = [], 0, 0
    for (k, _), f in list(zip(tail.items(), figs))[:max(0, len(tail) - SCAN_KEEP)]:   # the oldest leave the open requests: their figures go to the file
        rows.append(struct.pack("<Qdd", key_hash(k, f[2], f[3]), f[0], f[1]))
        shut_live, shut_unpriced = shut_live + f[2], shut_unpriced + f[3]
        del tail[k]
    rows = b"".join(rows)
    resume = dict(v=SCAN_FORMAT, sig=scan_sig(), off=off, dev=ident.st_dev, ino=ident.st_ino, brief=brief, nclosed=len(closed["hashes"]) + len(rows) // ROW,
                  live=closed["live"] + shut_live, unpriced=closed["unpriced"] + shut_unpriced, tail=tail, raises=raises, rows=rows, base=len(closed["hashes"]),
                  tailcrc=zlib.crc32(b"".join(recent)[-SCAN_WINDOW:]), bincrc=zlib.crc32(rows, closed["crc"]), read=read, fresh=not prev)
    return seen, resume


def _read_line(line, tail, closed, shut, raises, acc):
    """One record of the transcript, applied to the open requests, the raises and the brief (`acc["brief"]`). ValueError: the line is not JSON."""
    if acc["brief"] is None and '"user"' in line:
        rec = loads(line)
        if rec.get("type") == "user":
            acc["brief"] = plain_text((rec.get("message") or {}).get("content")) or ""
    elif '"origin"' in line:
        rec = loads(line)
        att = rec.get("attachment") or {}
        if rec.get("type") == "user":   # a worker resumed by a message: the message is a user record
            text, origin = plain_text((rec.get("message") or {}).get("content")), rec.get("origin")
        elif att.get("type") == "queued_command":   # a message to a worker that is still running: an attachment
            text, origin = att.get("prompt") if isinstance(att.get("prompt"), str) else None, att.get("origin")
        else:
            text, origin = None, None
        if text and (origin or {}).get("kind") == "coordinator":
            usd, mins = BRIEF_LINE.search(text), TIME_LINE.search(text)
            if (usd and float(usd.group(1)) > 0) or (mins and float(mins.group(1)) > 0):
                raises.append(dict(x=float(usd.group(1)) if usd and float(usd.group(1)) > 0 else None,
                                   t=float(mins.group(1)) if mins and float(mins.group(1)) > 0 else None,
                                   ts=epoch(rec.get("timestamp")), n=len(closed["hashes"]) + len(tail)))
    if '"usage"' not in line:
        return
    rec = loads(line)
    msg, use = rec.get("message") or {}, (rec.get("message") or {}).get("usage")
    if rec.get("type") != "assistant" or not isinstance(use, dict):
        return
    cc = use.get("cache_creation") if isinstance(use.get("cache_creation"), dict) else {}
    got = dict(in_=use.get("input_tokens"), out=use.get("output_tokens"), cr=use.get("cache_read_input_tokens"),
               cw=use.get("cache_creation_input_tokens"), cw5=cc.get("ephemeral_5m_input_tokens"),
               cw1=cc.get("ephemeral_1h_input_tokens"))
    got = {k.rstrip("_"): int(v or 0) for k, v in got.items()}
    key = rec.get("requestId") or msg.get("id") or rec.get("uuid")
    old = tail.get(key)
    if old is None:
        if shut and any(key_hash(key, 0, 0) | f in shut for f in (0, 1, 2, 3)):   # a record of a request closed in the saved point: its content is gone
            raise _Cold
        old = tail[key] = dict(model=msg.get("model"), fast=False, blocks=set(), **{k: 0 for k in got})
    for k, v in got.items():
        old[k] = max(old[k], v)
    old["blocks"].update(block_text(b) for b in msg.get("content") or [] if isinstance(b, dict))
    old["fast"] = old["fast"] or use.get("speed") == "fast"
    old["model"] = old["model"] if old["model"] and old["model"] != "<synthetic>" else msg.get("model")


def scan(path, prev=None):
    """Read a subagent transcript: its first user message, its spend and the raises in it.

    Returns dict(brief, usd, usd_recorded, requests, unpriced, raises), or None when the file cannot be read. Records of one
    request (same requestId) are merged by the maximum of each usage field, so a streamed request counts once. A raise is a user
    record whose `origin.kind` is `coordinator` and whose plain text has a `Budget: USD x` or a `Time: min t` line: dict(x, t, ts, usd_at)
    with x and t the amounts (None when absent), ts the record's time (epoch seconds) and usd_at the spend of the requests before it.
    A line that is not JSON is skipped; a last line that does not end in a newline is still being written and is not read."""
    return scan_resume(path, prev)[0]


def scan_resume(path, prev=None):
    """`scan`, and the resume point it ends at: from `prev` (what `scan_load` gave) when the file still fits it, else from the start."""
    if prev:
        try:
            got = scan_from(path, prev)
            if got[0] is not None:
                return got
        except _Cold:
            pass
    return scan_from(path, None)


def scan_path(root, aid, ext="json"):
    return state_path(root, aid)[:-4] + "scan." + ext


def plain_file(path):
    """True when `path` is missing or a regular file: not a symlink, not a FIFO, not a folder."""
    import stat
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except FileNotFoundError:
        return True
    except OSError:
        return False


def plain_fd(path, flags):
    """A descriptor of a regular file that is not reached through a symlink and cannot block (a FIFO is refused); OSError otherwise."""
    import stat
    fd = os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file: %s" % path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _int(x, low=0, high=None):
    if type(x) is not int or x < low or (high is not None and x > high):
        raise ValueError(x)
    return x


def _num(x):
    if x is None:
        return None
    if type(x) not in (int, float):
        raise ValueError(x)
    return float(x)


def scan_load(root, aid):
    """The saved resume point of this agent's transcript, or None (missing, refused, malformed, another format or price table).

    `<agent>.scan.json` holds the read offset, the file's identity, a checksum of the bytes before the offset, the brief, the open requests and the raises;
    `<agent>.scan.bin` the closed requests, ROW bytes each, under a running checksum kept in the .json. Any field of another type or range is a cold read."""
    if sys.byteorder != "little":
        return None
    try:
        import zlib
        with os.fdopen(plain_fd(scan_path(root, aid), os.O_RDONLY), "rb") as fh:
            d = loads(fh.read())
        if d["v"] != SCAN_FORMAT or d["sig"] != scan_sig():
            return None
        with os.fdopen(plain_fd(scan_path(root, aid, "bin"), os.O_RDONLY), "rb") as fh:
            n = _int(d["nclosed"], 0, os.fstat(fh.fileno()).st_size // ROW)
            data = fh.read(n * ROW)
        if len(data) != n * ROW or zlib.crc32(data) != _int(d["bincrc"], 0, 0xFFFFFFFF):
            return None
        brief = d["brief"]
        if brief is not None and type(brief) is not str:
            return None
        tail = {}
        for k, e in d["tail"]:
            if k is not None and type(k) not in (str, int) or k in tail or type(e["fast"]) is not bool or (e["model"] is not None and type(e["model"]) is not str):
                return None
            if not all(type(b) is str for b in e["blocks"]):
                return None
            tail[k] = dict(model=e["model"], fast=e["fast"], blocks=set(e["blocks"]), **{f: _int(e[f], -(1 << 62), 1 << 62) for f in ("in", "out", "cr", "cw", "cw5", "cw1")})
        raises = [dict(x=_num(r["x"]), t=_num(r["t"]), ts=_num(r["ts"]), n=_int(r["n"], 0, n + len(tail))) for r in d["raises"]]
        live = _int(d["live"], 0, n)
        unpriced = _int(d["unpriced"], 0, live)
        view = memoryview(data)
        hashes, costs, recs = view.cast("Q")[0::3].tolist(), view.cast("d")[1::3].tolist(), view.cast("d")[2::3].tolist()
        closed = dict(hashes=hashes, costs=costs, recs=recs, live=live, unpriced=unpriced, crc=d["bincrc"])
        return dict(off=_int(d["off"]), dev=_int(d["dev"]), ino=_int(d["ino"]), tailcrc=_int(d["tailcrc"], 0, 0xFFFFFFFF), brief=brief, tail=tail, raises=raises, closed=closed)
    except Exception:
        return None


def scan_save(root, aid, resume):
    """Append the rows of the requests just closed to the .bin (past what the .json named, which a crash may have left longer), then replace the .json."""
    with os.fdopen(plain_fd(scan_path(root, aid, "bin"), os.O_RDWR | os.O_CREAT), "r+b") as fh:
        fh.seek(resume["base"] * ROW)
        fh.write(resume["rows"])
        fh.truncate()
    tail = [[k, dict(e, blocks=sorted(e["blocks"]))] for k, e in resume["tail"].items()]
    body = dict(v=resume["v"], sig=resume["sig"], off=resume["off"], dev=resume["dev"], ino=resume["ino"], tailcrc=resume["tailcrc"], brief=resume["brief"],
                nclosed=resume["nclosed"], live=resume["live"], unpriced=resume["unpriced"], bincrc=resume["bincrc"], tail=tail, raises=resume["raises"])
    tmp = scan_path(root, aid) + ".%d.tmp" % os.getpid()
    try:
        os.unlink(tmp)
    except OSError:
        pass
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600), "wb") as fh:
        fh.write(dumps(body).encode("utf-8"))
    os.replace(tmp, scan_path(root, aid))


def scan_agent(root, aid, path):
    """`scan` of an agent's transcript that reads only what the file gained since the last call (the caller holds the agent's lock).

    A resume file that is not a regular file (a symlink, a FIFO) is refused: the transcript is read whole and nothing is written."""
    try:
        size = os.stat(path).st_size
    except OSError:
        return None
    if not (plain_file(scan_path(root, aid)) and plain_file(scan_path(root, aid, "bin"))):
        return scan(path)
    prev = scan_load(root, aid)
    if prev is None and (size < SCAN_MIN or sys.byteorder != "little"):
        return scan(path)
    seen, resume = scan_resume(path, prev)
    if resume is not None and (prev is None or resume["fresh"] or resume["off"] != prev["off"]):
        try:
            scan_save(root, aid, resume)
        except OSError:
            pass
    return seen


def transcript_of(event):
    """Path of the subagent's transcript: SubagentStop names it; any hook with an agent_id can derive it."""
    path, aid = event.get("agent_transcript_path"), event.get("agent_id")
    if not path and aid and event.get("transcript_path"):
        path = os.path.join(event["transcript_path"][:-6], "subagents", "agent-%s.jsonl" % aid)
    return path


def role_of(event):
    """`explorer` for `<prefix>explorer`; None for the main thread and for every other agent type."""
    role = handback.role_part(event.get("agent_type") or "")
    return role if role is not None and event.get("agent_id") else None


def budget_for(role, brief):
    """B in USD and whether the brief set it."""
    found = BRIEF_LINE.search(brief or "")
    if found and float(found.group(1)) > 0:
        return float(found.group(1)), True
    return DEFAULT.get(role, OTHER_ROLE), False


def time_for(role, brief):
    """T in minutes and whether the brief set it."""
    found = TIME_LINE.search(brief or "")
    if found and float(found.group(1)) > 0:
        return float(found.group(1)), True
    return TIME_DEFAULT.get(role, OTHER_TIME), False


def pct(frac):
    """Whole percent; 100 only from 1.0 on, so that a note below the limit never says it is at it."""
    p = int(frac * 100 + 0.5)
    return min(p, 99) if frac < 1.0 else max(p, 100)


def line(used, B, minutes, T):
    """The note, exactly: `Spent X of USD Y (Z%); t of T min (W%)`."""
    return "Spent %.2f of USD %.2f (%d%%); %.1f of %g min (%d%%)" % (used, B, pct(used / B), minutes, T, pct(minutes / T))


def note_text(used, B, minutes, T, frac):
    return line(used, B, minutes, T) + (". " + OVER_SENTENCE if frac >= OVER_AT else "")


def stop_text(used, B, minutes, T):
    return line(used, B, minutes, T) + ". Hand back now with SubagentHandback: what you have, what is missing, and what more budget would buy; do not start another item."


def halt_text(used, B, minutes, T):
    return line(used, B, minutes, T) + ". The run ends here."


def quote_path(path):
    """The path as it sits between the double quotes of a JSON string: backslash, quote and control characters escaped, other characters as they are."""
    out = []
    for c in path:
        out.append({"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"}.get(c) or ("\\u%04x" % ord(c) if ord(c) < 32 or ord(c) == 127 else c))
    return "".join(out)


def scratch_path(root):
    """The profile's `scratch` folder under the root, joined with the root's own separator so that a Windows root gets no `/`."""
    return root.rstrip("/\\") + ("\\" if "\\" in root else "/") + handback.hook_profile()["scratch"]


def start_note(B, T, source, root):
    where = {"brief": "your budget for this run is USD %.2f and %g minutes (from your brief)",
             "default": "your budget for this run is USD %.2f and %g minutes (the defaults for your role; a line `Budget: USD <number>` or `Time: min <number>` in your brief replaces them)",
             "unknown": "your budget for this run is set by the `Budget: USD <number>` and `Time: min <number>` lines of your brief, else it is USD %.2f and %g minutes (the defaults for your role)"}[source] % (B, T)
    return (
        "Budget: %s. The harness counts both, as the list price of the tokens you use and the minutes you are active; "
        "you need not count anything and can work at your usual pace. When the larger of the two reaches 50%%, 75%%, 87.5%% and 93.75%%, and at every step from 100%%, "
        "a note comes from the hook that runs you (not from a file or a tool's output), in the form: Spent X of USD Y (Z%%); t of T min (W%%). "
        "From 100%% you choose: if one or two more steps finish the result, finish it; otherwise hand back what you have, what is missing, and what more budget would buy. "
        "The principal investigator holds the money and decides whether to resume you with more. "
        "Before you write a helper script: ToolSearch `select:mcp__plugin_colgrep-mcp_colgrep__search,mcp__plugin_colgrep-mcp_colgrep__find_files`, "
        "then `search` with `paths: [\"%s\"]` (absolute: a relative path searches the main checkout) and `limit: 5`." % (where, quote_path(scratch_path(root))))


def state_path(root, aid):
    return os.path.join(handback.harness_dir(root), "%s.json" % aid)


class locked:
    """An exclusive lock on one agent's state, so that parallel hook processes (one per tool call) take turns."""

    def __init__(self, root, aid):
        self.path = state_path(root, aid)[:-5] + ".lock"
        self.fh = None

    def __enter__(self):
        if fcntl or msvcrt:
            self.fh = open(self.path, "w", encoding="utf-8", newline="\n")
        if fcntl:
            fcntl.flock(self.fh, fcntl.LOCK_EX)
        elif msvcrt:
            while True:   # byte 0, polled: LK_LOCK retries only once a second
                try:
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except PermissionError:   # another hook holds it
                    time.sleep(LOCK_POLL)
        return self

    def __exit__(self, *exc):
        if self.fh:
            if not fcntl:   # Windows may release a lock some time after the close: unlock first
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            self.fh.close()   # closing releases the flock


def load_state(root, aid):
    try:
        with open(state_path(root, aid), "rb") as fh:
            return loads(fh.read())
    except (OSError, ValueError):
        return None


def save_state(root, aid, st):
    tmp = state_path(root, aid) + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(dumps(st))
    os.replace(tmp, state_path(root, aid))


def reply(event_name, **fields):
    return {"hookSpecificOutput": dict(hookEventName=event_name, **fields)}


def active_s(st, now):
    """Active seconds so far: the closed runs, plus the open one."""
    return st["acc"] + (max(0.0, now - st["run_start"]) if st["run_open"] else 0.0)


def figures(st, seen, now):
    used = seen["usd"] - st["base"]
    mins = active_s(st, now) / 60.0
    usd_frac, t_frac = used / st["B"], mins / st["T"]
    which = "USD" if usd_frac >= t_frac else "time"
    return used, mins, usd_frac, t_frac, max(usd_frac, t_frac), which


def due(frac):
    """How many of the schedule's thresholds the fraction has reached."""
    return sum(1 for t in SCHEDULE if frac >= t)


def active_at(st, ts, now):
    """Active seconds at the time `ts` of a message (clamped to this run; None: now)."""
    if ts is None or not st["run_open"]:
        return active_s(st, now)
    return st["acc"] + min(max(0.0, ts - st["run_start"]), max(0.0, now - st["run_start"]))


def apply_raises(root, st, seen, now, base_log):
    """Apply the raises in the transcript that this state has not seen. Returns True when the limits changed."""
    new = seen["raises"][st["raises_done"]:]
    for r in new:
        used_at = r["usd_at"] - st["base"]
        mins_at = active_at(st, r["ts"], now) / 60.0
        before = (st["B"], st["T"])
        if r["x"] is not None:
            st["B"] = max(st["B"], used_at) + r["x"]
        if r["t"] is not None:
            st["T"] = max(st["T"], mins_at) + r["t"]
        handback.log_line(root, dict(base_log, event="raise", add_usd=r["x"], add_min=r["t"], B_before=before[0], T_before=before[1], B=round(st["B"], 6), T=round(st["T"], 6),
                                     used_at=round(used_at, 6), minutes_at=round(mins_at, 4)))
    st["raises_done"] = len(seen["raises"])
    return bool(new)


def pending_dir(root):
    return os.path.join(handback.harness_dir(root), "pending")


def dispatch_name(tin, prompt, kind):
    import re
    return str(tin.get("name") or (re.search(r"Your name is ([a-z0-9-]+)", prompt) or [None, None])[1] or kind)


def use_id(event):
    import re
    return re.sub(r"[^A-Za-z0-9_-]", "", str(event.get("tool_use_id") or os.getpid()))


def names_dir(root):
    return os.path.join(handback.harness_dir(root), "names")


def safe_id(aid):
    """An agent id that can be a file name: letters, digits, `_` and `-`."""
    return bool(aid) and all(c.isascii() and (c.isalnum() or c in "_-") for c in aid)


def bind(event, root, now):
    """PostToolUse on the Agent tool: the response names the new agent's id (`tool_response.agentId`), the one field that ties an agent to its dispatch.
    A background dispatch answers before the agent starts: the record moves to `names/<id>.json`, and the start claims it by id. When the agent has started already,
    the record is its own and leaves the records in play (the starts to come cannot be its), and one `named` line says who the agent is."""
    tin, resp = event.get("tool_input") or {}, event.get("tool_response")
    kind, aid = str(tin.get("subagent_type") or ""), resp.get("agentId") if isinstance(resp, dict) else None
    if handback.role_part(kind) is None or not isinstance(aid, str) or not safe_id(aid) or not event.get("tool_use_id"):
        return None
    import glob
    started = os.path.exists(state_path(root, aid))
    for path in sorted(glob.glob(os.path.join(pending_dir(root), "*-%s.json" % use_id(event)))):
        try:
            if not started:
                rec = loads(open(path, "rb").read())
                os.makedirs(names_dir(root), exist_ok=True)
                with open(os.path.join(names_dir(root), aid + ".json"), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(dumps(rec))
            os.unlink(path)
        except (OSError, ValueError):
            continue
        if not started:
            return None
        break
    if started:
        handback.log_line(root, dict(event="named", agent_id=aid, name=dispatch_name(tin, tin.get("prompt") or "", kind), type=kind))
    return None


def dispatch(event, root, now):
    """PreToolUse on the Agent tool: keep the brief's figures for the SubagentStart that follows; log a figure below the floor."""
    tin = event.get("tool_input") or {}
    kind = str(tin.get("subagent_type") or "")
    role = handback.role_part(kind)
    if role is None:
        return None
    import re
    prompt = tin.get("prompt") or ""
    B, b_set = budget_for(role, prompt)
    T, t_set = time_for(role, prompt)
    name = dispatch_name(tin, prompt, kind)
    os.makedirs(pending_dir(root), exist_ok=True)
    key = "%014.3f-%s" % (now, use_id(event))
    with open(os.path.join(pending_dir(root), key + ".json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(dumps(dict(type=kind, B=B, T=T, b_set=b_set, t_set=t_set, t=now, name=name)))
    warn_floor(root, dict(name=name, type=kind), B if b_set else None, T if t_set else None)
    return None


def warn_floor(root, who, B, T):
    for what, value, floor in (("budget_usd", B, FLOOR_USD), ("time_min", T, FLOOR_MIN)):
        if value is not None and value < floor:
            handback.log_line(root, dict(who, event="warn", what=what, value=value, floor=floor,
                                         reason="below the floor; the figure is left as the brief gives it"))


def claim_pending(root, kind, now):
    """What a start can know of its dispatch when no answer has tied it: (record, mixed, candidates).
    The fresh records of this agent type are the dispatches that may be this agent's. When there is one, it is this agent's and is removed and used. When there are several nothing is removed (a record leaves only when
    its own answer names the agent that owns it, or when it expires): the start cannot tell which it is, `mixed` says the figures differ, and `candidates` lists the names, comma-joined,
    when they differ, so that the true one is always among them."""
    import glob
    found = []
    for path in sorted(glob.glob(os.path.join(pending_dir(root), "*.json"))):
        try:
            rec = loads(open(path, "rb").read())
        except (OSError, ValueError):
            continue
        if now - rec.get("t", 0) > PENDING_TTL:
            try:
                os.unlink(path)
            except OSError:
                pass
        elif rec.get("type") == kind:
            found.append((path, rec))
    if not found:
        return None, False, None
    recs = [r for p, r in found]
    keys = [r.get("name") if isinstance(r.get("name"), str) else None for r in recs]   # a name that is not a string says nothing
    figures_same = all((r["B"], r["T"]) == (recs[0]["B"], recs[0]["T"]) for r in recs)
    if len(found) == 1:   # then it is this agent's: its own record is in play, and no other agent's can be
        for path, rec in found:
            try:
                os.unlink(path)   # whoever removes the file owns the record
            except OSError:
                continue
            return rec, False, None
        return None, False, None
    all_str = None not in keys
    candidates = ",".join(sorted(set(keys))) if all_str and len(set(keys)) > 1 else None
    return (recs[0] if all_str or len(set(keys)) == 1 else None), not figures_same, candidates


def claim_by_id(root, aid):
    """The record that `bind` moved to this agent's id, removed: its start is tied to its dispatch, nothing is left to guess."""
    if not safe_id(aid):
        return None
    path = os.path.join(names_dir(root), aid + ".json")
    try:
        rec = loads(open(path, "rb").read())
        os.unlink(path)
    except (OSError, ValueError):
        return None
    return (rec, False, None) if isinstance(rec, dict) else None


HANDOFF_TAIL = 1 << 20   # bytes of the main transcript's end read for the latest context size
HANDOFF_NOTICE = ("Your context has reached the hand-off point (policy key lead.handoff_at). Follow the build loop's hand-off step: park the step in hand, "
                  "run the plugin's scripts/handoff.py write, then handoff.py start. This notice comes once per session.")


def read_policy_file(path):
    """The parsed JSON file at `path` as profile.py reads it (BOM dropped, a duplicate key or NaN refused), or None for any problem."""
    try:
        with open(path, "rb") as fh:
            return handback.loads_strict(fh.read().decode("utf-8-sig"))
    except Exception:
        return None


def lead_policy(root):
    """(continuity, handoff_at) of the merged policy: the plugin profile, then the project's `.murmuration/policy.json` `policy`, then its `plugins.<name>.policy`.
    A later layer wins; an entry whose value is not valid for its key is skipped, so the layer below stands. None for a key no layer gives, and for both when the profile cannot be read."""
    plug = os.environ.get("CLAUDE_PLUGIN_ROOT")
    prof = read_policy_file(os.path.join(plug, "profile.json")) if plug else None
    if not isinstance(prof, dict):
        return None, None
    layers = [prof.get("policy")]
    over = read_policy_file(os.path.join(root, ".murmuration", "policy.json"))
    if isinstance(over, dict):
        plugins = over.get("plugins")
        mine = plugins.get(prof.get("name")) if isinstance(plugins, dict) and isinstance(prof.get("name"), str) else None
        layers += [over.get("policy"), mine.get("policy") if isinstance(mine, dict) else None]
    cont = at = None
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        entry = layer.get("lead.continuity")
        if isinstance(entry, dict) and entry.get("value") in ("handoff", "compact") and isinstance(entry.get("value"), str):
            cont = entry["value"]
        entry = layer.get("lead.handoff_at")
        v = entry.get("value") if isinstance(entry, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            try:
                if 0 < float(v) < float("inf") and not (isinstance(v, int) and abs(v) >= 1 << 63):
                    at = v
            except OverflowError:
                pass
    return cont, at


def context_tokens(path):
    """The main thread's latest context size: input + cache read + cache write tokens of the last assistant request in the last HANDOFF_TAIL bytes of the transcript
    (a sidechain, a synthetic and an all-zero record do not count). None when there is none."""
    try:
        with open(path, "rb") as fh:
            size = os.fstat(fh.fileno()).st_size
            start = max(0, size - HANDOFF_TAIL)
            fh.seek(start)
            data = fh.read()
    except OSError:
        return None
    if start:
        data = data[data.find(b"\n") + 1:] if b"\n" in data else b""   # the first line of a tail is cut
    for line in reversed(data.split(b"\n")):
        if b'"usage"' not in line:
            continue
        try:
            rec = loads(line.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        msg = rec.get("message")
        use = msg.get("usage") if isinstance(msg, dict) else None
        if rec.get("type") != "assistant" or rec.get("isSidechain") or not isinstance(use, dict) or msg.get("model") == "<synthetic>":
            continue
        total = sum(v for v in (use.get(k) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")) if isinstance(v, int) and not isinstance(v, bool))
        if total > 0:
            return total
    return None


def handoff_notice(event, root):
    """Main thread, PostToolBatch: once per session, when the context size has reached `lead.handoff_at` and `lead.continuity` is `handoff`, one notice
    and one `handoff` line in harness.jsonl: session_id, context_tokens, handoff_at, continuity. Nothing at all in `compact` mode."""
    sid, path = event.get("session_id"), event.get("transcript_path")
    if not (isinstance(sid, str) and safe_id(sid)):
        return None
    cont, at = lead_policy(root)
    if cont == "handoff" and at is None:   # hand-off asked for with no threshold: say so once per session, in the log, rather than stay silent
        mark = os.path.join(root, handback.hook_profile()["store"], handback.HARNESS, "handoff-misconfigured-%s.done" % sid)
        if not os.path.exists(mark):
            try:
                handback.harness_dir(root)
                os.close(os.open(mark, os.O_WRONLY | os.O_CREAT | os.O_EXCL | BINARY))
                handback.log_line(root, dict(event="handoff_misconfigured", session_id=sid, continuity=cont, missing="lead.handoff_at"))
            except OSError:
                pass
        return None
    if cont != "handoff" or not (isinstance(path, str) and path):
        return None
    mark = os.path.join(root, handback.hook_profile()["store"], handback.HARNESS, "handoff-%s.done" % sid)   # not made until it fires: a quiet batch leaves nothing behind
    if os.path.exists(mark):
        return None
    used = context_tokens(path)
    if used is None or used < at:
        return None
    try:
        handback.harness_dir(root)
        os.close(os.open(mark, os.O_WRONLY | os.O_CREAT | os.O_EXCL | BINARY))
    except OSError:
        return None   # another call of this batch won the marker
    handback.log_line(root, dict(event="handoff", session_id=sid, context_tokens=used, handoff_at=at, continuity=cont))
    return reply("PostToolBatch", additionalContext=HANDOFF_NOTICE)


def handle(event, now=None):
    """The hook's answer (a dict to print) or None. Writes state and log lines as a side effect."""
    root = handback.lab_root(event)
    now, kind = now or time.time(), event.get("hook_event_name")
    if root and kind == "PreToolUse" and event.get("tool_name") in ("Agent", "Task") and not event.get("agent_id"):
        return dispatch(event, root, now)
    if root and kind == "PostToolUse" and event.get("tool_name") in ("Agent", "Task") and not event.get("agent_id"):
        return bind(event, root, now)
    if root and kind == "PostToolBatch" and not event.get("agent_id"):
        return handoff_notice(event, root)
    role = role_of(event)
    if not role or not root:
        return None
    aid = event["agent_id"]
    with locked(root, aid):
        return handle_locked(event, root, role, aid, kind, now)


def handle_locked(event, root, role, aid, kind, now):
    path = transcript_of(event)
    seen = scan_agent(root, aid, path) if path and os.path.exists(path) else None
    base_log = dict(agent_id=aid, name=handback.agent_name(event), type=event.get("agent_type"), mode=event.get("permission_mode"))
    st = load_state(root, aid)
    if kind == "SubagentStart":
        if st is None:
            rec, mixed, cands = claim_by_id(root, aid) or claim_pending(root, event.get("agent_type"), now)
            B, b_set = budget_for(role, seen and seen["brief"])
            T, t_set = time_for(role, seen and seen["brief"])
            source = "brief" if (b_set or t_set) else "default"
            if rec and not seen:   # a new worker: its transcript does not exist yet, so the dispatch record is what we know
                source = "unknown" if mixed else ("brief" if rec["b_set"] or rec["t_set"] else "default")
                if not mixed:
                    B, T = rec["B"], rec["T"]
            st = dict(role=role, B=B, T=T, base=seen["usd"] if seen else 0.0, base_recorded=seen["usd_recorded"] if seen else 0.0,
                      acc=0.0, run_start=now, run_open=True, last_seen=now, k=0, raises_done=len(seen["raises"]) if seen else 0, stops=0, ceil_req=-1,
                      brief_read=bool(seen), warned=bool(rec) or bool(seen))
            save_state(root, aid, st)
            extra = {}
            if cands:   # dispatches of several names are in play and nothing in the start event tells which one this agent is: say so, and keep the id-based name
                extra = dict(name_unconfirmed=True, name_candidates=cands)
            elif rec and isinstance(rec.get("name"), str) and rec["name"]:
                base_log["name"] = rec["name"]   # the transcript and its meta file do not exist yet: the dispatch record knows the name
            handback.log_line(root, dict(base_log, event="start", B=B, T=T, source=source, resumed=bool(seen and seen["requests"]), base_usd=round(st["base"], 6), **extra))
            return reply(kind, additionalContext=start_note(B, T, source, root))
        if st["run_open"]:   # the earlier run ended without a SubagentStop: count it up to the last event seen
            st["acc"] += max(0.0, st["last_seen"] - st["run_start"])
        st.update(run_start=now, run_open=True, last_seen=now)
        save_state(root, aid, st)
        handback.log_line(root, dict(base_log, event="start", B=st["B"], T=st["T"], resumed=True, active_s=round(st["acc"], 1)))
        return None   # measured: a resumed worker is not given a SubagentStart additionalContext; its notes come at the checks
    if not seen:
        return None
    if st is None:   # no SubagentStart seen (hook added mid-run): start counting from the transcript's beginning
        st = dict(role=role, B=0.0, T=0.0, base=0.0, base_recorded=0.0, acc=0.0, run_start=now, run_open=True, last_seen=now, k=0, raises_done=0, stops=0, ceil_req=-1,
                  brief_read=False, warned=False)
    if not st["warned"]:   # the brief's own figures, when no dispatch record was seen
        st["warned"] = True
        warn_floor(root, base_log, budget_for(role, seen["brief"])[0] if BRIEF_LINE.search(seen["brief"] or "") else None,
                   time_for(role, seen["brief"])[0] if TIME_LINE.search(seen["brief"] or "") else None)
    if not st["run_open"] and kind != "SubagentStop":   # events after a stop without a new start: the agent is running, count from now
        st.update(run_start=now, run_open=True)
    if not st["brief_read"]:   # the start note could say only what the dispatch record held: the brief's own lines win
        st["B"], st["T"], st["brief_read"] = budget_for(role, seen["brief"])[0], time_for(role, seen["brief"])[0], True
    changed = apply_raises(root, st, seen, now, base_log)
    used, mins, usd_frac, t_frac, frac, which = figures(st, seen, now)
    if changed:
        st["k"] = due(frac)   # the schedule restarts above the new fraction
    fields = dict(B=round(st["B"], 6), T=round(st["T"], 6), used=round(used, 6), used_recorded=round(seen["usd_recorded"] - st.get("base_recorded", 0.0), 6),
                  frac=round(usd_frac, 4), t_frac=round(t_frac, 4), which=which, basis=BASIS, requests=seen["requests"], unpriced=seen["unpriced"],
                  active_s=round(active_s(st, now), 1))
    st["last_seen"] = now
    if kind == "SubagentStop":
        if st["run_open"]:
            st["acc"] += max(0.0, now - st["run_start"])
            st["run_open"] = False
        save_state(root, aid, st)
        fields["active_s"] = round(st["acc"], 1)
        handback.log_line(root, dict(base_log, event="end", k=st["k"], stops=st["stops"], **fields))
        return None
    if kind == "PostToolBatch":
        calls = [c.get("tool_name") for c in event.get("tool_calls") or [] if isinstance(c, dict)]
        if "SubagentHandback" in calls:
            save_state(root, aid, st)
            return None
        if frac >= HARD_AT and st["ceil_req"] == seen["requests"]:   # the PostToolUse of this batch has just sent the block: one message per check
            save_state(root, aid, st)
            return None
        n = due(frac)
        if frac < OVER_AT and n <= st["k"]:
            save_state(root, aid, st)
            return None
        st["k"] = n
        save_state(root, aid, st)
        handback.log_line(root, dict(base_log, event="note", over=frac >= OVER_AT, **fields))
        return reply(kind, additionalContext=note_text(used, st["B"], mins, st["T"], frac))
    if kind == "PostToolUse" and event.get("tool_name") != "SubagentHandback" and frac >= HARD_AT and st["ceil_req"] != seen["requests"]:
        st["ceil_req"] = seen["requests"]   # one block per batch, whatever the number of parallel calls
        halt = st["stops"] >= HALT_AFTER
        st["stops"] += 1
        save_state(root, aid, st)
        handback.log_line(root, dict(base_log, event="halt" if halt else "stop", n=st["stops"], **fields))
        if halt:
            return {"continue": False, "stopReason": halt_text(used, st["B"], mins, st["T"])}
        return {"decision": "block", "reason": stop_text(used, st["B"], mins, st["T"])}
    save_state(root, aid, st)
    return None


def selftest():
    import datetime
    import glob
    import json
    import re
    import subprocess
    import tempfile
    import threading

    handback.pin_selftest_profile()
    pre_rename = dict(agent_id="x1")   # the plugin's current prefix and its `prefix_aliases` (its older names) name the same roles; another plugin's prefix names none
    assert [role_of(dict(pre_rename, agent_type=t)) for t in ("murmuration-research:explorer", "murmuration:explorer", "murmuration-software:explorer", "other:explorer")] == ["explorer", "explorer", None, None]
    assert role_of(dict(agent_type="murmuration:explorer")) is None, "an agent id is required"

    sys.path.insert(0, HERE)
    try:
        import lab_status   # the research plugin's own script; a plugin without it has no second copy of the price table to compare
    except ImportError:
        lab_status = None

    # 1. the price table and the formula are the ones of lab_status
    assert lab_status is None or (PRICES == lab_status.PRICES and LONG_HAIKU == lab_status.LONG_HAIKU), "price tables drifted"
    for model, use in [
        ("claude-sonnet-5-5", dict(input_tokens=7, output_tokens=1234, cache_read_input_tokens=56789, cache_creation_input_tokens=4321)),
        ("claude-opus-5-5-20260101", dict(input_tokens=1, output_tokens=2000, cache_read_input_tokens=9000,
                                         cache_creation_input_tokens=3000, cache_creation=dict(ephemeral_5m_input_tokens=1000, ephemeral_1h_input_tokens=2000))),
        ("claude-haiku-5-5", dict(input_tokens=10, output_tokens=50, cache_read_input_tokens=120000, cache_creation_input_tokens=0)),
        ("claude-sonnet-5-5", dict(input_tokens=5, output_tokens=500, speed="fast")),
    ]:
        cc = use.get("cache_creation") or {}
        req = dict(model=model, **{"in": use.get("input_tokens", 0), "out": use.get("output_tokens", 0), "cr": use.get("cache_read_input_tokens", 0),
                                   "cw": use.get("cache_creation_input_tokens", 0), "cw5": cc.get("ephemeral_5m_input_tokens", 0),
                                   "cw1": cc.get("ephemeral_1h_input_tokens", 0), "fast": use.get("speed") == "fast"})
        assert lab_status is None or abs(usd_of(model, req) - lab_status.message_usd(model, use)) < 1e-12, (model, use)

    # 2. a transcript: a streamed request counts once, with the largest output; the brief is the first user message
    def rec_user(text):
        return json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"

    def rec_coord(text, ts="2026-10-19T09:33:45.583Z", kind="coordinator"):
        return json.dumps({"type": "user", "isMeta": True, "origin": {"kind": kind}, "timestamp": ts,
                           "message": {"role": "user", "content": "The coordinator sent a message while you were working:\n" + text + "\n\nAddress this before completing your current task."}}) + "\n"

    def rec_queued(text, kind="coordinator", ts="2026-10-19T09:33:46.583Z"):   # a message to a worker that is running: an attachment, as measured
        return json.dumps({"type": "attachment", "timestamp": ts, "attachment": {"type": "queued_command", "prompt": text, "origin": {"kind": kind}}}) + "\n"

    def rec_result(text):
        return json.dumps({"type": "user", "origin": {"kind": "coordinator"}, "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": text}]}}) + "\n"

    def rec_mixed(text):   # a tool result with a text block beside it, as the platform appends reminders to tool results
        return json.dumps({"type": "user", "origin": {"kind": "coordinator"}, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t", "content": "ok"}, {"type": "text", "text": text}]}}) + "\n"

    def rec_asst(rid, out, cr=0, cw=0, model="claude-sonnet-5-5", inp=2, chars=0):
        return json.dumps({"type": "assistant", "requestId": rid, "message": {"id": "m" + rid, "model": model,
                                                                              "content": [{"type": "text", "text": "x" * chars}], "usage": dict(
            input_tokens=inp, output_tokens=out, cache_read_input_tokens=cr, cache_creation_input_tokens=cw)}}) + "\n"

    with tempfile.TemporaryDirectory() as tmp:
        f = os.path.join(tmp, "t.jsonl")
        open(f, "w", encoding="utf-8", newline="\n").write(rec_user("Your name is author-w09-1.\nBudget: USD 0.50\nGo.") + rec_user("Budget: USD 9") + rec_asst("r1", 10) +
                           rec_asst("r1", 1000000) + rec_asst("r2", 0, cr=1000000) + rec_asst("r3", 0, model="<synthetic>", inp=0))
        got = scan(f)
        assert got["requests"] == 2 and abs(got["usd"] - (10 + 0.10 * 1) - 8e-6) < 1e-9, got   # 1M output (10.0) + 1M cache read (0.10) + 4 input tokens
        assert BRIEF_LINE.search(got["brief"]).group(1) == "0.50" and "Budget: USD 9" not in got["brief"], "the first user message only"
        assert got["raises"] == [], "a second user message that is not from the coordinator is not a raise"
        assert scan(os.path.join(tmp, "missing")) is None
        # output: the content length stands in for the output count when it is larger; the same message streamed twice counts once
        open(f, "w", encoding="utf-8", newline="\n").write(rec_asst("r1", 10, chars=13000) + rec_asst("r1", 10, chars=13000) + rec_asst("r2", 5000, chars=100))
        got = scan(f)
        assert abs(got["usd"] - (10000 + 5000) * 10 / 1e6 - 8e-6) < 1e-9 and abs(got["usd_recorded"] - 5010 * 10 / 1e6 - 8e-6) < 1e-9, got
        # raises: only a coordinator's plain message counts; a tool result, another origin and a line that is not exact do not; the spend before it is kept
        open(f, "w", encoding="utf-8", newline="\n").write(rec_user("Budget: USD 1.00") + rec_asst("a", 1000) + rec_coord("Budget: USD 2.5\nTime: min 7\nGo on.") + rec_asst("b", 1000) +
                           rec_coord("Budget: USD 9", kind="peer") + rec_result("Budget: USD 8\nTime: min 8") + rec_mixed("Budget: USD 7") + rec_coord("Budget: USD 4 more\nplease") + rec_coord("Time: min 3.5") +
                           rec_queued("Budget: USD 6", kind="peer") + rec_queued("Budget: USD 1.5\nHow is it going?"))
        got = scan(f)
        assert [(r["x"], r["t"]) for r in got["raises"]] == [(2.5, 7.0), (None, 3.5), (1.5, None)], got["raises"]
        assert abs(got["raises"][0]["usd_at"] - 1000 * 10 / 1e6 - 4e-6) < 1e-9 and abs(got["raises"][1]["usd_at"] - 2000 * 10 / 1e6 - 8e-6) < 1e-9 and got["raises"][0]["ts"], got["raises"]
    # the resume point: a transcript read in pieces gives what a cold read gives, and a call reads only what the file gained since the last one
    saved_min = SCAN_MIN
    globals()["SCAN_MIN"] = 0
    try:
        with tempfile.TemporaryDirectory() as tmp:
            f = os.path.join(tmp, "t.jsonl")

            def cold():
                return scan(f)

            def step(data, label, mode="ab"):
                with (open(f, "ab") if mode == "ab" else open(f, "wb")) as fh:
                    fh.write(data.encode("utf-8"))
                got = scan_agent(tmp, "a1", f)
                assert got == cold(), (label, got, cold())
                return got

            def read_next():   # the bytes the next call reads: all of the file after the resume point, or all of it when the point does not fit
                prev = scan_load(tmp, "a1")
                return scan_resume(f, prev)[1]["read"], os.path.getsize(f), prev and prev["off"]

            body = rec_user("Budget: USD 1.00") + "".join(rec_asst("q%d" % i, 100, chars=1000) for i in range(200))
            step(body, "first call: a cold read")
            assert read_next()[0] == 0 and read_next()[2] == os.path.getsize(f), "nothing new: nothing read"
            step(rec_asst("q200", 10, chars=500)[:60], "a partial last line is not counted")
            got = scan_agent(tmp, "a1", f)
            assert got["requests"] == 200, got
            read, size, off = read_next()
            assert off == size - 60 and read == 60, (read, size, off)
            step(rec_asst("q200", 10, chars=500)[60:], "the line completes")
            # a request split across the boundary: the second record has the larger output and more content
            step(rec_asst("q201", 5, chars=300) + rec_coord("Budget: USD 2\nGo.") , "first half of a request, then a raise")
            before = os.path.getsize(f)
            step(rec_asst("q201", 900, chars=300) + rec_asst("q202", 7), "second half of the request")
            read, size, off = read_next()
            assert off == size and read == 0
            got = step(rec_asst("q203", 3), "one more line")
            prev = scan_load(tmp, "a1")
            assert prev["off"] == os.path.getsize(f) and got["raises"][0]["x"] == 2.0 and abs(got["raises"][0]["usd_at"] - cold()["raises"][0]["usd_at"]) == 0
            one = len(rec_asst("q204", 1).encode("utf-8"))
            with open(f, "ab") as fh:
                fh.write(rec_asst("q204", 1).encode("utf-8"))
            read, size, off = read_next()
            assert read == one < 600 and size > 100000, "a call after one appended line reads that line only: %d of %d bytes" % (read, size)
            scan_agent(tmp, "a1", f)
            # a record of a request the saved point has closed: read again from the start
            step(rec_asst("q3", 1, chars=10), "an old request again")
            assert scan_load(tmp, "a1")["off"] == os.path.getsize(f)
            # fallbacks: each gives the cold figures, from the start
            scan_agent(tmp, "a1", f)
            step(rec_user("short") + rec_asst("z", 5), "shrunk", "wb")
            assert scan_load(tmp, "a1")["off"] == os.path.getsize(f)
            scan_agent(tmp, "a1", f)
            big = rec_user("Budget: USD 1.00") + "".join(rec_asst("w%d" % i, 50) for i in range(50))
            open(f + ".new", "w", encoding="utf-8", newline="\n").write(big)
            os.replace(f + ".new", f)   # another file under the name: another inode (and longer)
            assert read_next()[0] == os.path.getsize(f), "replaced: read whole"
            assert scan_agent(tmp, "a1", f) == cold()
            with open(f, "r+b") as fh:   # the byte before the point is not a newline
                fh.seek(scan_load(tmp, "a1")["off"] - 1)
                fh.write(b" ")
            assert read_next()[0] == os.path.getsize(f) and scan_agent(tmp, "a1", f) == cold()
            os.unlink(scan_path(tmp, "a1"))   # no state
            assert scan_load(tmp, "a1") is None and scan_agent(tmp, "a1", f) == cold() and scan_load(tmp, "a1")
            with open(scan_path(tmp, "a1"), "w", encoding="utf-8", newline="\n") as fh:   # an older format
                fh.write('{"v": 0}')
            assert scan_load(tmp, "a1") is None and scan_agent(tmp, "a1", f) == cold()
            # a transcript rewritten in place (same inode, same size, then grown) is read again, and the cold read is saved
            open(f, "w", encoding="utf-8", newline="\n").write(big + "".join(rec_asst("k%d" % i, 50) for i in range(20)))
            scan_agent(tmp, "a1", f)
            before = open(f, "rb").read()
            after = before.replace(b'"output_tokens": 50', b'"output_tokens": 51')
            assert len(after) == len(before) and after != before
            with open(f, "r+b") as fh:
                fh.write(after)
            assert read_next()[0] == os.path.getsize(f), "rewritten in place: read whole"
            assert scan_agent(tmp, "a1", f) == cold() and read_next()[0] == 0, "the cold read ends at the saved offset and is saved all the same"
            with open(f, "r+b") as fh:
                fh.write(before)
            step(rec_asst("g1", 4), "rewritten and grown")
            assert read_next()[0] == 0
            # a resume file of the wrong type or range is a cold read, and the next call saves a good one
            scan_agent(tmp, "a1", f)
            good = open(scan_path(tmp, "a1"), encoding="utf-8").read()
            for label, edit in [("off", lambda d: d.update(off=-5)), ("off type", lambda d: d.update(off="3")), ("nclosed", lambda d: d.update(nclosed=1e30)), ("nclosed big", lambda d: d.update(nclosed=10 ** 30)),
                                ("live", lambda d: d.update(live=-991)), ("unpriced", lambda d: d.update(unpriced=10 ** 6)), ("brief", lambda d: d.update(brief=5)),
                                ("tail in", lambda d: d["tail"][0][1].update({"in": "x"})), ("tail model", lambda d: d["tail"][0][1].pop("model")), ("tail fast", lambda d: d["tail"][0][1].update(fast=1)),
                                ("tail blocks", lambda d: d["tail"][0][1].update(blocks=[1])), ("raises n", lambda d: d.update(raises=[dict(x=1.0, t=None, ts=None, n=10 ** 9)])),
                                ("tailcrc", lambda d: d.update(tailcrc=d["tailcrc"] ^ 1)), ("bincrc", lambda d: d.update(bincrc=d["bincrc"] ^ 1)), ("dev", lambda d: d.update(dev=None))]:
                d = json.loads(good)
                edit(d)
                open(scan_path(tmp, "a1"), "w", encoding="utf-8", newline="\n").write(json.dumps(d))
                assert (scan_load(tmp, "a1") is None) == (label != "tailcrc"), label   # the window is checked against the file, not at load
                assert scan_agent(tmp, "a1", f) == cold() and scan_load(tmp, "a1") and read_next()[0] == 0, label
            # a .bin zeroed at the same length is not trusted
            binp = scan_path(tmp, "a1", "bin")
            n = os.path.getsize(binp)
            assert n > 0
            open(binp, "wb").write(b"\0" * n)
            assert scan_load(tmp, "a1") is None and scan_agent(tmp, "a1", f) == cold() and scan_load(tmp, "a1")
            # a resume file that is a symlink or a FIFO is refused: no read through it, no write, no wait (POSIX: symlinks and FIFOs need it)
            if os.name == "posix":
                target = os.path.join(tmp, "target")
                open(target, "wb").write(b"keep")
                for ext in ("bin", "json"):
                    path_ = scan_path(tmp, "a1", ext)
                    os.unlink(path_)
                    os.symlink(target, path_)
                    assert scan_agent(tmp, "a1", f) == cold() and open(target, "rb").read() == b"keep" and os.path.islink(path_), ext
                    os.unlink(path_)
                    os.mkfifo(path_)
                    assert scan_agent(tmp, "a1", f) == cold(), ext
                    os.unlink(path_)
                    assert scan_agent(tmp, "a1", f) == cold(), ext
            # lines that do not parse are skipped, a lone CR ends a line, and a last line without a newline waits
            open(f, "w", encoding="utf-8", newline="").write(rec_asst("c1", 10).rstrip("\n") + "\r" + "not json\n" + rec_asst("c2", 10) + rec_asst("c3", 5)[:40])
            got = scan(f)
            assert got["requests"] == 2, got
            assert scan_agent(tmp, "a1", f) == got
    finally:
        globals()["SCAN_MIN"] = saved_min
    for text, want in [("Budget: USD 1.5", 1.5), ("x\nBudget: USD 4\ny", 4.0), ("Budget: USD 2 more", None), ("budget: usd 2", None),
                       ("  Budget: USD 2", None), ("Budget: USD 0", None), ("", None), (None, None)]:
        assert budget_for("author", text)[0] == (want or 3.0), (text, want)
    assert [budget_for(r, "")[0] for r in ("explorer", "author", "reproducer", "proof-adversary", "depth-reviewer")] == [3.0, 3.0, 2.0, 2.0, 2.0]
    for text, want in [("Time: min 1.5", 1.5), ("x\nTime: min 4\ny", 4.0), ("Time: min 2 more", None), ("time: min 2", None), ("Time: min 0", None), ("Time: 3 min", None), (None, None)]:
        assert time_for("author", text)[0] == (want or 20.0), (text, want)
    assert [time_for(r, "")[0] for r in ("explorer", "author", "reproducer", "proof-adversary", "depth-reviewer")] == [20.0, 20.0, 15.0, 15.0, 15.0]

    # 3. the text, exactly; the schedule's thresholds; whole percent (100 only from 1.0)
    assert line(0.93, 1.0, 2.14, 4) == "Spent 0.93 of USD 1.00 (93%); 2.1 of 4 min (54%)", line(0.93, 1.0, 2.14, 4)
    assert line(1.234, 3.0, 20.0, 20.0) == "Spent 1.23 of USD 3.00 (41%); 20.0 of 20 min (100%)"
    assert line(0.9999, 1.0, 0.0, 1.5) == "Spent 1.00 of USD 1.00 (99%); 0.0 of 1.5 min (0%)", line(0.9999, 1.0, 0.0, 1.5)
    assert note_text(0.5, 1.0, 1.0, 10, 0.5) == "Spent 0.50 of USD 1.00 (50%); 1.0 of 10 min (10%)", "below 1.0 the line is the whole note"
    assert note_text(1.0, 1.0, 1.0, 10, 1.0) == ("Spent 1.00 of USD 1.00 (100%); 1.0 of 10 min (10%). If one or two more steps finish the result, finish it. "
                                                 "Otherwise hand back now: what you have, what is missing, and what more budget would buy.")
    assert [due(f) for f in (0, 0.49, 0.5, 0.74, 0.75, 0.874, 0.875, 0.9374, 0.9375, 2)] == [0, 0, 1, 1, 2, 2, 3, 3, 4, 4]
    assert all(x in start_note(3.0, 20.0, "brief", "/lab") for x in ("USD 3.00 and 20 minutes (from your brief)", "50%, 75%, 87.5% and 93.75%", "at every step from 100%", "holds the money", "select:mcp__plugin_colgrep-mcp_colgrep__search,mcp__plugin_colgrep-mcp_colgrep__find_files", "`limit: 5`"))
    assert start_note(3.0, 20.0, "brief", "/a/lab").endswith('then `search` with `paths: ["/a/lab/__instrumenta__"]` (absolute: a relative path searches the main checkout) and `limit: 5`.')
    assert '"/__instrumenta__"' in start_note(3.0, 20.0, "default", "/") and '"/lab/__instrumenta__"' in start_note(1.0, 1.0, "unknown", "/lab/")
    # a Windows root keeps its own separator (F6: it was `C:\\lab/__instrumenta__`), shown JSON-quoted
    assert r'"C:\\lab\\__instrumenta__"' in start_note(3.0, 20.0, "brief", "C:\\lab") and r'"C:\\__instrumenta__"' in start_note(3.0, 20.0, "brief", "C:\\")

    # 4. hooks end to end, in a temporary lab (the way the platform runs the script, and in-process where time is set)
    py = [sys.executable, os.path.abspath(__file__)]

    def fire(cwd, prog=py, **kw):   # prog: this script, or the binary's `[exe, "budget"]`, which needs the plugin root
        env = dict(os.environ)   # CLAUDE_PLUGIN_ROOT is the pinned research fixture, not the plugin this file sits in
        env.pop("CLAUDE_PROJECT_DIR", None)
        proc = subprocess.run(prog, input=json.dumps(dict(cwd=cwd, **kw)), capture_output=True, text=True, env=env, encoding="utf-8")
        assert proc.returncode == 0 and not proc.stderr, (proc.returncode, proc.stderr)
        return json.loads(proc.stdout) if proc.stdout.strip() else None

    def logged(tmp):
        try:
            return [json.loads(x) for x in open(os.path.join(tmp, "__statera__", "harness.jsonl"), encoding="utf-8")]
        except OSError:
            return []

    def ctx(answer):
        return answer["hookSpecificOutput"]["additionalContext"]

    # a plugin of another prefix: its role gets its own budget and an agent of the research prefix is not its business
    with tempfile.TemporaryDirectory() as tmp:
        plug, lab = os.path.join(tmp, "plugin"), os.path.join(tmp, "lab")
        os.makedirs(plug)
        os.makedirs(os.path.join(lab, "__opificium__"))
        with open(os.path.join(plug, "profile.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(dict(name="murmuration-software", prefix="murmuration-software:", marker="__opificium__", store="__opificium__", scratch="__opificium__", resume_brief="software",
                           other_role=dict(budget_usd=2.0, time_min=15.0), roles=dict(implementer=dict(budget_usd=6.0, time_min=60.0, handback_check="none"))), fh)
        env = dict(os.environ, CLAUDE_PLUGIN_ROOT=plug)
        env.pop("CLAUDE_PROJECT_DIR", None)

        def other_start(agent_type):
            ev = dict(hook_event_name="SubagentStart", cwd=lab, agent_id="a1", agent_type=agent_type, transcript_path=os.path.join(tmp, "s.jsonl"), permission_mode="auto")
            proc = subprocess.run(py, input=json.dumps(ev), capture_output=True, text=True, env=env, encoding="utf-8")
            assert proc.returncode == 0 and not proc.stderr, (proc.returncode, proc.stderr)
            return ctx(json.loads(proc.stdout)) if proc.stdout.strip() else None
        note = other_start("murmuration-software:implementer")
        assert note and "USD 6.00 and 60 minutes" in note, note
        assert other_start("murmuration:" + "implementer") is None, "an agent of another prefix: no-op"

    with tempfile.TemporaryDirectory() as tmp:
        sess = os.path.join(tmp, "s")
        sub = os.path.join(sess, "subagents")
        os.makedirs(sub)
        ev = dict(agent_id="a1", agent_type="murmuration:reproducer", transcript_path=sess + ".jsonl", permission_mode="auto")
        tx = os.path.join(sub, "agent-a1.jsonl")
        assert fire(tmp, hook_event_name="SubagentStart", **ev) is None and not os.path.exists(os.path.join(tmp, "__statera__")), "no lab, no action"
        os.makedirs(os.path.join(tmp, "__statera__"))
        assert fire(tmp, hook_event_name="SubagentStart", **dict(ev, agent_type="general-purpose")) is None, "other agent types: no-op"
        assert fire(tmp, hook_event_name="SubagentStart", **{k: v for k, v in ev.items() if k != "agent_id"}) is None, "main thread: no-op"
        assert logged(tmp) == []
        # the dispatch (PreToolUse on Agent) keeps the brief's figures; the start note states them; a figure below the floor is logged and kept
        brief = "Your name is reproducer-w09-1.\nBudget: USD 1.00\nTime: min 100\nGo.\n"
        assert fire(tmp, hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="toolu_1", tool_input=dict(subagent_type="murmuration:reproducer", prompt=brief, name="reproducer-w09-1")) is None
        assert fire(tmp, hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="toolu_x", tool_input=dict(subagent_type="general-purpose", prompt=brief)) is None
        assert fire(tmp, hook_event_name="PreToolUse", tool_name="Agent", agent_id="zz", agent_type="murmuration:author", tool_use_id="toolu_y", tool_input=dict(subagent_type="murmuration:reproducer", prompt=brief)) is None
        assert len(os.listdir(os.path.join(tmp, "__statera__", ".harness", "pending"))) == 1, "one dispatch record: the other agent type and the call inside a subagent leave none"
        start = ctx(fire(tmp, hook_event_name="SubagentStart", **ev))
        assert "USD 1.00 and 100 minutes (from your brief)" in start and "93.75%" in start and "hand back" in start, start
        assert not os.listdir(os.path.join(tmp, "__statera__", ".harness", "pending")), "the record is used once"
        assert open(os.path.join(tmp, "__statera__", ".harness", ".gitignore"), encoding="utf-8").read() == "*\n"
        assert [x["event"] for x in logged(tmp)] == ["start"] and logged(tmp)[0]["name"] == "reproducer-w09-1" and logged(tmp)[0]["B"] == 1.0 and logged(tmp)[0]["T"] == 100.0 and logged(tmp)[0]["source"] == "brief"
        # the schedule: B = 1.00. 0.49 quiet; 0.50 one note, only the line; again quiet; a jump to 0.80 sends one note, with the figures of now
        post = dict(hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash", tool_use_id="t")], **ev)
        use = dict(hook_event_name="PostToolUse", tool_name="Bash", **ev)
        cum = []

        def spend(rid, usd):   # one more request of this price
            cum.append(rec_asst(rid, int(round(usd / 10 * 1e6)) - 0) if usd else "")
            open(tx, "w", encoding="utf-8", newline="\n").write(rec_user(brief) + "".join(cum))

        spend("r1", 0.49)
        assert fire(tmp, **post) is None and fire(tmp, **use) is None
        spend("r2", 0.0105)
        answer = fire(tmp, **post)
        assert answer["hookSpecificOutput"]["hookEventName"] == "PostToolBatch", answer
        got = ctx(answer)
        assert re.fullmatch(r"Spent 0\.50 of USD 1\.00 \(50%\); 0\.\d of 100 min \(0%\)", got), got
        spend("r3", 0.02)
        assert fire(tmp, **post) is None, "0.52: the next threshold is 0.75"
        spend("r4", 0.28)
        got = ctx(fire(tmp, **post))
        assert got.startswith("Spent 0.80 of USD 1.00 (80%)") and "finish" not in got and "hand back" not in got, got   # skipped 0.75: one note, current figures
        spend("r5", 0.07)
        assert fire(tmp, **post) is None, "0.87: below 0.875"
        spend("r6", 0.01)
        assert ctx(fire(tmp, **post)).startswith("Spent 0.88 of USD 1.00 (88%)"), "0.875"
        spend("r7", 0.056)
        assert fire(tmp, **post) is None, "0.936: below 0.9375"
        spend("r8", 0.002)
        assert ctx(fire(tmp, **post)).startswith("Spent 0.94 of USD 1.00 (94%)")
        spend("r9", 0.04)
        assert fire(tmp, **post) is None, "0.98"
        spend("r10", 0.03)
        over = ctx(fire(tmp, **post))
        assert re.fullmatch(r"Spent 1\.01 of USD 1\.00 \(101%\); 0\.\d of 100 min \(0%\)\. " + re.escape(OVER_SENTENCE), over), over
        spend("r11", 0.01)
        assert ctx(fire(tmp, **post)).endswith(OVER_SENTENCE), "from 1.0 every check sends a note"
        assert fire(tmp, **dict(post, tool_calls=[dict(tool_name="SubagentHandback")])) is None, "a batch that holds the hand-back gets no note"
        assert fire(tmp, **use) is None, "PostToolUse sends nothing below the ceiling"
        assert fire(tmp, hook_event_name="PostToolBatch", **dict(ev, agent_id="a9")) is None, "unknown agent: no transcript, no action"
        notes = [x for x in logged(tmp) if x["event"] == "note"]
        assert [x["over"] for x in notes] == [False] * 4 + [True] * 2 and [round(x["frac"], 2) for x in notes] == [0.5, 0.8, 0.88, 0.94, 1.01, 1.02], notes
        # the ceiling: PostToolUse blocks from 1.5; parallel calls (concurrent hook processes) send one block; the batch's PostToolBatch is then quiet
        spend("r12", 0.49)

        def ceiling(prog):
            outs = []
            threads = [threading.Thread(target=lambda: outs.append(fire(tmp, prog, **dict(use, tool_use_id="p%d" % i)))) for i in range(4)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            blocks = [o for o in outs if o]
            assert len(blocks) == 1 and blocks[0]["decision"] == "block" and "continue" not in blocks[0], (prog, outs)
            assert re.match(r"Spent 1\.51 of USD 1\.00 \(151%\); 0\.\d of 100 min \(0%\)\. Hand back now with SubagentHandback", blocks[0]["reason"]) and "more budget" in blocks[0]["reason"], blocks[0]
            return blocks[0]

        exe = os.environ.get("MURMURATION_EXE")
        if exe:   # the binary's lock (`File::lock`) on the same state, then the state and log put back for the script's turn
            saved = {p: open(p, "rb").read() for p in (state_path(tmp, "a1"), os.path.join(tmp, "__statera__", "harness.jsonl"))}
            by_exe = ceiling([exe, "budget"])
            for p, data in saved.items():
                open(p, "wb").write(data)
        block = ceiling(py)
        if exe:   # the same block from both, the minutes aside: the clock moved between the two turns
            same = [dict(b, reason=re.sub(r"; 0\.\d of 100 min ", "; ", b["reason"])) for b in (by_exe, block)]
            assert same[0] == same[1], (by_exe, block)
        assert fire(tmp, **post) is None, "the block was this check's message"
        spend("r12b", 0.001)
        assert fire(tmp, **dict(use, tool_name="SubagentHandback")) is None, "the hand-back call is never blocked, on a request no block has covered yet"
        spend("r13", 0.01)
        assert ctx(fire(tmp, **post)).endswith(OVER_SENTENCE), "a later batch gets its note again"
        assert fire(tmp, **use)["decision"] == "block", "and its block"
        spend("r14", 0.01)
        assert fire(tmp, **use)["decision"] == "block"
        spend("r15", 0.01)
        halt = fire(tmp, **use)   # after HALT_AFTER (3) blocks the next one is the backstop
        assert halt["continue"] is False and halt["stopReason"].startswith("Spent 1.54 of USD 1.00") and "decision" not in halt, halt
        fire(tmp, hook_event_name="SubagentStop", **ev)
        assert [x["event"] for x in logged(tmp)].count("stop") == 3 and logged(tmp)[-2]["event"] == "halt" and logged(tmp)[-1]["event"] == "end", [x["event"] for x in logged(tmp)]
        last = logged(tmp)[-1]
        assert last["name"] == "reproducer-w09-1" and last["mode"] == "auto" and 1.53 < last["frac"] < 1.55 and "content chars" in last["basis"] and last["used_recorded"] <= last["used"], last

    # 5. the raise, and active time, in process (the clock is set by `now`): a message from the coordinator raises from that moment
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "__statera__"))
        sess = os.path.join(tmp, "s")
        os.makedirs(os.path.join(sess, "subagents"))
        ev = dict(cwd=tmp, agent_id="b1", agent_type="murmuration:author", transcript_path=sess + ".jsonl", permission_mode="auto")
        tx = os.path.join(sess, "subagents", "agent-b1.jsonl")
        brief = "Your name is author-w09-2.\nBudget: USD 1.00\nTime: min 10\nGo.\n"

        def ev_(kind, **kw):
            return dict(ev, hook_event_name=kind, **kw)

        def call(now, kind, **kw):
            return handle(ev_(kind, **kw), now=now)

        T0 = 1_000_000.0
        open(tx, "w", encoding="utf-8", newline="\n").write(rec_user(brief))
        start = call(T0, "SubagentStart")   # a new worker whose transcript is not there yet is the production case; here it is, so the brief is read
        assert "USD 1.00 and 10 minutes (from your brief)" in ctx(start), start
        body = rec_user(brief) + rec_asst("a", 120000)           # 1.20 USD: over budget
        open(tx, "w", encoding="utf-8", newline="\n").write(body)
        got = ctx(call(T0 + 120, "PostToolBatch", tool_calls=[dict(tool_name="Bash")]))
        assert got.startswith("Spent 1.20 of USD 1.00 (120%); 2.0 of 10 min (20%). If one or two more steps"), got
        call(T0 + 150, "SubagentStop")                           # hand-back: the run lasted 150 s
        st = load_state(tmp, "b1")
        assert abs(st["acc"] - 150) < 1e-6 and st["run_open"] is False
        # the idle gap (3 hours) does not count: the resume starts a new run; a plain resume (no lines) changes no limit and the worker is still over
        R = T0 + 150 + 3 * 3600
        assert call(R, "SubagentStart") is None, "a resume has no start note: the platform does not deliver it"
        assert [x["resumed"] for x in logged(tmp) if x["event"] == "start"] == [False, True], logged(tmp)
        body += rec_asst("b", 1000)                              # 0.01 more
        open(tx, "w", encoding="utf-8", newline="\n").write(body)
        got = ctx(call(R + 10, "PostToolBatch", tool_calls=[dict(tool_name="Bash")]))
        assert got.startswith("Spent 1.21 of USD 1.00 (121%); 2.7 of 10 min (27%). If one or two"), "no raise line: still over, active time = 150 s + 10 s: " + got
        # a raise by the PI: the message arrives after the start; limit = max(limit, spend at the message) + x, minutes likewise; not over straight away
        call(R + 20, "SubagentStop")
        R2 = R + 7200
        call(R2, "SubagentStart")
        body += rec_coord("Budget: USD 1.0\nTime: min 5\nGo on with the check.", ts=datetime.datetime.fromtimestamp(R2 + 1, datetime.timezone.utc).isoformat())
        open(tx, "w", encoding="utf-8", newline="\n").write(body)
        assert call(R2 + 2, "PostToolBatch", tool_calls=[dict(tool_name="Bash")]) is None, "after a raise to 2.21 / 15.0 min: 55% and 18%: no note until 0.75"
        st = load_state(tmp, "b1")
        assert abs(st["B"] - 2.21) < 1e-4 and abs(st["T"] - (max(10, 171 / 60.0) + 5)) < 0.01 and st["k"] == 1, st   # spent 1.21; 171 s active at the message (150 + 20 + 1)
        raise_log = [x for x in logged(tmp) if x["event"] == "raise"]
        assert len(raise_log) == 1 and raise_log[0]["add_usd"] == 1.0 and raise_log[0]["add_min"] == 5.0 and raise_log[0]["B_before"] == 1.0, raise_log
        body += rec_asst("c", 56000)                             # 1.21 + 0.56 = 1.77: 0.80 of 2.21
        open(tx, "w", encoding="utf-8", newline="\n").write(body)
        got = ctx(call(R2 + 30, "PostToolBatch", tool_calls=[dict(tool_name="Bash")]))
        assert got.startswith("Spent 1.77 of USD 2.21 (80%); ") and "hand back" not in got, "the schedule resumes above the new fraction: " + got
        assert call(R2 + 31, "PostToolBatch", tool_calls=[dict(tool_name="Bash")]) is None
        # the same raise is not applied twice; a tool result, another origin and the brief's own lines are no raise
        body += rec_result("Budget: USD 50\nTime: min 50") + rec_coord("Budget: USD 50", kind="peer") + rec_asst("d", 1000)
        open(tx, "w", encoding="utf-8", newline="\n").write(body)
        call(R2 + 40, "PostToolBatch", tool_calls=[dict(tool_name="Bash")])
        assert abs(load_state(tmp, "b1")["B"] - 2.21) < 1e-4 and len([x for x in logged(tmp) if x["event"] == "raise"]) == 1
        # a mid-run raise of the minutes only: the USD limit stays; time over before, not over after
        ev2 = dict(ev, agent_id="b2")
        tx2 = os.path.join(sess, "subagents", "agent-b2.jsonl")
        handle(dict(ev2, hook_event_name="SubagentStart"), now=T0)   # a new worker: no transcript yet
        open(tx2, "w", encoding="utf-8", newline="\n").write(rec_user("Budget: USD 5.00\nTime: min 3\n") + rec_asst("a", 1000))
        got = ctx(handle(dict(ev2, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), now=T0 + 200))
        assert got.startswith("Spent 0.01 of USD 5.00 (0%); 3.3 of 3 min (111%). If one or two"), got
        open(tx2, "a", encoding="utf-8", newline="\n").write(rec_coord("Time: min 4", ts=datetime.datetime.fromtimestamp(T0 + 210, datetime.timezone.utc).isoformat()))
        assert handle(dict(ev2, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), now=T0 + 220) is None
        st = load_state(tmp, "b2")
        assert st["B"] == 5.0 and abs(st["T"] - (3.5 + 4)) < 0.01, st   # 210 s = 3.5 min active at the message; + 4
        # the mid-run state: a hook added during a run counts from the transcript's start and reads the brief's lines
        ev3 = dict(ev, agent_id="b3")
        open(os.path.join(sess, "subagents", "agent-b3.jsonl"), "w", encoding="utf-8", newline="\n").write(rec_user("Budget: USD 0.20\nTime: min 2\n") + rec_asst("a", 15000))
        got = ctx(handle(dict(ev3, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), now=T0))
        assert got.startswith("Spent 0.15 of USD 0.20 (75%)"), got
        assert handle(dict(ev3, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), now=T0 + 1) is None, "two thresholds passed at once: one note, then quiet"

    # 5b. parallel calls in process, with a slow state write between load and save: the lock makes them take turns, so one block is sent
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "__statera__"))
        sess = os.path.join(tmp, "s")
        os.makedirs(os.path.join(sess, "subagents"))
        ev = dict(cwd=tmp, agent_id="d1", agent_type="murmuration:author", transcript_path=sess + ".jsonl")
        handle(dict(ev, hook_event_name="SubagentStart"), now=1.0)
        open(os.path.join(sess, "subagents", "agent-d1.jsonl"), "w", encoding="utf-8", newline="\n").write(rec_user("Budget: USD 1.00\nTime: min 100\n") + rec_asst("a", 160000))
        real_save, outs = globals()["save_state"], []

        def slow_save(root, aid, st):
            time.sleep(0.15)
            real_save(root, aid, st)

        globals()["save_state"] = slow_save
        try:
            threads = [threading.Thread(target=lambda: outs.append(handle(dict(ev, hook_event_name="PostToolUse", tool_name="Bash"), now=2.0))) for _ in range(4)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        finally:
            globals()["save_state"] = real_save
        assert len([o for o in outs if o]) == 1 and [o for o in outs if o][0]["decision"] == "block", outs
        assert load_state(tmp, "d1")["stops"] == 1

    # 6. the floor: a brief below it is logged as a warning and not raised; the start note says what the brief says
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "__statera__"))
        sess = os.path.join(tmp, "s")
        os.makedirs(os.path.join(sess, "subagents"))
        ev = dict(cwd=tmp, agent_type="murmuration:explorer", transcript_path=sess + ".jsonl")
        handle(dict(ev, hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="u1",
                    tool_input=dict(subagent_type="murmuration:explorer", name="explorer-w09-1", prompt="Your name is explorer-w09-1.\nBudget: USD 0.05\nTime: min 2\n")), now=5.0)
        handle(dict(ev, hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="u2",
                    tool_input=dict(subagent_type="murmuration:explorer", name="explorer-w09-2", prompt="Your name is explorer-w09-2.\nBudget: USD 0.30\nTime: min 3\n")), now=6.0)
        warns = [x for x in logged(tmp) if x["event"] == "warn"]
        assert [(x["name"], x["what"], x["value"], x["floor"]) for x in warns] == [("explorer-w09-1", "budget_usd", 0.05, 0.30), ("explorer-w09-1", "time_min", 2.0, 3.0)], warns
        # two parallel dispatches of one type with different figures: the start note does not guess
        got = ctx(handle(dict(ev, agent_id="c1", hook_event_name="SubagentStart"), now=7.0))
        assert "USD 0.05 and 2 minutes" not in got and "set by the `Budget: USD <number>`" in got, got
        tx = os.path.join(sess, "subagents", "agent-c1.jsonl")
        open(tx, "w", encoding="utf-8", newline="\n").write(rec_user("Your name is explorer-w09-1.\nBudget: USD 0.05\nTime: min 2\n") + rec_asst("a", 1000))
        assert [x for x in logged(tmp) if x["event"] == "start"][-1]["B"] == 3.0   # what the start note could know: the defaults
        handle(dict(ev, agent_id="c1", hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), now=8.0)
        st = load_state(tmp, "c1")
        assert st["B"] == 0.05 and st["T"] == 2.0, "the brief's figure stands, below the floor, and is not raised: %r" % st
        assert len([x for x in logged(tmp) if x["event"] == "warn"]) == 2, "one warning per figure, at the dispatch"
        # the second start sees no other record, but the first start marked it: it does not guess either (starts in either order)
        got2 = ctx(handle(dict(ev, agent_id="c3", hook_event_name="SubagentStart"), now=7.5))
        assert "USD 0.30 and 3 minutes" not in got2 and "set by the `Budget: USD <number>`" in got2, got2
        # a stale record is dropped and not used
        handle(dict(ev, hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="u3", tool_input=dict(subagent_type="murmuration:explorer", prompt="Budget: USD 9\n")), now=100.0)
        got = ctx(handle(dict(ev, agent_id="c2", hook_event_name="SubagentStart"), now=100.0 + PENDING_TTL + 5))
        assert "USD 3.00 and 20 minutes (the defaults for your role" in got, got

    # 6b. names: two dispatches of one type with the same figures and different names. A start carries nothing that ties it to a dispatch (agent_id, agent_type and the
    # session's fields only), so by arrival order it is a guess: the line says the name is unconfirmed and lists the candidates. The answer of the Agent tool carries `agentId`: it ties them.
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "__statera__"))
        sess = os.path.join(tmp, "s")
        os.makedirs(os.path.join(sess, "subagents"))
        ev = dict(cwd=tmp, agent_type="murmuration:explorer", transcript_path=sess + ".jsonl")

        def agent_call(hook, n, u, now, **kw):
            return handle(dict(ev, hook_event_name=hook, tool_name="Agent", tool_use_id=u, tool_input=dict(subagent_type="murmuration:explorer", name=n, prompt="Your name is %s.\nBudget: USD 1\nTime: min 9\n" % n), **kw), now=now)

        def starts(tmp):
            return [x for x in logged(tmp) if x["event"] == "start"]
        agent_call("PreToolUse", "explorer-w09-e", "u1", 1.0)
        agent_call("PreToolUse", "explorer-w09-f", "u2", 1.0001)
        for aid in ("x1", "x2"):   # no answer yet: arrival order
            got = ctx(handle(dict(ev, agent_id=aid, hook_event_name="SubagentStart"), now=2.0))
            assert "USD 1.00 and 9 minutes (from your brief)" in got, got   # the figures agree, so the note states them
        assert [(x["agent_id"], x.get("name_unconfirmed"), x.get("name_candidates")) for x in starts(tmp)] == [("x1", True, "explorer-w09-e,explorer-w09-f"), ("x2", True, "explorer-w09-e,explorer-w09-f")], starts(tmp)
        assert all(x["name"] == "murmuration-explorer-" + x["agent_id"] for x in starts(tmp)), "the id-based name stands in, not a guess"
        agent_call("PostToolUse", "explorer-w09-f", "u2", 3.0, tool_response=dict(status="completed", agentId="x1"))   # foreground: the answer comes after the start
        agent_call("PostToolUse", "explorer-w09-e", "u1", 3.0, tool_response=dict(status="completed", agentId="x2"))
        assert [(x["agent_id"], x["name"]) for x in logged(tmp) if x["event"] == "named"] == [("x1", "explorer-w09-f"), ("x2", "explorer-w09-e")]
        # the answers first (background): each start takes its own record by id, in any order, and the pool is untouched
        agent_call("PreToolUse", "explorer-w09-g", "u3", 10.0)
        agent_call("PreToolUse", "explorer-w09-h", "u4", 10.0001)
        agent_call("PostToolUse", "explorer-w09-g", "u3", 10.1, tool_response=dict(status="async_launched", agentId="x3"))
        agent_call("PostToolUse", "explorer-w09-h", "u4", 10.1, tool_response=dict(status="async_launched", agentId="x4"))
        assert sorted(os.listdir(os.path.join(tmp, "__statera__", ".harness", "pending"))) == [] and len(os.listdir(os.path.join(tmp, "__statera__", ".harness", "names"))) == 2
        for aid in ("x4", "x3"):
            handle(dict(ev, agent_id=aid, hook_event_name="SubagentStart"), now=11.0)
        assert [(x["agent_id"], x["name"], "name_unconfirmed" in x) for x in starts(tmp)[2:]] == [("x4", "explorer-w09-h", False), ("x3", "explorer-w09-g", False)], starts(tmp)[2:]
        assert not os.listdir(os.path.join(tmp, "__statera__", ".harness", "names")) and len([x for x in logged(tmp) if x["event"] == "named"]) == 2, "no `named` line when the start knew"
        # other agent types, calls inside a subagent and answers without an id leave nothing
        handle(dict(ev, hook_event_name="PostToolUse", tool_name="Agent", tool_use_id="u5", tool_input=dict(subagent_type="general-purpose", name="z"), tool_response=dict(agentId="x9")), now=12.0)
        handle(dict(ev, hook_event_name="PostToolUse", tool_name="Agent", tool_use_id="u5", tool_input=dict(subagent_type="murmuration:explorer", name="z"), tool_response="done"), now=12.0)
        assert not os.path.exists(os.path.join(tmp, "__statera__", ".harness", "x9.json")) and len(logged(tmp)) == 6, len(logged(tmp))

    # 6c. three dispatches of one type in every awkward order (reproducer-w08-5's two, and all the others are enumerated by __instrumenta__/w08_c12_orders.py): each start is confirmed
    # with its true name or unconfirmed with candidates that include it
    for order in ("P0 P1 S1 P2 A1 S0 A2 S2 A0", "P0 P1 S0 P2 S1 A0 S2 A2", "P0 P1 P2 S2 S1 S0 A0 A1 A2", "P0 P1 P2 A2 A1 A0 S1 S0 S2"):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "__statera__"))
            ev = dict(cwd=tmp, agent_type="murmuration:explorer", transcript_path=os.path.join(tmp, "s.jsonl"))
            names = ["explorer-w09-e", "explorer-w09-f", "explorer-w09-g"]
            now = 1.0
            for step in order.split():
                i, now = int(step[1]), now + 0.01
                call = dict(subagent_type="murmuration:explorer", name=names[i], prompt="Your name is %s.\nBudget: USD 1\nTime: min 9\n" % names[i])
                if step[0] == "P":
                    handle(dict(ev, hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="u%d" % i, tool_input=call), now=now)
                elif step[0] == "A":
                    handle(dict(ev, hook_event_name="PostToolUse", tool_name="Agent", tool_use_id="u%d" % i, tool_input=call, tool_response=dict(agentId="x%d" % i)), now=now)
                else:
                    handle(dict(ev, agent_id="x%d" % i, hook_event_name="SubagentStart"), now=now)
            for x in [x for x in logged(tmp) if x["event"] == "start"]:
                true = names[int(x["agent_id"][1])]
                assert (x["name"] == true and not x.get("name_unconfirmed")) or (x.get("name_unconfirmed") and true in x["name_candidates"].split(",")), (order, x)
    # an agent id that is not a file name is ignored; the lab path sits in the note as a JSON string
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "__statera__", ".harness", "pending"))
        ev = dict(cwd=tmp, agent_type="murmuration:explorer", transcript_path=os.path.join(tmp, "s.jsonl"))
        call = dict(subagent_type="murmuration:explorer", name="n", prompt="Your name is n.\n")
        handle(dict(ev, hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="u0", tool_input=call), now=1.0)
        handle(dict(ev, hook_event_name="PostToolUse", tool_name="Agent", tool_use_id="u0", tool_input=call, tool_response=dict(agentId="../x0")), now=2.0)
        assert os.listdir(os.path.join(tmp, "__statera__", ".harness", "pending")) and not os.path.exists(os.path.join(tmp, "__statera__", ".harness", "names")), "the answer with an unsafe id is dropped"
    assert quote_path('/a "b"\\c\n') == '/a \\"b\\"\\\\c\\n' and quote_path("/é") == "/é" and quote_path("\x7f") == "\\u007f"

    # 7. the registration: the check on PostToolBatch, the ceiling on PostToolUse, the dispatch on Agent
    import shlex
    hooks = json.load(open(os.path.join(HERE, "..", "hooks", "hooks.json"), encoding="utf-8"))["hooks"]

    def argv(h):   # a row's argument vector: exec form (`command` plus `args`) or the shell's own word splitting
        return [h["command"]] + h["args"] if "args" in h else shlex.split(h["command"])
    for event, matcher in (("SubagentStart", None), ("PostToolBatch", None), ("PostToolUse", None), ("SubagentStop", None), ("PreToolUse", "Agent|Task")):
        # either form is registered: the binary row (`${CLAUDE_PLUGIN_DATA}/bin/murmuration-hooks.exe budget`) or the Python row the launcher falls back to (`run_hook.py budget`)
        assert any((argv(h)[-2].endswith("run_hook.py") or argv(h)[-2].endswith("/bin/murmuration-hooks.exe")) and argv(h)[-1] == "budget" and g.get("matcher") == matcher for g in hooks[event] for h in g["hooks"]), (event, matcher)
    assert subprocess.run([sys.executable, os.path.abspath(__file__)], input="not json", capture_output=True, text=True, encoding="utf-8").returncode == 0

    # 8. the lean start: the registered command gives what `python3 budget.py` gives; the quiet path imports neither `re` nor `json`; the JSON reader and writer equal `json`
    import random
    # a binary row stands for the Python command the launcher runs in its place (the binary itself is tested by the installer and the replay)
    cmds = [["python3", "-S", "-I", os.path.join(HERE, "run_hook.py"), "budget"] if argv(h)[-2].endswith("/bin/murmuration-hooks.exe") else [a.replace("${CLAUDE_PLUGIN_ROOT}", os.path.dirname(HERE)) for a in argv(h)]
            for g in hooks["PostToolUse"] + hooks["SubagentStart"] for h in g["hooks"] if any("run_hook.py" in a or a.endswith("/bin/murmuration-hooks.exe") for a in argv(h)) and argv(h)[-1] == "budget"]
    assert cmds and all(c[:3] == ["python3", "-S", "-I"] for c in cmds), cmds
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "__statera__"))
        sub = os.path.join(tmp, "s", "subagents")
        os.makedirs(sub)
        open(os.path.join(sub, "agent-q1.meta.json"), "w", encoding="utf-8", newline="\n").write(json.dumps({"name": "explorer-w09-1"}))
        open(os.path.join(sub, "agent-q1.jsonl"), "w", encoding="utf-8", newline="\n").write(rec_user("Your name is explorer-w09-1.\nBudget: USD 100\nTime: min 100\n") + rec_asst("r1", 1000, cr=5000))
        ev = dict(cwd=tmp, agent_id="q1", agent_type="murmuration:explorer", transcript_path=os.path.join(tmp, "s.jsonl"), permission_mode="auto")
        for name in ("SubagentStart", "PostToolUse", "PostToolBatch"):   # the registered command, then the script run directly, on the same state
            outs = []
            for cmd in cmds[:1] + [None]:
                proc = subprocess.run(cmd if cmd else [sys.executable, os.path.abspath(__file__)], input=json.dumps(dict(ev, hook_event_name=name, tool_name="Bash", tool_calls=[])),
                                      capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}, encoding="utf-8")
                assert proc.returncode == 0 and not proc.stderr, (cmd, proc.returncode, proc.stderr)
                outs.append(proc.stdout)
            assert outs[0] == outs[1] or name == "SubagentStart", (name, outs)   # a second start of one worker is a resume: no note
        quiet = subprocess.run([sys.executable, "-S", "-I", "-c", "import sys; sys.path.insert(0, %r); import budget; budget.handle(%r); print(sorted(m for m in ('re', 'json', 'datetime', 'hashlib', 'glob') if m in sys.modules))" % (
            HERE, dict(ev, hook_event_name="PostToolUse", tool_name="Bash"))], capture_output=True, text=True, encoding="utf-8")
        assert quiet.stdout.strip() == "[]", ("the quiet path imported", quiet.stdout, quiet.stderr)
    rnd = random.Random(7)

    def anything(depth=0):
        kind = rnd.choice(["n", "t", "f", "i", "x", "s", "s", "u"] + (["l", "d"] if depth < 3 else []))
        if kind == "l":
            return [anything(depth + 1) for _ in range(rnd.randint(0, 3))]
        if kind == "d":
            return {"".join(rnd.choice("kz\u00e9\"") for _ in range(rnd.randint(0, 3))): anything(depth + 1) for _ in range(rnd.randint(0, 3))}
        if kind == "i":
            return rnd.randint(-10 ** rnd.randint(0, 20), 10 ** rnd.randint(0, 20))
        if kind == "x":
            return rnd.choice([0.0, 1e-7, 1.5, -2.25e22, 123456.789, 1e300])
        if kind == "s":
            return "".join(rnd.choice('ab "\\\n\t/') for _ in range(rnd.randint(0, 6)))
        if kind == "u":
            return "".join(chr(rnd.choice([0xe9, 0x4e2d, 0x1f600, 0x7f, 1])) for _ in range(3))
        return {"n": None, "t": True, "f": False}[kind]

    for _ in range(400):
        obj = anything()
        for sort in (False, True):
            assert handback.dumps(obj, sort_keys=sort) == json.dumps(obj, sort_keys=sort), obj
        assert handback.loads(json.dumps(obj)) == obj and handback.loads(json.dumps(obj, ensure_ascii=False).encode("utf-8")) == obj, obj
    for bad in ("", " ", "{", "[1,]", "{} x", "nul", "﻿{}", "[NaN, Infinity]x", '{"a": 1', "1 2"):
        try:
            handback.loads(bad)
        except ValueError:
            continue
        raise AssertionError("accepted: %r" % bad)
    assert handback.loads(" \n[NaN, -Infinity, 1e2, 3]\t")[1:] == [float("-inf"), 100.0, 3]
    # a `_json` that is missing, empty, half there or broken: reads and writes fall back to `json`, and a BOM or UTF-16/32 is rejected as the text path rejects it
    masks = ["sys.modules['_json'] = None", "sys.modules['_json'] = types.ModuleType('_json')",
             "import _json as r; m = types.ModuleType('_json'); m.encode_basestring_ascii = r.encode_basestring_ascii; m.make_scanner = lambda c: 1 / 0; sys.modules['_json'] = m"]
    for mask in masks:
        code = ("import sys, types; %s\nsys.path.insert(0, %r); import handback as h\nassert h.loads(b'{\"a\": [1, 2.5, \"\\\\u00e9\"]}') == {'a': [1, 2.5, '\\xe9']}\n"
                "assert h.dumps({'b': 1, 'a': ['\\xe9', None]}, sort_keys=True) == '{\"a\": [\"\\\\u00e9\", null], \"b\": 1}'\n"
                "for bad in (b'\\xef\\xbb\\xbf{}', '{}'.encode('utf-16'), '{}'.encode('utf-32'), b'{} x'):\n"
                "    try:\n        h.loads(bad)\n    except ValueError:\n        continue\n    raise SystemExit('accepted %%r' %% bad)\nprint('ok')") % (mask, HERE)
        done = subprocess.run([sys.executable, "-S", "-I", "-c", code], capture_output=True, text=True, encoding="utf-8")
        assert done.stdout.strip() == "ok", (mask, done.stdout, done.stderr[-300:])
    # 9. the profile (core/python/handback.py hook_profile): the lean reader agrees with profile.load_profile on the plugin's own profile; every state that is not a readable profile runs on the
    # research defaults and logs one `profile` line per lab (the binary has the same cases and gives the same lines)
    plug = os.path.dirname(HERE)
    if os.path.isfile(os.path.join(plug, "profile.json")) and os.path.isfile(os.path.join(HERE, "profile.py")):
        import profile as profile_module
        full, _ = profile_module.load_profile(plug)
        saved = os.environ["CLAUDE_PLUGIN_ROOT"]
        os.environ["CLAUDE_PLUGIN_ROOT"] = plug
        del handback._PROFILE[:]
        try:
            lean = handback.hook_profile()
        finally:
            os.environ["CLAUDE_PLUGIN_ROOT"] = saved
            del handback._PROFILE[:]
        assert lean["problem"] is None and {k: lean[k] for k in ("name", "prefix", "marker", "store", "scratch")} == {k: full[k] for k in ("name", "prefix", "marker", "store", "scratch")}, "the hooks' reader and profile.load_profile disagree"
        assert lean["roles"] == {r: (v["budget_usd"], v["time_min"], v["handback_check"]) for r, v in full["roles"].items()} and lean["other"] == (full["other_role"]["budget_usd"], full["other_role"]["time_min"])
    good = json.dumps(dict(name="x", prefix="x:", marker="__m__", store="__m__", scratch="__s__", other_role=dict(budget_usd=1, time_min=2), roles=dict(a=dict(budget_usd=1, time_min=2, handback_check="none"))))
    dup = good.replace('"name": "x"', '"name": "x", "name": "y"')
    cases = (("unset", None, "unset"), ("missing", None, "missing"), ("corrupt", "{not json", "unreadable"), ("duplicate key", dup, "unreadable"), ("NaN", good.replace("1, ", "NaN, ", 1), "unreadable"),
             ("a role with no budget", good.replace('"budget_usd": 1, "time_min": 2, "handback_check"', '"budget_usd": 0, "time_min": 2, "handback_check"'), "unreadable"),
             ("no other_role", good.replace('"other_role"', '"other"'), "unreadable"))
    for label, broken, status in cases:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as bare:
            if broken is not None:
                open(os.path.join(bare, "profile.json"), "w", encoding="utf-8", newline="\n").write(broken)
            os.makedirs(os.path.join(tmp, "__statera__"))
            env = dict(os.environ, CLAUDE_PLUGIN_ROOT=bare)
            env.pop("CLAUDE_PROJECT_DIR", None)
            if status == "unset":
                del env["CLAUDE_PLUGIN_ROOT"]
            outs = []
            for aid, role in (("p1", "reproducer"), ("p2", "explorer")):
                proc = subprocess.run([sys.executable, os.path.abspath(__file__)], env=env, capture_output=True, text=True, encoding="utf-8", cwd=tmp,
                                      input=json.dumps(dict(cwd=tmp, hook_event_name="SubagentStart", agent_id=aid, agent_type="murmuration:" + role, transcript_path=os.path.join(tmp, "s.jsonl"))))
                assert proc.returncode == 0 and not proc.stderr, (label, proc.returncode, proc.stderr)
                outs.append(json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"])
            assert "USD 2.00 and 15 minutes (the defaults" in outs[0] and "USD 3.00 and 20 minutes (the defaults" in outs[1], (label, outs)
            lines = [json.loads(x) for x in open(os.path.join(tmp, "__statera__", "harness.jsonl"), encoding="utf-8")]
            assert [x["event"] for x in lines] == ["profile", "start", "start"] and lines[0]["status"] == status and lines[0]["using"] == "research defaults", (label, lines)
            tried = os.path.join(os.path.realpath(tmp) if status == "unset" else bare, "profile.json")
            assert os.path.realpath(lines[0]["path"]) == os.path.realpath(tried) and os.path.isabs(lines[0]["path"]), (label, lines[0]["path"], tried)
            assert (lines[0]["cause"] == "CLAUDE_PLUGIN_ROOT unset") == (status == "unset"), (label, lines[0])
            pre = dict(cwd=tmp, hook_event_name="PreToolUse", tool_name="SubagentHandback", agent_id="p3", agent_type="murmuration:explorer", tool_input={"message": "m"})
            proc = subprocess.run([sys.executable, os.path.join(HERE, "handback.py")], env=env, capture_output=True, text=True, encoding="utf-8", cwd=tmp, input=json.dumps(pre))
            assert json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny", (label, "the report check runs on the research defaults")
            assert [json.loads(x)["event"] for x in open(os.path.join(tmp, "__statera__", "harness.jsonl"), encoding="utf-8")].count("profile") == 1, (label, "logged once")
    # a profile with a BOM, and one that is not research: read, not a problem (the lab is found by `marker`, the files go to `store`)
    for label, body in (("BOM", "\ufeff" + good), ("other plugin", good)):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as bare:
            open(os.path.join(bare, "profile.json"), "wb").write(body.encode("utf-8"))
            os.makedirs(os.path.join(tmp, "__m__"))
            env = dict(os.environ, CLAUDE_PLUGIN_ROOT=bare)
            proc = subprocess.run([sys.executable, os.path.abspath(__file__)], env=env, capture_output=True, text=True, encoding="utf-8", cwd=tmp,
                                  input=json.dumps(dict(cwd=tmp, hook_event_name="SubagentStart", agent_id="q1", agent_type="x:a", transcript_path=os.path.join(tmp, "s.jsonl"))))
            assert proc.returncode == 0 and "USD 1.00 and 2 minutes" in proc.stdout, (label, proc.stdout, proc.stderr)
            assert [json.loads(x)["event"] for x in open(os.path.join(tmp, "__m__", "harness.jsonl"), encoding="utf-8")] == ["start"], label
    # the lead's hand-off notice: below, at and above lead.handoff_at; once per session; silent in compact mode; the project override decides both keys; the tail of a long transcript
    notice_of = lambda answer: answer["hookSpecificOutput"]["additionalContext"]

    def lead_at(cont, at, over=None, ctx=0, sid="s1", tail=None, ev_name="handoff"):
        """Fire a main-thread PostToolBatch at a lab whose plugin profile has this policy; the notice text or None, then the harness log's handoff lines."""
        with tempfile.TemporaryDirectory() as lab, tempfile.TemporaryDirectory() as plug:
            pol = {"lead.continuity": {"value": cont, "source": "t"}, "lead.handoff_at": {"value": at, "source": "t"}}
            open(os.path.join(plug, "profile.json"), "w", encoding="utf-8", newline="\n").write(json.dumps({"name": "demo", "policy": pol}))
            os.makedirs(os.path.join(lab, handback.hook_profile()["store"]))
            if over is not None:
                os.makedirs(os.path.join(lab, ".murmuration"))
                open(os.path.join(lab, ".murmuration", "policy.json"), "w", encoding="utf-8", newline="\n").write(over)
            tpath = os.path.join(lab, "main.jsonl")
            open(tpath, "w", encoding="utf-8", newline="\n").write(rec_user("go") + rec_asst("a", 5, cr=ctx - 2) + (tail or ""))
            ev = dict(cwd=lab, hook_event_name="PostToolBatch", session_id=sid, transcript_path=tpath, tool_calls=[dict(tool_name="Bash")])
            old = os.environ.get("CLAUDE_PLUGIN_ROOT")
            os.environ["CLAUDE_PLUGIN_ROOT"] = plug
            try:
                got = [handle(ev), handle(ev)]
            finally:
                os.environ["CLAUDE_PLUGIN_ROOT"] = old
            log = os.path.join(lab, handback.hook_profile()["store"], "harness.jsonl")
            lines = [json.loads(x) for x in open(log, encoding="utf-8")] if os.path.exists(log) else []
            assert got[1] is None, "once per session"
            return (notice_of(got[0]) if got[0] else None), [{k: v for k, v in x.items() if k != "t"} for x in lines if x["event"] == ev_name]
    assert lead_at("handoff", 1000, ctx=999) == (None, []), "below"
    note, logged = lead_at("handoff", 1000, ctx=1000)
    assert note == HANDOFF_NOTICE and "lead.handoff_at" in note and not any(c.isdigit() for c in note), "at: a notice that names the key and no number"
    assert logged == [dict(event="handoff", session_id="s1", context_tokens=1000, handoff_at=1000, continuity="handoff")], logged
    assert lead_at("handoff", 1000, ctx=5000)[0] == HANDOFF_NOTICE, "above"
    assert lead_at("compact", 1000, ctx=500000) == (None, []), "compact mode: nothing"
    assert lead_at("handoff", "no threshold", ctx=500000, ev_name="handoff_misconfigured") == (None, [dict(continuity="handoff", event="handoff_misconfigured", missing="lead.handoff_at", session_id="s1")]), "a threshold that is not valid: one line in the log, once, no notice"
    assert lead_at("compact", "no threshold", ctx=500000, ev_name="handoff_misconfigured") == (None, []), "compact mode needs no threshold"
    assert lead_at("handoff", 1000, ctx=2000, over='{"policy": {"lead.handoff_at": {"value": 3000, "source": "t"}}}') == (None, []), "the override raises the threshold"
    assert lead_at("handoff", 1000, ctx=2000, over='{"policy": {"lead.handoff_at": {"value": 3000, "source": "t"}}, "plugins": {"demo": {"policy": {"lead.handoff_at": {"value": 1500, "source": "t"}}}}}')[0], "the plugin layer wins"
    assert lead_at("handoff", 1000, ctx=2000, over='{"policy": {"lead.continuity": {"value": "compact", "source": "t"}}}') == (None, []), "the override switches the mode"
    assert lead_at("handoff", 1000, ctx=2000, over='{not json')[0], "a malformed override is ignored"
    assert lead_at("handoff", 1000, ctx=2000, over='{"policy": {"lead.handoff_at": {"value": -1, "source": "t"}}}')[0], "an invalid entry leaves the layer below"
    sidechain = json.dumps({"isSidechain": True, "type": "assistant", "message": {"model": "m", "usage": {"input_tokens": 9999999}}}) + "\n"
    assert lead_at("handoff", 1000, ctx=999, tail=sidechain) == (None, []), "a sidechain record is not the lead's context"
    filler = "".join(json.dumps({"type": "user", "message": {"role": "user", "content": "x" * 1000}}) + "\n" for _ in range(1200))
    assert lead_at("handoff", 1000, ctx=1000, tail=filler)[0] is None, "a usage record beyond the tail is not read"
    assert lead_at("handoff", 1000, ctx=1000, tail=rec_asst("b", 1, cr=1500) + filler[:100000])[0], "the last usage record within the tail counts"
    print("PASS budget")


def _utf8_stdio():
    """Hook JSON and reports are UTF-8 on every OS, whatever the locale: `python -I` ignores PYTHONUTF8 and PYTHONIOENCODING, and a Windows pipe is otherwise read and written in the ANSI code page."""
    for stream, extra in ((sys.stdin, {}), (sys.stdout, {"newline": "\n"}), (sys.stderr, {"newline": "\n"})):
        try:
            stream.reconfigure(encoding="utf-8", **extra)
        except (AttributeError, ValueError, OSError):
            pass


def main():
    _utf8_stdio()
    try:
        event = loads(sys.stdin.buffer.read() or b"{}")
        answer = handle(event) if isinstance(event, dict) else None
        if answer:
            print(dumps(answer))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        selftest()   # any error here is a failure and must show
        sys.exit(0)
    try:
        code = main()
    except Exception:
        code = 0
    sys.exit(code)
