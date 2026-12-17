#!/usr/bin/env python3
"""Keep a registry of the subagents a lab project started: one line per agent in `<store>/agents.jsonl`.

Runs as a SubagentStart hook. It reads the hook JSON from stdin and does nothing outside an initialized lab (a folder with the profile's `marker`). Each line is
`{"id", "name", "role", "leaf", "ts"}`: the agent id, the name it was dispatched with, its role (the agent type without the profile's prefix), the leaf its brief names
(a `leaf: <path>` line, else null) and the start time. A resumed agent starts again but is registered once (a marker file `<store>/.harness/<agent_id>.registered`, made atomically).
The line is appended in one write, so agents that start together never interleave. The `registry_list` MCP tool and the resume brief read the file.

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
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
BINARY = handback.BINARY   # a Windows fd is text mode unless told otherwise


def entry(event):
    """The registry line (a dict) for a SubagentStart event, or None when it is not one the registry keeps."""
    aid, kind = event.get("agent_id"), event.get("agent_type")
    if event.get("hook_event_name") != "SubagentStart" or not isinstance(aid, str) or not aid or any(c in aid for c in "/\\\x00"):
        return None
    part = handback.role_part(kind)
    role = part if part is not None else (kind if isinstance(kind, str) else "")
    import datetime
    return dict(id=aid, name=handback.agent_name(event), role=role, leaf=handback.brief_line(event, "leaf"), ts=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))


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
            register(event)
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
        done = subprocess.run([sys.executable, os.path.abspath(__file__)], input=json.dumps(dict(cwd=cwd, hook_event_name="SubagentStart", **kw)), capture_output=True, text=True, env=env, encoding="utf-8")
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
        start("a1", "Your name is author-w01-1.\nleaf: __roadmap__/c/leaf.md\nGo.\n")
        start("a2", "Your name is reviewer-2.\nGo.\n", prefix + "reviewer")
        start("a1", "Your name is author-w01-1.\nleaf: __roadmap__/c/leaf.md\nGo.\n")   # resumed: no second line
        start("a3", "leaf: x.md\n", "general-purpose")
        got = lines()
        assert [list(x) for x in got] == [["id", "name", "role", "leaf", "ts"]] * 3, got
        assert [(x["id"], x["name"], x["role"], x["leaf"]) for x in got] == [("a1", "author-w01-1", "author", "__roadmap__/c/leaf.md"), ("a2", "reviewer-2", "reviewer", None),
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
