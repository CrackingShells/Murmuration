#!/usr/bin/env python3
"""End-to-end check that a new lead can resume from the hand-off note (repository tool, not shipped; Python standard library only).

    python3 -I scripts/e2e_handoff.py          recorded transcripts and a stub host command: no model session, no tokens
    python3 -I scripts/e2e_handoff.py --live   the same scratch project, but the host command is `claude -p --plugin-dir ...` (spends tokens; not part of any gate)

One scratch project (a three-leaf roadmap made by the vendored roadmap tool, the agent registry in the shape the SubagentStart hook writes, one open review and one closed) is built, and the software plugin's own scripts are run on it:
  1. the budget hook, fed a recorded main-thread transcript, sends one hand-off notice when the context reaches `lead.handoff_at` (a project override sets it low),
     none below it, none a second time, and none under `lead.continuity = "compact"`;
  2. `handoff.py write` writes the note; `handoff.py start --run` runs the command the user configured (here a stub that reads ONLY the note and answers from it);
  3. a script scores the answers (roadmap status, open reviews, registry) against the project's files; a note with a section cut out must score worse, so the scorer is not a tautology;
  4. auto-compaction firing first (the context is below `lead.handoff_at`, so no notice): the SessionStart `compact` brief is scored by the same scorer, in `handoff` and in `compact` mode;
     the decisions the lead made live only in its context (no file holds them), so the brief cannot return them: reported as a gap, not as a pass;
  5. the ledger takes the `handoff` and `restart` lines of harness.jsonl beside its own restart record without a line left unread.
The scratch project is removed afterwards. Exit 0 when every check passes.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(REPO, "plugins", "murmuration-software")
SCRIPTS = os.path.join(PLUGIN, "scripts")
MARKER, STORE = "__roadmap__", "__instrumenta__"
LEAVES = {"alpha": "done", "beta": "inprogress", "gamma": "planned"}
AGENTS = [("a1", "implementer-beta", "implementer", "beta"), ("r1", "reviewer-alpha", "reviewer", "alpha"), ("r2", "reviewer-beta", "reviewer", "beta")]   # role as the registry hook stores it: without the plugin prefix

STUB = r'''
import json, re, sys
message = sys.argv[1]
path = re.search(r"hand-off note (\S+):", message).group(1)
text = open(path, encoding="utf-8").read()   # the stub reads the note and nothing else
def section(name):
    m = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(name), text, re.M | re.S)
    return m.group(1) if m else ""
road = section("Roadmap status")
def names(label):
    m = re.search(r"%s: ([^;\n]+)" % label, road)
    return sorted(x.strip() for x in m.group(1).split(",")) if m else []
reviews = re.findall(r"^- (\S+) \(leaf", section("Open reviews"), re.M)
registry = re.findall(r"^- (\S+):", section("Agent registry"), re.M)
count = lambda word: sum(int(n) for n in re.findall(r"(\d+) %s" % word, road))
print("ANSWER " + json.dumps(dict(in_progress=names("in progress"), planned=count("planned"), done=count("done"), open_reviews=sorted(reviews), registry=sorted(registry))))
'''


def rdm(tmp, *args):
    """The vendored roadmap tool, the only thing that writes a roadmap in the shape the resume brief reads."""
    done = subprocess.run(["bash", os.path.join(PLUGIN, "skills", "managing-roadmaps", "scripts", "dirtree-rdm.sh")] + list(args), cwd=tmp, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise RuntimeError("dirtree-rdm %s: %s" % (" ".join(args), done.stderr.strip()))


def section(aid, kind, text):
    """A hand-back section as the SubagentStop hook frames it."""
    sys.path.insert(0, SCRIPTS)
    import handback
    body = text.encode("utf-8")
    return ("## hand-back 1 | 2026-12-17T10:00:00+00:00 | agent_id=%s type=%s event=SubagentStop status=delivered bytes=%d sha256=%s\n%s\n\n" % (aid, kind, len(body), "0" * 12, handback.FRAME)).encode("utf-8") + body + b"\n"


def build(tmp):
    os.makedirs(os.path.join(tmp, MARKER))
    rdm(tmp, "init", MARKER + "/camp")
    for name in LEAVES:
        rdm(tmp, "add", "%s/camp/%s.md" % (MARKER, name), "--title", name)
    for name, status in LEAVES.items():
        if status != "planned":
            rdm(tmp, "update", "%s/camp/%s.md" % (MARKER, name), status)
    os.makedirs(os.path.join(tmp, STORE, "handbacks"))
    with open(os.path.join(tmp, STORE, "agents.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for aid, name, role, leaf in AGENTS:
            fh.write(json.dumps(dict(id=aid, name=name, role=role, leaf="%s/camp/%s.md" % (MARKER, leaf), ts="2026-12-17T09:00:00+09:00")) + "\n")
    with open(os.path.join(tmp, STORE, "handbacks", "reviewer-alpha.md"), "wb") as fh:
        fh.write(section("r1", "murmuration-software:reviewer", "Looks right.\n\nverdict: ACCEPT\n"))


def truth(tmp):
    """What the files say, read here independently of handoff.py and of the resume brief."""
    reg = [json.loads(x) for x in open(os.path.join(tmp, STORE, "agents.jsonl"), encoding="utf-8")]
    closed = {f[:-3] for f in os.listdir(os.path.join(tmp, STORE, "handbacks")) if b"verdict: " in open(os.path.join(tmp, STORE, "handbacks", f), "rb").read()}
    return dict(in_progress=sorted(n for n, s in LEAVES.items() if s == "inprogress"), planned=sum(s == "planned" for s in LEAVES.values()), done=sum(s == "done" for s in LEAVES.values()),
                open_reviews=sorted(a["name"] for a in reg if "review" in a["role"] and a["name"] not in closed), registry=sorted(a["name"] for a in reg))


def from_brief(text):
    """The answers read out of the SessionStart brief (what a lead resumed by compaction sees)."""
    part = lambda head: (re.search(r"^## %s.*?\n(.*?)(?=^## |\Z)" % head, text, re.M | re.S) or [None, ""])[1]
    count = lambda word: sum(int(n) for n in re.findall(r"(\d+) %s" % word, part("Roadmap")))
    return dict(in_progress=sorted(os.path.basename(x)[:-3] for x in re.findall(r"^\s+in progress: (\S+)", part("Roadmap"), re.M)), planned=count("planned"), done=count("done"),
                open_reviews=sorted(re.findall(r"^- (\S+) \(", part("Open reviews"), re.M)), registry=sorted(re.findall(r"^- (\S+) \[", part("Agents"), re.M)))


def score(answer, want):
    """The keys of `want` the answer got right."""
    return [k for k in want if answer.get(k) == want[k]]


def env_for(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "MURMURATION"))}
    env.update(CLAUDE_PLUGIN_ROOT=PLUGIN, **extra)
    return env


def run_script(name, args, tmp, stdin=None, **extra):
    return subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, name)] + args, input=stdin, capture_output=True, text=True, encoding="utf-8", cwd=tmp, env=env_for(**extra))


def record(tmp, ctx, session="e2e-1"):
    """A recorded main-thread transcript whose last assistant request has this context size."""
    path = os.path.join(tmp, "main.jsonl")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps({"type": "user", "message": {"role": "user", "content": "go"}}) + "\n")
        fh.write(json.dumps({"type": "assistant", "requestId": "r", "message": {"id": "m", "model": "claude-opus-5-5", "content": [], "usage": dict(
            input_tokens=3, output_tokens=50, cache_read_input_tokens=ctx - 3, cache_creation_input_tokens=0)}}) + "\n")
    return dict(cwd=tmp, hook_event_name="PostToolBatch", session_id=session, transcript_path=path, tool_calls=[dict(tool_name="Bash")])


def policy(tmp, **entries):
    os.makedirs(os.path.join(tmp, ".murmuration"), exist_ok=True)
    with open(os.path.join(tmp, ".murmuration", "policy.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"policy": {k: {"value": v, "source": "e2e"} for k, v in entries.items()}}, fh)


def budget(tmp, event):
    done = subprocess.run([sys.executable, "-S", "-I", os.path.join(SCRIPTS, "budget.py")], input=json.dumps(event), capture_output=True, text=True, encoding="utf-8", cwd=tmp, env=env_for())
    return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] if done.stdout.strip() else None


def main(argv):
    live = "--live" in argv
    failures, tmp = [], tempfile.mkdtemp(prefix="e2e-handoff-")
    try:
        build(tmp)
        want = truth(tmp)

        # 1. the notice
        policy(tmp, **{"lead.handoff_at": 150000})
        below, at, again = budget(tmp, record(tmp, 149999)), budget(tmp, record(tmp, 150000)), budget(tmp, record(tmp, 190000))
        if below is not None or not at or "lead.handoff_at" not in at or again is not None:
            failures.append("notice: below %r, at %r, again %r" % (below, at, again))
        log = [json.loads(x) for x in open(os.path.join(tmp, STORE, "harness.jsonl"), encoding="utf-8")]
        if [(r["event"], r["context_tokens"], r["handoff_at"], r["continuity"]) for r in log if r["event"] == "handoff"] != [("handoff", 150000, 150000, "handoff")]:
            failures.append("notice: the harness.jsonl record is %r" % log)
        policy(tmp, **{"lead.handoff_at": 150000, "lead.continuity": "compact"})
        if budget(tmp, record(tmp, 400000, session="e2e-2")) is not None:
            failures.append("notice: compact mode sent one")
        print("%s hand-off notice: below, at, once, compact" % ("FAIL" if failures else "PASS"))

        # 2. the note and the start through a stub host command
        shutil.rmtree(os.path.join(tmp, ".murmuration"))
        done = run_script("handoff.py", ["write", "--goal", "Finish camp.", "--decision", "beta is built before gamma", "--constraint", "no push", "--done", "all leaves done",
                                         "--find", "where leaves are verified | src"], tmp)
        note = done.stdout.strip()
        if done.returncode or not os.path.isfile(note):
            failures.append("write: %s" % done.stderr)
            raise RuntimeError("no note")
        with open(os.path.join(tmp, "stub.py"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(STUB)
        if live:
            question = "\n\nThen answer only with JSON on one line prefixed ANSWER : keys in_progress (leaf names), planned (count), done (count), open_reviews (names), registry (names)."
            command = ["claude", "-p", "--plugin-dir", PLUGIN, "{message}" + question]
        else:
            command = [sys.executable, "-I", os.path.join(tmp, "stub.py"), "{message}"]
        started = run_script("handoff.py", ["start", "--run", "--host", "claude"], tmp, MURMURATION_HANDOFF_COMMAND=json.dumps(command))
        shown = re.search(r"^ANSWER (\{.*\})$", started.stdout, re.M)
        if started.returncode or not shown:
            failures.append("start: %s %s" % (started.stdout[-300:], started.stderr[-300:]))
            raise RuntimeError("no answer")
        right = score(json.loads(shown.group(1)), want)
        if len(right) != len(want):
            failures.append("resume: right on %s of %s; wanted %r, got %s" % (right, list(want), want, shown.group(1)))
        print("%s resume from the note: %d of %d answers match the files" % ("PASS" if len(right) == len(want) else "FAIL", len(right), len(want)))

        # 3. the scorer notices a lost section
        cut = re.sub(r"^## Agent registry\n.*?(?=^## )", "## Agent registry\n", open(note, encoding="utf-8").read(), flags=re.M | re.S)
        with open(note, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(cut)
        lost = subprocess.run([sys.executable, "-I", os.path.join(tmp, "stub.py"), "You are the new lead of this project. Read the hand-off note %s: x" % note], capture_output=True, text=True, encoding="utf-8")
        if len(score(json.loads(lost.stdout.split("ANSWER ", 1)[1]), want)) == len(want):
            failures.append("scorer: a note without its registry still scored full")
        print("%s scorer is not a tautology" % ("FAIL" if failures and failures[-1].startswith("scorer") else "PASS"))

        # 4. auto-compaction fires first: below handoff_at there is no notice, and the SessionStart brief reloads the state, in both modes
        for mode in ("handoff", "compact"):
            policy(tmp, **{"lead.handoff_at": 150000, "lead.continuity": mode})
            if budget(tmp, record(tmp, 120000, session="e2e-3-" + mode)) is not None:
                failures.append("compaction (%s): a notice came below the threshold" % mode)
            brief = run_script("resume_brief.py", [], tmp, stdin=json.dumps(dict(cwd=tmp, source="compact"))).stdout
            got = from_brief(brief)
            ok = score(got, want)
            if len(ok) != len(want):
                failures.append("compaction (%s): right on %s of %s; wanted %r, got %r" % (mode, ok, list(want), want, got))
            print("%s compact brief, %s mode: %d of %d answers match the files" % ("PASS" if len(ok) == len(want) else "FAIL", mode, len(ok), len(want)))
        shutil.rmtree(os.path.join(tmp, ".murmuration"))
        print("GAP decisions: no file holds the lead's decisions, so the compact brief cannot return them (the compaction summary and the hand-off note carry them); PreCompact: the plugin has no such hook")

        # 5. the ledger reads the log that holds the hand-off lines
        before = open(os.path.join(tmp, STORE, "harness.jsonl"), encoding="utf-8").read()
        events = sorted({json.loads(x)["event"] for x in before.splitlines()})
        led = run_script("ledger.py", ["--lab", tmp, "restart", "e2e-1", os.path.join(tmp, "main.jsonl"), "--brief-tokens", "160", "--brief-files", "1"], tmp)
        shown = run_script("ledger.py", ["--lab", tmp, "show"], tmp)
        read = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import ledger; r, bad = ledger.read_log(sys.argv[2]); print(len(r), bad)", SCRIPTS, os.path.join(tmp, STORE)],
                              capture_output=True, text=True, env=env_for())
        total = len(before.splitlines())
        problems = []
        if "handoff" not in events or "restart" not in events:
            problems.append("the log lacks the hand-off lines: %s" % events)
        if led.returncode or shown.returncode or json.loads(shown.stdout or "{}").get("lines_not_read") != 0:
            problems.append("ledger: %s %s %s" % (led.stderr[-200:], shown.stderr[-200:], shown.stdout[-200:]))
        if read.stdout.split() != [str(total), "0"]:
            problems.append("ledger.read_log read %r of %d lines" % (read.stdout, total))
        failures += problems
        print("%s ledger reads a harness.jsonl with %s" % ("FAIL" if problems else "PASS", "+".join(events)))
    except RuntimeError:
        pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for f in failures:
        print("FAIL", f)
    print("FAIL" if failures else "PASS", "e2e_handoff", len(failures), "failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
