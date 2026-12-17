#!/usr/bin/env python3
"""End-to-end check that a new lead can resume from the hand-off note (repository tool, not shipped; Python standard library only).

    python3 -I scripts/e2e_handoff.py          recorded transcripts and a stub host command: no model session, no tokens
    python3 -I scripts/e2e_handoff.py --live   the same scratch project, but the host command is `claude -p --plugin-dir ...` (spends tokens; not part of any gate)

One scratch project (a three-leaf roadmap, an agent registry, one open review and one closed) is built, and the software plugin's own scripts are run on it:
  1. the budget hook, fed a recorded main-thread transcript, sends one hand-off notice when the context reaches `lead.handoff_at` (a project override sets it low),
     none below it, none a second time, and none under `lead.continuity = "compact"`;
  2. `handoff.py write` writes the note; `handoff.py start --run` runs the command the user configured (here a stub that reads ONLY the note and answers from it);
  3. a script scores the answers (roadmap status, open reviews, registry) against the project's files; a note with a section cut out must score worse, so the scorer is not a tautology;
  4. compact mode: the SessionStart `compact` brief is checked against the same files. Until the software plugin's resume-brief provider exists it prints nothing: that is
     reported as PENDING, not as a pass.
The scratch project is removed afterwards. Exit 0 when 1 to 3 pass and 4 passes or is pending.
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
LEAVES = {"alpha": "Done", "beta": "In Progress", "gamma": "Planned"}
AGENTS = [("a1", "implementer-beta", "murmuration-software:implementer", "beta"), ("r1", "reviewer-alpha", "murmuration-software:reviewer", "alpha"),
          ("r2", "reviewer-beta", "murmuration-software:reviewer", "beta")]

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


def build(tmp):
    os.makedirs(os.path.join(tmp, MARKER, "camp"))
    rows = "".join("| `%s.md` | Leaf Task | %s |\n" % (n, s) for n, s in LEAVES.items())
    with open(os.path.join(tmp, MARKER, "camp", "README.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# Camp\n\n## Nodes\n| Node | Type | Status |\n|:--|:--|:--|\n" + rows)
    os.makedirs(os.path.join(tmp, STORE, "handbacks"))
    with open(os.path.join(tmp, STORE, "agents.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for aid, name, role, leaf in AGENTS:
            fh.write(json.dumps(dict(id=aid, name=name, role=role, leaf=leaf + ".md", ts="2026-12-17T09:00:00Z")) + "\n")
    with open(os.path.join(tmp, STORE, "handbacks", "reviewer-alpha.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("Looks right.\n\nverdict: ACCEPT\nfindings:\n")


def truth(tmp):
    """What the files say, read here independently of handoff.py."""
    status = {}
    for line in open(os.path.join(tmp, MARKER, "camp", "README.md"), encoding="utf-8"):
        m = re.match(r"^\| `(\w+)\.md` \| Leaf Task \| ([^|]+?) \|", line)
        if m:
            status[m.group(1)] = m.group(2)
    reg = [json.loads(x) for x in open(os.path.join(tmp, STORE, "agents.jsonl"), encoding="utf-8")]
    closed = {f[:-3] for f in os.listdir(os.path.join(tmp, STORE, "handbacks")) if re.search(r"^verdict: \w", open(os.path.join(tmp, STORE, "handbacks", f), encoding="utf-8").read(), re.M)}
    return dict(in_progress=sorted(n for n, s in status.items() if s == "In Progress"), planned=sum(s == "Planned" for s in status.values()), done=sum(s == "Done" for s in status.values()),
                open_reviews=sorted(a["name"] for a in reg if a["role"].endswith("reviewer") and a["name"] not in closed), registry=sorted(a["name"] for a in reg))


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

        # 4. compact mode: the SessionStart brief
        brief = run_script("resume_brief.py", [], tmp, stdin=json.dumps(dict(cwd=tmp, source="compact"))).stdout
        if not brief.strip():
            print("PENDING compact brief: the software resume-brief provider is not in this tree (software_hooks); the PreCompact keep-list does not exist either")
        else:
            lacking = [k for k, v in want.items() if isinstance(v, list) and any(n not in brief for n in v)]
            if lacking:
                failures.append("compact brief lacks %s" % lacking)
            print("%s compact brief carries the same state" % ("FAIL" if lacking else "PASS"))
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
