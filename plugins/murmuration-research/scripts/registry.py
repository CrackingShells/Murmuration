#!/usr/bin/env python3
"""Keep a registry of the subagents a lab project started: one line per agent in `<store>/agents.jsonl`.

Runs as a SubagentStart hook, and as a PreToolUse and PostToolUse hook on the Agent tool. It reads the hook JSON from stdin and does nothing outside an initialized lab (a folder with the profile's `marker`). Each line is
`{"id", "name", "role", "leaf", "ts"}`: the agent id, the name it was dispatched with, its role (the agent type without the profile's prefix), the leaf its brief names
(a `leaf: <path>` line, else null) and the start time. A resumed agent starts again but is registered once (a marker file `<store>/.harness/<agent_id>.registered`, made atomically).
The line is appended in one write, so agents that start together never interleave.

Claude Code writes the subagent's transcript after its SubagentStart hooks have run, and gives the hook no `agent_transcript_path`: at the start the brief is not on disk. The brief is
read from the dispatch instead: the PreToolUse on the Agent tool keeps the leaf and the name of the brief it sends in `<store>/.harness/briefs/`, the PostToolUse ties that record to the
agent id the answer names (as the budget hook does for its figures), and the start claims it, by id, else as the one fresh record of its agent type. When several records of the type are
fresh and unbound and differ, the start cannot tell which is its own: the leaf is then null and the name the agent type's (a wrong leaf is worse than none), and the answer that names
the agent completes the line later: the line is appended again with the leaf and the name, and readers keep the last line of an id. A brief read from a transcript
that is already there (a hook run offline, an older Claude Code) fills what the dispatch did not. The `registry_list` MCP tool and the resume brief read the file.

The file is a record for the lead and the humans, not an instruction: nothing in it is written by a model except the name and the leaf path, which come from the brief.
Anything unexpected is dropped and the hook exits 0.

    registry.py              read a hook event from stdin
    registry.py --selftest   check the script on a temporary project
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import handback  # noqa: E402  (a sibling script: the hooks' JSON reader and writer, the profile, the lab and the agent's name)

FILE = "agents.jsonl"
BRIEFS = "briefs"   # in the harness folder: `<t>-<tool_use_id>.json` per dispatch, and `bound/<agent_id>.json` once the answer has named the agent
TAIL = 1 << 20   # bytes of the registry's end read to find an agent's line
TTL = 600   # seconds a dispatch record waits for its start (the budget hook's PENDING_TTL)
TOOLS = ("Agent", "Task")
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
BINARY = handback.BINARY   # a Windows fd is text mode unless told otherwise


def brief_value(text, key):
    """The value of the first `<key>: value` line of a brief's text (as handback.brief_line reads it from a transcript), or None."""
    for line in (text or "").split("\n"):
        line = line.strip().lstrip("-* ").strip()
        if line.lower().startswith(key + ":"):
            return line[len(key) + 1:].strip().strip("`'\"") or None
    return None


def dispatch_record(tin):
    """What a dispatch says of its agent: the agent type, the leaf of the brief and the name it gives (`name` of the call, else the brief's `Your name is`)."""
    import re
    prompt = tin.get("prompt") if isinstance(tin.get("prompt"), str) else ""
    named = tin.get("name") if isinstance(tin.get("name"), str) and tin.get("name") else (re.search(r"Your name is ([a-z0-9-]+)", prompt) or [None, None])[1]
    return dict(type=str(tin.get("subagent_type") or ""), leaf=brief_value(prompt[:20000], "leaf"), name=named)


def briefs_dir(root, *more):
    return os.path.join(handback.harness_dir(root), BRIEFS, *more)


def use_id(event):
    import re
    return re.sub(r"[^A-Za-z0-9_-]", "", str(event.get("tool_use_id") or os.getpid()))


def safe_id(aid):
    return isinstance(aid, str) and bool(aid) and all(c.isascii() and (c.isalnum() or c in "_-") for c in aid)


def read_record(path):
    try:
        rec = handback.loads(open(path, "rb").read())
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def expire(folder, now):
    """Remove the records of `folder` that no start has claimed in TTL seconds."""
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        path = os.path.join(folder, name)
        try:
            if name.endswith(".json") and now - os.path.getmtime(path) > TTL:
                os.unlink(path)
        except OSError:
            pass


def put_record(path, rec):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(handback.dumps(rec))


def dispatch(event):
    """PreToolUse on the Agent tool: keep the leaf and the name of the brief for the SubagentStart that follows."""
    tin = event.get("tool_input")
    root = handback.lab_root(event) if isinstance(tin, dict) and event.get("tool_name") in TOOLS else None
    rec = dispatch_record(tin) if root else None
    if not rec or not handback.ours(rec["type"]):
        return None
    import time
    now = time.time()
    expire(briefs_dir(root), now)
    put_record(briefs_dir(root, "%014.3f-%s.json" % (now, use_id(event))), rec)
    return rec


def bind(event):
    """PostToolUse on the Agent tool: the answer names the new agent (`tool_response.agentId`). The dispatch's record moves to that id, which the start claims. When the agent has started
    already (its start saw several unbound records and could not tell its own) the record completes its line instead."""
    resp = event.get("tool_response")
    aid = resp.get("agentId") if isinstance(resp, dict) else None
    root = handback.lab_root(event) if event.get("tool_name") in TOOLS and safe_id(aid) else None
    if not root:
        return None
    import glob
    marker = os.path.join(handback.harness_dir(root), "%s.registered" % aid)
    for path in sorted(glob.glob(os.path.join(glob.escape(briefs_dir(root)), "*-%s.json" % use_id(event)))):
        rec = read_record(path)
        try:
            if rec is not None:
                bound = briefs_dir(root, "bound", aid + ".json")
                put_record(bound, rec)   # first, so that a start at work now finds it after it has written its line
                if os.path.exists(marker) and complete(root, aid, rec):
                    os.unlink(bound)
            os.unlink(path)
        except OSError:
            pass
    return None


def claim(root, kind, aid):
    """The dispatch record of the agent that starts: the one `bind` tied to its id, else the fresh unbound record of its agent type when that is the only one (it is removed: whoever removes
    the file owns the record) or when the records of the type all say the same. None when the start cannot tell its dispatch."""
    import glob
    import time
    now = time.time()
    if safe_id(aid):
        path = briefs_dir(root, "bound", aid + ".json")
        rec = read_record(path)
        if rec is not None:
            try:
                os.unlink(path)
            except OSError:
                pass
            return rec
    expire(briefs_dir(root), now)
    found = [(path, read_record(path)) for path in sorted(glob.glob(os.path.join(glob.escape(briefs_dir(root)), "*.json")))]
    found = [(path, rec) for path, rec in found if rec is not None and rec.get("type") == kind]
    if len(found) == 1:
        try:
            os.unlink(found[0][0])
        except OSError:
            return None
        return found[0][1]
    if found and all((rec.get("leaf"), rec.get("name")) == (found[0][1].get("leaf"), found[0][1].get("name")) for _, rec in found):
        return found[0][1]
    return None


def entry(event, dispatched=None):
    """The registry line (a dict) for a SubagentStart event, or None when it is not one the registry keeps. `dispatched` is the record of the dispatch (leaf and name), if the start has one."""
    aid, kind = event.get("agent_id"), event.get("agent_type")
    if event.get("hook_event_name") != "SubagentStart" or not isinstance(aid, str) or not aid or any(c in aid for c in "/\\\x00"):
        return None
    part = handback.role_part(kind)
    role = part if part is not None else (kind if isinstance(kind, str) else "")
    import datetime
    dispatched = dispatched or {}
    name = dispatched.get("name") if isinstance(dispatched.get("name"), str) and dispatched.get("name") else handback.agent_name(event)
    leaf = dispatched.get("leaf") if isinstance(dispatched.get("leaf"), str) and dispatched.get("leaf") else handback.brief_line(event, "leaf")
    return dict(id=aid, name=name, role=role, leaf=leaf, ts=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))


def register(event):
    """Append the agent to the lab's registry, once. Returns the line written or None."""
    root = handback.lab_root(event)
    line = entry(event) if root and handback.ours(event.get("agent_type")) else None
    if not line:
        return None
    top = os.path.realpath(root)
    store = os.path.join(root, handback.hook_profile()["store"])
    if os.path.lexists(store) and not handback.within(top, os.path.realpath(store)):
        sys.stderr.write("registry: the store folder %s leads outside the project: nothing is written\n" % store)
        return None   # the log lives in the store too: this one line to stderr is all that can be said
    harness = handback.harness_dir(root)
    if not handback.within(top, os.path.realpath(harness)):
        return None
    try:
        fd = os.open(os.path.join(harness, "%s.registered" % line["id"]), os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW | BINARY)
        os.close(fd)
    except FileExistsError:
        return None   # a resumed agent: registered at its first start
    except OSError:
        return None
    line = entry(event, claim(root, event.get("agent_type"), line["id"]))   # only the first start of an agent claims a dispatch: a resumed one would take another agent's
    text = append_line(root, line)
    if text:
        finish(root, line["id"])
    return text


def finish(root, aid):
    """After a start has written its line: complete it from a record the answer bound meanwhile (the answer came while the start was at work, after the claim had looked)."""
    path = briefs_dir(root, "bound", aid + ".json")
    rec = read_record(path)
    if rec is not None and complete(root, aid, rec):
        try:
            os.unlink(path)
        except OSError:
            pass


def append_line(root, line):
    """Append `line` to the registry in one write; the text written, or None when the file is a link or leaves the store (logged)."""
    text = handback.dumps(line) + "\n"
    path = os.path.join(handback.store_dir(root), FILE)
    try:
        if os.path.islink(path) or (os.path.lexists(path) and os.path.dirname(os.path.realpath(path)) != os.path.realpath(os.path.dirname(path))):
            raise OSError("is a link")
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | NOFOLLOW | BINARY)
    except OSError:
        handback.log_line(root, dict(event="registry_refused", agent_id=line["id"], file=os.path.relpath(path, root), why="the registry file is a link or leaves the store"))   # once: the marker above is made once
        return None
    try:
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)
    return text


def latest(root, aid):
    """The last registry line of agent `aid` in the last TAIL bytes of the file, or None."""
    path = os.path.join(handback.store_dir(root), FILE)
    try:
        if os.path.islink(path):
            return None
        with open(path, "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            fh.seek(max(0, size - TAIL))
            data = fh.read(TAIL)
    except OSError:
        return None
    found = None
    for raw in data.split(b"\n")[1 if size > TAIL else 0:]:
        try:
            rec = handback.loads(raw)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("id") == aid:
            found = rec
    return found


def complete(root, aid, rec):
    """The agent started before its answer named it, so its start could not tell its dispatch: its line has a null leaf and the type's name. Append the line again with what the dispatch says
    (readers keep the last line of an id). True when the agent has a line (completed or nothing to add), False when it has none yet."""
    line = latest(root, aid)
    if line is None:
        return False
    fix = {}
    if isinstance(rec.get("leaf"), str) and rec["leaf"] and not line.get("leaf"):
        fix["leaf"] = rec["leaf"]
    if isinstance(rec.get("name"), str) and rec["name"] and isinstance(line.get("name"), str) and line["name"].endswith("-" + aid[:8]) and line["name"] != rec["name"]:
        fix["name"] = rec["name"]   # a name that ends in the agent's id is the type's, made up by the start
    if fix:
        append_line(root, dict(line, **fix))
    return True


def _utf8_stdio():
    """Hook JSON is UTF-8 on every OS, whatever the locale."""
    for stream, extra in ((sys.stdin, {}), (sys.stdout, {"newline": "\n"}), (sys.stderr, {"newline": "\n"})):
        try:
            stream.reconfigure(encoding="utf-8", **extra)
        except (AttributeError, ValueError, OSError):
            pass


def main():
    _utf8_stdio()
    try:
        event = handback.loads(sys.stdin.buffer.read() or b"{}")
        if isinstance(event, dict):
            {"SubagentStart": register, "PreToolUse": dispatch, "PostToolUse": bind}.get(event.get("hook_event_name"), lambda _: None)(event)
    except Exception:
        pass
    return 0


def selftest():
    import json
    import subprocess
    import tempfile
    store = handback.pin_selftest_profile()
    prefix = handback.hook_profile()["prefix"]

    def fire(cwd, **kw):
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        done = subprocess.run([sys.executable, os.path.abspath(__file__)], input=json.dumps(dict(dict(cwd=cwd, hook_event_name="SubagentStart"), **kw)), capture_output=True, text=True, env=env, encoding="utf-8")
        assert done.returncode == 0 and done.stdout == "", (done.returncode, done.stdout, done.stderr)

    with tempfile.TemporaryDirectory() as tmp:
        fire(tmp, agent_id="a1", agent_type=prefix + "explorer")
        assert not os.listdir(tmp), "nothing outside a lab"
        os.makedirs(os.path.join(tmp, store))
        sub = os.path.join(tmp, "s", "subagents")
        os.makedirs(sub)

        def start(aid, text, kind=prefix + "author", **kw):
            path = os.path.join(sub, "agent-%s.jsonl" % aid)
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
            fire(tmp, agent_id=aid, agent_type=kind, agent_transcript_path=path, **kw)

        def lines():
            with open(os.path.join(tmp, store, FILE), encoding="utf-8") as fh:
                return [json.loads(x) for x in fh.read().splitlines()]
        start("a1", "Your name is author-w01-1.\nleaf: work/c/leaf.md\nGo.\n")
        start("a2", "Your name is reviewer-2.\nGo.\n", prefix + "reviewer")
        start("a1", "Your name is author-w01-1.\nleaf: work/c/leaf.md\nGo.\n")   # resumed: no second line
        start("a3", "leaf: x.md\n", "general-purpose")
        got = lines()
        assert [list(x) for x in got] == [["id", "name", "role", "leaf", "ts"]] * 3, got
        assert [(x["id"], x["name"], x["role"], x["leaf"]) for x in got] == [("a1", "author-w01-1", "author", "work/c/leaf.md"), ("a2", "reviewer-2", "reviewer", None),
                                                                              ("a3", "general-purpose-a3", "general-purpose", "x.md")], got
        assert all(len(x["ts"]) == 25 and x["ts"][10] == "T" for x in got), got
        before = open(os.path.join(tmp, store, FILE), "rb").read()
        for kw in (dict(agent_id=7), dict(agent_id=""), dict(agent_id="../x"), dict(), dict(agent_id="a9", hook_event_name="SubagentStop")):
            fire(tmp, **dict(dict(agent_type="x"), **kw)) if kw.get("hook_event_name") is None else subprocess.run(
                [sys.executable, os.path.abspath(__file__)], input=json.dumps(dict(cwd=tmp, **dict(dict(agent_type="x"), **kw))), capture_output=True, text=True, encoding="utf-8")
        assert open(os.path.join(tmp, store, FILE), "rb").read() == before, "only a SubagentStart of an agent with an id is kept"
        before = open(os.path.join(tmp, store, FILE), "rb").read()
        for kind in ("murmuration-lab:explorer", "other:builder", "x:y"):
            start("f-" + kind[:5], "Your name is somebody.\n", kind)
        assert open(os.path.join(tmp, store, FILE), "rb").read() == before, "another family's agents are not registered"
        start("a-bi", "Your name is explorer-1.\n", "Explore")
        assert lines()[-1]["role"] == "Explore", "an unprefixed built-in is"
        # a start as Claude Code makes it: no agent_transcript_path, and the agent's transcript is not on disk yet; the brief is known from the dispatch
        main = os.path.join(tmp, "s.jsonl")
        briefs = os.path.join(tmp, store, handback.HARNESS, BRIEFS)

        def sent(tool_use_id, prompt, kind=prefix + "author", **kw):
            fire(tmp, hook_event_name="PreToolUse", tool_name="Agent", tool_use_id=tool_use_id, tool_input=dict(subagent_type=kind, prompt=prompt, **kw))

        def answered(tool_use_id, aid):
            fire(tmp, hook_event_name="PostToolUse", tool_name="Agent", tool_use_id=tool_use_id, tool_response=dict(agentId=aid))

        def began(aid, kind=prefix + "author"):
            fire(tmp, agent_id=aid, agent_type=kind, transcript_path=main, session_id="s", prompt_id="p")

        def left():
            return sorted(os.path.join(d, f)[len(briefs) + 1:] for d, _, fs in os.walk(briefs) for f in fs)

        def last():
            return {x["id"]: (x["name"], x["leaf"]) for x in lines()}
        sent("t1", "Your name is author-d1.\nleaf: /w/one\nGo.\n")
        began("d1")
        assert last()["d1"] == ("author-d1", "/w/one") and left() == [], (last(), left())
        sent("t2", "leaf: /w/two\n", prefix + "author", name="given-name")   # the call's own name wins over the brief's
        began("d2")
        assert last()["d2"] == ("given-name", "/w/two") and left() == [], (last(), left())
        began("d3")   # no dispatch, no transcript: the type's name and no leaf
        assert last()["d3"] == ("%sauthor-d3" % prefix.replace(":", "-"), None), last()["d3"]
        # two dispatches at once with different leaves, the answers tied to the agents, the starts in the other order
        sent("t4", "Your name is author-d4.\nleaf: /w/four\n")
        sent("t5", "Your name is author-d5.\nleaf: /w/five\n")
        answered("t4", "d4")
        answered("t5", "d5")
        began("d5")
        began("d4")
        assert (last()["d4"], last()["d5"]) == (("author-d4", "/w/four"), ("author-d5", "/w/five")) and left() == [], (last(), left())
        # two at once, the first start before any answer: it cannot tell its own, nothing is guessed and nothing is removed; the answers then clear the records
        sent("t6", "Your name is author-d6.\nleaf: /w/six\n")
        sent("t7", "Your name is author-d7.\nleaf: /w/seven\n")
        began("d6")
        assert last()["d6"][1] is None and len(left()) == 2, (last()["d6"], left())
        answered("t6", "d6")   # the answer completes the line of the agent that has started
        answered("t7", "d7")
        assert last()["d6"] == ("author-d6", "/w/six") and sum(x["id"] == "d6" for x in lines()) == 2 and left() == ["bound/d7.json"], (last()["d6"], left())   # d7 waits for its start
        began("d7")
        assert last()["d7"] == ("author-d7", "/w/seven") and left() == [], (last()["d7"], left())
        # the order of a live run: both dispatches, the start of the first, its answer, the start of the second, its answer
        sent("t20", "Your name is impl-one.\nleaf: /w/one-e\n")
        sent("t21", "Your name is impl-two.\nleaf: /w/two-e\n")
        began("e1")
        answered("t20", "e1")
        began("e2")
        answered("t21", "e2")
        assert (last()["e1"], last()["e2"]) == (("impl-one", "/w/one-e"), ("impl-two", "/w/two-e")), (last()["e1"], last()["e2"])
        assert [x["id"] for x in lines()].count("e1") == 2 and [x["id"] for x in lines()].count("e2") == 1 and left() == [], (lines()[-4:], left())
        done = [x for x in lines() if x["id"] == "e1"]
        assert done[0]["ts"] == done[1]["ts"] and done[0]["role"] == done[1]["role"], done   # the completing line keeps the time and the role of the start
        answered("t20", "e1")   # an answer heard twice adds nothing
        assert [x["id"] for x in lines()].count("e1") == 2, lines()
        # the answer between a start's marker and its line: it binds, the start finishes its line from it
        open(os.path.join(tmp, store, handback.HARNESS, "e3.registered"), "w", encoding="utf-8", newline="\n").close()
        sent("t22", "Your name is impl-three.\nleaf: /w/three-e\n")
        answered("t22", "e3")
        assert left() == ["bound/e3.json"], left()
        root = os.path.realpath(tmp)
        append_line(root, dict(id="e3", name="murmuration-x-implementer-e3", role="implementer", leaf=None, ts="2026-01-01T00:00:00+00:00"))
        finish(root, "e3")
        assert last()["e3"] == ("impl-three", "/w/three-e") and left() == [], (last()["e3"], left())
        # two at once that say the same: the start takes it, whichever it is
        sent("t8", "leaf: /w/same\n")
        sent("t9", "leaf: /w/same\n")
        began("d8")
        assert last()["d8"][1] == "/w/same", last()["d8"]
        for t in ("t8", "t9"):
            answered(t, "d8")   # dropped: d8 has started (a stand-in for the answers of the two)
        assert left() == [], left()
        # a record of another agent type is not this one's; an expired one is nobody's; a resumed start takes nothing
        sent("t10", "leaf: /w/review\n", prefix + "reviewer")
        began("d10")
        assert last()["d10"][1] is None and left() != [], (last()["d10"], left())
        for f in left():
            os.utime(os.path.join(briefs, f), (1, 1))
        began("d11")
        assert last()["d11"][1] is None and left() == [], (last()["d11"], left())
        sent("t12", "leaf: /w/twelve\n")
        began("d1")   # d1 starts again: registered once, and the record stays for its own agent
        assert left() != [], left()
        began("d12")
        assert last()["d12"][1] == "/w/twelve" and left() == [], (last()["d12"], left())
        # a dispatch of another family or outside a lab is kept by nobody; a start of an unprefixed built-in is
        sent("t13", "leaf: /w/x\n", "other:builder")
        with tempfile.TemporaryDirectory() as bare:
            fire(bare, hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="t14", tool_input=dict(subagent_type=prefix + "author", prompt="leaf: /w/y\n"))
            assert not os.listdir(bare), "a dispatch outside a lab leaves nothing"
        fire(tmp, hook_event_name="PreToolUse", tool_name="Bash", tool_use_id="t15", tool_input=dict(command="leaf: /w/z"))
        fire(tmp, hook_event_name="PostToolUse", tool_name="Agent", tool_use_id="t16", tool_response="not a dict")
        assert left() == [], left()
        sent("t17", "leaf: /w/builtin\n", "general-purpose")
        began("d17", "general-purpose")
        assert last()["d17"] == ("general-purpose-d17", "/w/builtin"), last()["d17"]
        # links: the registry file or the store folder is never written through, and the refusal is logged once
        if hasattr(os, "symlink"):
            outside = os.path.join(tmp, "elsewhere")
            os.makedirs(outside)
            target = os.path.join(outside, "stolen.jsonl")
            os.rename(os.path.join(tmp, store, FILE), os.path.join(tmp, store, FILE + ".keep"))
            os.symlink(target, os.path.join(tmp, store, FILE))
            start("l1", "Your name is author-l1.\n")
            start("l1", "Your name is author-l1.\n")
            assert not os.path.exists(target), "no write through a linked registry file"
            log = [json.loads(x) for x in open(os.path.join(tmp, store, handback.LOG), encoding="utf-8")]
            assert [x["event"] for x in log].count("registry_refused") == 1 and log[-1]["agent_id"] == "l1", log
            os.remove(os.path.join(tmp, store, FILE))
            os.rename(os.path.join(tmp, store, FILE + ".keep"), os.path.join(tmp, store, FILE))
            lab2 = os.path.join(tmp, "lab2")
            os.makedirs(lab2)
            fire_store = os.path.join(lab2, store)
            os.symlink(outside, fire_store)
            fire(lab2, agent_id="l2", agent_type=prefix + "author")
            assert os.listdir(outside) == [], os.listdir(outside)
            os.remove(fire_store)
        for raw in ("not json", "[]", "null", ""):
            done = subprocess.run([sys.executable, os.path.abspath(__file__)], input=raw, capture_output=True, text=True, encoding="utf-8")
            assert done.returncode == 0 and done.stdout == "", raw
    print("PASS registry")


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        selftest()
        sys.exit(0)
    try:
        code = main()
    except Exception:
        code = 0
    sys.exit(code)
