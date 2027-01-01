#!/usr/bin/env python3
"""Golden outputs of the research plugin's hooks: the behaviour the core extraction must not change (repository tool, not shipped).

Each scenario of PAYLOADS builds a temporary lab, fires hook events at it in order, and records, per step, stdout and exit code, and at the end every file of the lab
(`harness.jsonl`, the hand-backs, the budget state, `user_words.md`). A scenario runs through the Python entry (`main()` of plugins/murmuration-research/scripts, in a fresh
process) and, where the binary has all its hooks, through the `testclock` build of the binary; one with a `budget` step runs through the binary only, since that hook has no Python side. What varies by run is fixed, not filtered: the clock (MURMURATION_NOW for the
binary, the same value patched into `time.time` and `datetime.datetime.now` for Python), TZ=UTC, the home folder (an empty temporary one), and the temporary lab's path, which becomes `<LAB>`.

    python3 -I scripts/golden_hooks.py --check [--no-binary]   replay and compare byte for byte with core/tests/golden/*.json (exit 1 on any difference); for the groups of EQUAL, the
                                                               binary must also equal the Python hooks; then run scripts/check_core_generic.py
    python3 -I scripts/golden_hooks.py --record [--no-binary]  record the goldens that do not exist yet, and the scenarios a golden does not hold yet; a recorded scenario is never rewritten (a changed one is a regression)

`profile_states.json` holds the scenarios of EXTRA: the hooks on a missing, unopenable, BOM-led or other plugin's profile, and malformed stdin. A budget scenario stays only if it alone catches the bugs its
comment names (its output is read against the design, since no second implementation vouches for it). A scenario names its `plugin` root: None is plugins/murmuration-research, "unset" has no CLAUDE_PLUGIN_ROOT, a dict of files is a temporary plugin root (`<PLUG>`).

The binary is built from core/rust (else plugins/murmuration-research/rust) with `--features testclock` into a target folder of its own (`<crate>/target/golden-harness`, emptied before the build and
deleted after the run; $CARGO_TARGET_DIR is ignored, so a binary of other sources cannot be the one tested). The scenarios with plugin "unset" run the binary with no CLAUDE_PLUGIN_ROOT: it finds the scripts above itself.
"""
import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(REPO, "plugins", "murmuration-research")
GOLDEN = os.path.join(REPO, "core", "tests", "golden")
HOOKS = ("budget", "handback", "resume_brief", "user_words", "git_guard", "registry", "leaf_report")
STATES = "profile_states"
HANDOFF = "handoff"
BINARY_HOOKS = ("budget", "handback", "git_guard", "registry")
EQUAL = (STATES, "git_guard", "registry", "leaf_report")   # the groups on which the binary must equal the Python hooks
T0 = 1781000000.0   # the clock of the first step; a step names its own offset


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


# ---- transcripts, as Claude Code writes them ----

def rec_user(text):
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"


def rec_coord(text, t):
    return json.dumps({"type": "user", "isMeta": True, "origin": {"kind": "coordinator"}, "timestamp": iso(t),
                       "message": {"role": "user", "content": "The coordinator sent a message while you were working:\n" + text + "\n\nAddress this before completing your current task."}}) + "\n"


def rec_queued(text, t):   # a message to a worker that is still running: an attachment
    return json.dumps({"type": "attachment", "timestamp": iso(t), "attachment": {"type": "queued_command", "prompt": text, "origin": {"kind": "coordinator"}}}) + "\n"


def rec_asst(rid, out, cr=0, cw=0, model="claude-sonnet-5-5", inp=2, chars=0, stop=None):   # `stop`: the reply's `stop_reason`, which a finished one has
    return json.dumps({"type": "assistant", "requestId": rid, "message": {"id": "m" + rid, "model": model, "content": [{"type": "text", "text": "x" * chars}], **({"stop_reason": stop} if stop else {}),
                                                                           "usage": dict(input_tokens=inp, output_tokens=out, cache_read_input_tokens=cr, cache_creation_input_tokens=cw)}}) + "\n"


def usd_asst(rid, usd):
    return rec_asst(rid, int(round(usd / 10 * 1e6)))


TX = "s/subagents/agent-%s.jsonl"
META = "s/subagents/agent-%s.meta.json"


def worker(aid, atype="murmuration:reproducer", mode="auto"):
    return dict(agent_id=aid, agent_type=atype, transcript_path="{LAB}/s.jsonl", permission_mode=mode)


def step(hook, event, dt=0.0, write=None):
    return dict(hook=hook, event=event, dt=dt, write=write or {})


def lab(files=None, steps=(), hook=None, name=None, labless=False, plugin=None, marker="__statera__", scripts=False):
    """`scripts`: a temporary plugin root also gets the plugin's scripts, for a hook the binary hands to Python (it runs them from `$CLAUDE_PLUGIN_ROOT/scripts`)."""
    return dict(hook=hook, files=dict(files or {}), steps=list(steps), labless=labless, plugin=plugin, marker=marker, scripts=scripts)


def raw(text):
    """A step whose stdin is these bytes (hex), whatever they are."""
    return {"__raw_hex__": text.hex()}


SOFT = {"name": "soft", "prefix": "soft:", "marker": "__soft__", "store": "__soft_store__", "scratch": "__soft_scratch__", "resume_brief": "none",
        "other_role": {"budget_usd": 0.5, "time_min": 4, "source": "golden"},
        "roles": {"scribe": {"budget_usd": 4, "time_min": 12, "model": "sonnet", "handback_check": "report"}, "critic": {"budget_usd": 1, "time_min": 6, "model": "sonnet", "handback_check": "none"}}}


GIT_DIRTY = {".git/HEAD": "ref: refs/heads/main\n", ".git/objects/.keep": "", ".git/refs/heads/.keep": "", "a.txt": "changed\n"}   # a repository with an untracked file: dirty
GIT_CLEAN = {".git/HEAD": "ref: refs/heads/main\n", ".git/objects/.keep": "", ".git/refs/heads/.keep": ""}


def git_guard_scenarios():
    """The git guard on real PreToolUse payloads: each denied form, its safe form, other tools and events, and a tree git cannot read."""
    def bash(command, **more):
        return step("git_guard", dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input=dict(command=command), **more))
    denied = ["git checkout -- a.txt", "git restore .", "git stash", "git -C . stash push -m x", "cd . && git restore a.txt", "/usr/bin/git checkout .", "g'i't stash",
              "GIT_DIR=.git git rebase -x true main", "git -c a=b config k v", "git -c alias.x=restore x .", "bash -c 'git stash'", "git rebase --exec true main", "git config --add a.b c",
              "GIT=git; $GIT stash", "g${E}it stash", "$'\\x67it' stash", "git $S", "echo $(git stash)", "git --git-dir=.git --work-tree=. restore ."]
    safe = ["git status", "git stash list", "git restore --staged a.txt", "git checkout -b topic", "env -u GIT_DIR -u GIT_WORK_TREE git rebase -x true main", "git config --get user.name",
            "git log --oneline", "ls -la", "echo hello", "git commit -m 'git stash'", "make test", ""]
    out = {}
    out["denied_in_a_dirty_tree"] = lab(GIT_DIRTY, [bash(c) for c in denied])
    out["safe_forms_in_a_dirty_tree"] = lab(GIT_DIRTY, [bash(c) for c in safe])
    out["clean_tree"] = lab(GIT_CLEAN, [bash(c) for c in ("git stash", "git restore a.txt", "git checkout -- a.txt", "git rebase -x true main", "git config k v", "git push")])
    out["not_a_repository"] = lab({}, [bash(c) for c in ("git stash", "git restore .", "git checkout -- x", "git status")])
    sub = dict(agent_id="a1", agent_type="murmuration:author")
    out["subagent_push"] = lab(GIT_CLEAN, [bash("git push origin main", **sub), bash("git push origin main"), bash("git -c alias.p=push p", **sub), bash("git status", **sub),
                                           step("git_guard", dict(hook_event_name="PreToolUse", tool_name="mcp__git-cmds__git_push", tool_input=dict(path="{LAB}"), **sub)),
                                           step("git_guard", dict(hook_event_name="PreToolUse", tool_name="mcp__git-cmds__git_push", tool_input=dict(path="{LAB}")))])
    other = lambda kind: dict(agent_id="a2", agent_type=kind)
    out["other_families_and_built_ins"] = lab(GIT_CLEAN, [bash("git push origin main", **other(k)) for k in ("murmuration-software:implementer", "other:builder", "general-purpose", "Explore")])
    # scope after the rename: the research profile's prefix and its alias are the family's own (guarded); the software plugin's names and the research names do not cross over
    own = lambda aid, kind: step("git_guard", dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input=dict(command="git push origin main"), agent_id=aid, agent_type=kind))
    out["scope_current_prefix_and_alias_are_ours"] = lab(GIT_CLEAN, [own("c%d" % i, k) for i, k in enumerate(("murmuration-research:author", "murmuration:author", "murmuration-research:", "murmuration:", "murmuration-software:implementer", "murmuration-software:"))])
    software = open(os.path.join(REPO, "plugins", "murmuration-software", "profile.json"), encoding="utf-8").read()
    out["scope_software_ignores_the_research_names"] = lab(GIT_CLEAN, [own("c%d" % i, k) for i, k in enumerate(("murmuration:author", "murmuration-research:explorer", "murmuration-software:implementer", "general-purpose"))],
                                                          plugin={"profile.json": software}, marker="__opificium__", scripts=True)
    forms = ["git${IFS}stash", "\"git\"${IFS}stash", "git${IFS}restore${IFS}.", "function f { git stash; }; f", "time -p git stash", "stdbuf -oL git stash", "command -- git stash", "nice -n 5 git stash",
             "timeout 5 git stash", "env -i git stash", "env -S 'git stash'", "sudo -u x git stash", "xargs git stash", "find . -maxdepth 0 -exec git stash \\;", "setsid git stash", "nohup git stash",
             "exec git stash", "builtin command git stash", "! git stash", "{ git stash; }", "(git stash)", "true || git stash", "git switch -f main", "git switch --discard-changes main",
             "git checkout --pathspec-from-file=list.txt", "echo x > a.txt && git stash", "git stash push -m -h", "bash -c 'git${IFS}stash'", "eval \"g\"\"it\" stash", "git -C . stash",
             "git stash --help", "git checkout feature", "git status", "git log -1", "echo hello"]
    out["root_unset"] = lab(GIT_DIRTY, [bash(c) for c in forms] + [bash("git push", **dict(sub)), bash("git push", **other("x:y"))], plugin="unset")
    out["root_unset_clean"] = lab(GIT_CLEAN, [bash(c) for c in ("echo x > a.txt && git stash", "git status && git stash", "git stash", "git switch -f main")], plugin="unset")
    out["mcp_git_tools"] = lab(GIT_DIRTY, [step("git_guard", dict(hook_event_name="PreToolUse", tool_name="mcp__git-cmds__git_" + n, tool_input=ti))
                                           for n, ti in (("stash", {}), ("stash", dict(mode="list")), ("restore", dict(path="{LAB}")), ("status", {}), ("commit", dict(message="x")))])
    out["other_events"] = lab(GIT_DIRTY, [step("git_guard", e) for e in (
        dict(hook_event_name="PostToolUse", tool_name="Bash", tool_input=dict(command="git stash")), dict(hook_event_name="PreToolUse", tool_name="Read", tool_input=dict(file_path="git stash")),
        dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input="git stash"), dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input=dict(command=5)),
        dict(hook_event_name="PreToolUse", tool_name=7, tool_input=dict(command="git stash")), dict(hook_event_name="SessionStart"))]
        + [step("git_guard", t) for t in ("not json", "", "[]", "null", "{")])
    return out


def family_scenarios():
    """The agent registry and the leaf-report check, on a plugin whose profile has the `leaf_report` role (marker, store and prefix are the profile's, not the research lab's)."""
    soft = json.dumps(dict(SOFT, roles=dict(SOFT["roles"], builder={"budget_usd": 4, "time_min": 12, "model": "sonnet", "handback_check": "leaf_report"})))
    plug = {"profile.json": soft}

    def start(aid, kind, text, dt=0.0):
        return step("registry", dict(worker(aid, kind), hook_event_name="SubagentStart"), dt, {TX % aid: rec_user(text)})
    brief = "Your name is author-w01-1.\nleaf: __roadmap__/c/x.md\nGo.\n"
    registry = {
        "agents_jsonl": lab({}, [
            start("a1", "murmuration:author", brief), start("a2", "murmuration:reviewer", "Your name is reviewer-2.\nGo.\n", 5.0), start("a1", "murmuration:author", brief, 9.0),
            start("a3", "general-purpose", "- Leaf: `x.md`\n", 10.0), step("registry", dict(worker("a4", "murmuration:author"), hook_event_name="SubagentStop"), 11.0),
            step("registry", dict(hook_event_name="SubagentStart", agent_type="x"), 12.0), step("registry", dict(worker("", "x"), hook_event_name="SubagentStart"), 13.0),
            step("registry", dict(worker("../x", "x"), hook_event_name="SubagentStart"), 14.0), step("registry", dict(worker("a5", "murmuration:author"), hook_event_name="SubagentStart"), 15.0)]),
        "profile_store": lab({}, [start("s1", "soft:scribe", "Your name is scribe-w01-a.\nleaf: l.md\nGo.\n"), start("s2", "other:scribe", "Your name is scribe-w01-b.\n", 1.0)],
                             plugin=plug, marker="__soft__", scripts=True),
        "no_lab": lab({}, [start("n1", "murmuration:author", "Your name is author-1.\n")], labless=True),
        "malformed_stdin": lab({}, [step("registry", t, float(i)) for i, t in enumerate(["not json", "", "[]", "null", "{", '{"hook_event_name": "SubagentStart", "agent_id": 7}'])])}

    def ask(aid, kind="soft:builder", text="Your name is builder-w01-a.\nleaf: __roadmap__/c/x.md\nreport: out/r.md\nGo.\n", dt=0.0, **more):
        ev = dict(dict(worker(aid, kind), hook_event_name="PreToolUse", tool_name="SubagentHandback", tool_input=dict(message="done"), agent_transcript_path="{LAB}/" + TX % aid), **more)
        return step("handback", ev, dt, {TX % aid: rec_user(text)} if text is not None else None)
    leaf = {
        "blocked_once_then_allowed": lab({}, [ask("b1"), ask("b1", dt=1.0, text=None), ask("b1", dt=2.0, text=None)], plugin=plug, marker="__soft__", scripts=True),
        "report_present": lab({"out/r.md": "done\n"}, [ask("b2")], plugin=plug, marker="__soft__", scripts=True),
        "empty_report": lab({"out/r.md": ""}, [ask("b3"), ask("b3", text=None)], plugin=plug, marker="__soft__", scripts=True),
        "no_report_named": lab({}, [ask("b4", text="Your name is builder-w01-b.\nGo.\n")], plugin=plug, marker="__soft__", scripts=True),
        "paths_out_of_the_lab": lab({}, [ask("b5", text="report: ../x.md\n"), ask("b6", text="report: /etc/x.md\n")], plugin=plug, marker="__soft__", scripts=True),
        "other_roles": lab({}, [ask("b7", "soft:scribe"), ask("b8", "soft:critic"), ask("b9", "other:builder"), ask("b10", "soft:builder", text=None, tool_name="Bash")], plugin=plug, marker="__soft__", scripts=True),
        "no_lab": lab({}, [ask("b11")], plugin=plug, marker="__soft__", labless=True, scripts=True)}
    registry["root_unset"] = lab({}, [start("u1", "x:builder", "Your name is builder-1.\nleaf: l.md\nGo.\n"), start("u2", "murmuration:author", "Your name is author-1.\n", 1.0)], plugin="unset")
    registry["other_family"] = lab({}, [start("o1", "murmuration-software:implementer", "Your name is explorer-1.\n"), start("o2", "other:scribe", "Your name is scribe-1.\n", 1.0), start("o3", "Explore", "Your name is explorer-2.\n", 2.0)])
    registry["alias_and_current_prefix"] = lab({}, [start("p1", "murmuration:author", "Your name is author-1.\nGo.\n"), start("p2", "murmuration-research:author", "Your name is author-2.\nGo.\n", 1.0),
                                                    start("p3", "murmuration-research:", "Your name is x-3.\n", 2.0), start("p4", "murmuration-software:implementer", "Your name is implementer-1.\n", 3.0)])
    leaf["root_unset"] = lab({}, [ask("u1"), ask("u1", dt=1.0, text=None)], plugin="unset")
    leaf["no_report_line_is_logged"] = lab({}, [ask("n1", text="Your name is builder-w01-c.\nGo.\n")], plugin=plug, marker="__soft__", scripts=True)
    leaf["a_directory_is_not_a_report"] = lab({"out/adir/x.md": "x\n"}, [ask("k1", text="report: out/adir\n"), ask("k1", text=None, dt=1.0)], plugin=plug, marker="__soft__", scripts=True)
    return {"registry": registry, "leaf_report": leaf}


def build():
    """{hook: {scenario name: scenario}}: the payloads, built from the selftests' own constructions."""
    out = {h: {} for h in HOOKS}
    brief = "Your name is reproducer-w09-1.\nBudget: USD 1.00\nTime: min 100\nGo.\n"

    # ---- budget: the schedule of notes, the ceiling, the halt, the end record ----
    # catches: a halt after more or fewer than three stops; a hand-back that is blocked; a note after the hand-back
    cum, tx, evs = [], TX % "a1", worker("a1")
    steps = [step("budget", dict(evs, hook_event_name="SubagentStart"), 0.0, {tx: rec_user(brief)}),
             step("budget", dict(hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="toolu_9", tool_input=dict(subagent_type="general-purpose", prompt=brief)), 0.1)]
    post = dict(evs, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash", tool_use_id="t")])
    use = dict(evs, hook_event_name="PostToolUse", tool_name="Bash")
    dt = 1.0
    for rid, usd in (("r1", 0.49), ("r2", 0.0105), ("r3", 0.02), ("r4", 0.28), ("r5", 0.07), ("r6", 0.01), ("r7", 0.056), ("r8", 0.002), ("r9", 0.04), ("r10", 0.03), ("r11", 0.01)):
        cum.append(usd_asst(rid, usd))
        grown = {tx: rec_user(brief) + "".join(cum)}
        steps += [step("budget", post, dt, grown), step("budget", use, dt + 0.2)]
        dt += 30.0
    steps.append(step("budget", dict(post, tool_calls=[dict(tool_name="SubagentHandback")]), dt))
    for i, usd in enumerate((0.49, 0.001, 0.01, 0.01, 0.01)):   # the ceiling at 1.5, three blocks, then the halt backstop
        cum.append(usd_asst("c%d" % i, usd))
        grown = {tx: rec_user(brief) + "".join(cum)}
        dt += 20.0
        steps += [step("budget", dict(use, tool_name="SubagentHandback"), dt, grown), step("budget", dict(use, tool_use_id="p%d" % i), dt + 0.1), step("budget", post, dt + 0.2)]   # a hand-back is never blocked
    steps.append(step("budget", dict(evs, hook_event_name="SubagentStop"), dt + 5))
    out["budget"]["notes_ceiling_halt_v1"] = lab({}, steps)

    # the token records, which only these scenarios pin: a parent from `.meta.json`, the line format (both cache splits, fast, a time, no time), zero-token synthetic lines, what a stop adds
    # catches: a request written twice or never, a changed field, an open request written before it closes
    rec, tx = dict(worker("k1"), hook_event_name="SubagentStart"), TX % "k1"
    post = dict(worker("k1"), hook_event_name="PostToolUse", tool_name="Bash")

    def asked(rid, at, model="claude-sonnet-5-5", **usage):
        line = dict(type="assistant", requestId=rid, message={"id": "m" + rid, "model": model, "content": [{"type": "text", "text": "x" * 30}], "usage": usage})
        if at is not None:
            line["timestamp"] = iso(T0 + at)
        return json.dumps(line) + "\n"

    first = rec_user(brief) + asked("t0", 1, input_tokens=2, output_tokens=40, cache_read_input_tokens=500, cache_creation_input_tokens=300,
                                    cache_creation=dict(ephemeral_5m_input_tokens=100, ephemeral_1h_input_tokens=200))
    first += asked("t1", None, input_tokens=3, output_tokens=5, cache_creation_input_tokens=70, speed="fast") + asked("s0", 2, "<synthetic>", input_tokens=0, output_tokens=0)
    more = first + "".join(asked("u%d" % i, 3 + i, input_tokens=2, output_tokens=10 + i) for i in range(10))
    steps = [step("budget", rec, 0.0, {META % "k1": json.dumps(dict(spawnDepth=2, parentAgentId="k0"))}), step("budget", post, 1.0, {tx: first}), step("budget", post, 20.0, {tx: more}),
             step("budget", dict(worker("k1"), hook_event_name="SubagentStop"), 30.0), step("budget", dict(worker("k1"), hook_event_name="SubagentStop"), 31.0)]
    out["budget"]["token_records_v1"] = dict(lab({}, steps), records=True)
    # the same stopped short of its stop: the last eight requests are not written yet
    out["budget"]["token_records_running_v1"] = dict(lab({}, steps[:3]), records=True)

    # compaction calls, from the session's log: the agent's own count against its budget and are recorded, the main thread's is not
    # catches: a compaction call left out of the spend, counted twice, or given to the wrong agent
    def call(rid, runs):
        sent = dict(type="attachment", uuid="s" + rid, parentUuid=None, agentId="model-calls", timestamp=iso(T0 + 4),
                    attachment=dict(type="model_call", source="compact", sent={"model": "claude-opus-5-6", "from": {"runs": runs + [{"agentId": "model-calls"}]}}))
        prompt = dict(type="user", uuid="p" + rid, parentUuid="s" + rid, agentId="model-calls")
        came = dict(type="attachment", uuid="c" + rid, parentUuid="p" + rid, agentId="model-calls", timestamp=iso(T0 + 5),
                    attachment=dict(type="model_call", source="compact", came=dict(requestId=rid, usage=dict(input_tokens=100000, output_tokens=8000, cache_read_input_tokens=0, cache_creation_input_tokens=0))))
        return "".join(json.dumps(line) + "\n" for line in (sent, prompt, came))

    log = "s/subagents/model-calls/calls.jsonl.record"
    work = rec_user(brief) + usd_asst("w", 0.1)
    post = dict(worker("k2"), hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash", tool_use_id="t")])
    steps = [step("budget", dict(worker("k2"), hook_event_name="SubagentStart"), 0.0),
             step("budget", post, 1.0, {TX % "k2": work, log: call("m1", [])}),
             step("budget", post, 9.0, {log: call("m1", []) + call("k1", [{"agentId": "k2"}])}),
             step("budget", dict(worker("k2"), hook_event_name="SubagentStop"), 10.0)]
    out["budget"]["token_records_compaction_v1"] = dict(lab({}, steps), records=True)

    # defaults per role, an unknown role, other agent types, the main thread
    # catches: an agent of no known plugin given a budget
    steps = []
    for i, role in enumerate(("explorer", "author", "reproducer", "proof-adversary", "depth-reviewer")):
        aid = "d%d" % i
        steps.append(step("budget", dict(worker(aid, "murmuration:" + role), hook_event_name="SubagentStart"), float(i), {TX % aid: rec_user("Your name is %s-w02-1.\nGo.\n" % role) + usd_asst("r", 0.01)}))
    steps += [step("budget", dict(worker("g1", "general-purpose"), hook_event_name="SubagentStart"), 9.0),
              step("budget", dict(hook_event_name="SubagentStart", transcript_path="{LAB}/s.jsonl", agent_type="murmuration:explorer"), 9.5),
              step("budget", dict(worker("d0", "murmuration:explorer"), hook_event_name="SubagentStart"), 10.0),   # a resumed start: no note
              step("budget", dict(worker("d1", "murmuration:author"), hook_event_name="SubagentStop"), 11.0)]
    out["budget"]["role_defaults_v1"] = lab({}, steps)

    # a finished reply (it has a stop reason) is charged its recorded count, an unfinished one the larger of that and its characters / 1.3; output at USD 1000 per million, so that few characters are much money
    # of USD 1.00: the unfinished reply is 0.55 by its characters (0.01 recorded), the finished one 0.01 recorded (0.50 by its characters): the note at a half, and no more
    # catches: a finished reply charged by its characters (over budget); an unfinished one charged its count alone (no note); an estimate recorded for a finished reply
    fa = worker("f1", "murmuration:author")
    start = rec_user("Your name is author-w09-4.\nBudget: USD 1.00\nTime: min 100\n")
    dear_out = json.dumps({"prices": [dict(endpoint="api.anthropic.com", model="claude-sonnet-5-5", input=2, output=1000, cache_read=0.2, cache_write_5m=2.5, cache_write_1h=4)]})
    said = start + rec_asst("u", 10, chars=715) + rec_asst("f", 10, chars=650, stop="end_turn")
    steps = [step("budget", dict(fa, hook_event_name="SubagentStart"), 0.0, {TX % "f1": start, ".murmuration/prices.json": dear_out}),
             step("budget", dict(fa, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), 1.0, {TX % "f1": said}),
             step("budget", dict(fa, hook_event_name="SubagentStop"), 2.0)]
    out["budget"]["finished_reply_at_its_count_v1"] = dict(lab({}, steps), records=True)

    # a coordinator raise of the budget and of the time; a brief below the floor; a dispatch answered before the start (bind), by id and by type
    # catches: a raise ignored, or not given whole to an agent over its budget; no warning below the floor; an old dispatch claimed by a later agent
    eb = worker("b1", "murmuration:author")
    b0 = rec_user("Your name is author-w09-2.\nBudget: USD 1.00\nTime: min 10\n")
    steps = [step("budget", dict(hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="toolu_7", tool_input=dict(subagent_type="murmuration:author", name="author-w09-2", prompt="Your name is author-w09-2.\nBudget: USD 0.05\nTime: min 2\n")), 0.0),
             step("budget", dict(hook_event_name="PostToolUse", tool_name="Agent", tool_use_id="toolu_7", tool_input=dict(subagent_type="murmuration:author", name="author-w09-2"), tool_response=dict(agentId="b1")), 1.0),
             step("budget", dict(eb, hook_event_name="SubagentStart"), 2.0),
             step("budget", dict(eb, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), 60.0, {TX % "b1": b0 + usd_asst("a", 0.4)}),
             step("budget", dict(eb, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), 90.0, {TX % "b1": b0 + usd_asst("a", 0.4) + rec_coord("Budget: USD 2.5\nTime: min 30\nGo on.", T0 + 70) + usd_asst("b", 0.5)}),
             step("budget", dict(eb, hook_event_name="PostToolUse", tool_name="Bash"), 95.0),
             step("budget", dict(eb, hook_event_name="SubagentStop", agent_transcript_path="{LAB}/" + TX % "b1"), 100.0)]
    # resumed, over its budget, when a queued raise of USD 1 arrives: it gets the whole USD 1
    b1 = b0 + usd_asst("a", 0.4) + rec_coord("Budget: USD 2.5\nTime: min 30\nGo on.", T0 + 70) + usd_asst("b", 0.5) + usd_asst("c", 4.0)
    steps += [step("budget", dict(eb, hook_event_name="SubagentStart"), 110.0),
              step("budget", dict(eb, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), 120.0, {TX % "b1": b1}),
              step("budget", dict(eb, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")]), 130.0, {TX % "b1": b1 + rec_queued("Budget: USD 1\nGo on.", T0 + 125) + usd_asst("d", 0.2)})]
    # a dispatch that no agent claimed for over 600 seconds: the next agent of its type has its role's figures
    steps += [step("budget", dict(hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="toolu_8", tool_input=dict(subagent_type="murmuration:author", name="author-w09-3", prompt="Your name is author-w09-3.\nBudget: USD 7\nTime: min 50\n")), 200.0),
              step("budget", dict(worker("b2", "murmuration:author"), hook_event_name="SubagentStart"), 900.0)]
    out["budget"]["dispatch_raise_v1"] = lab({}, steps)

    # two explorer dispatches in flight, a start that cannot tell them apart, then answers by id
    # catches: an agent given another one's budget (the first record claimed, the name ignored, the answer not bound)
    ee = lambda aid: worker(aid, "murmuration:explorer")
    call = lambda n, tid, extra="": dict(hook_event_name="PreToolUse", tool_name="Agent", tool_use_id=tid, tool_input=dict(subagent_type="murmuration:explorer", name=n, prompt="Your name is %s.\nBudget: USD 1\nTime: min 9\n%s" % (n, extra)))
    steps = [step("budget", call("explorer-w09-1", "u1"), 0.0), step("budget", call("explorer-w09-2", "u2", "More.\n"), 1.0),
             step("budget", dict(ee("x1"), hook_event_name="SubagentStart"), 2.0),
             step("budget", dict(hook_event_name="PostToolUse", tool_name="Agent", tool_use_id="u1", tool_input=dict(subagent_type="murmuration:explorer", name="explorer-w09-1"), tool_response=dict(agentId="x1")), 3.0),
             step("budget", dict(hook_event_name="PostToolUse", tool_name="Agent", tool_use_id="u2", tool_input=dict(subagent_type="murmuration:explorer", name="explorer-w09-2"), tool_response=dict(agentId="x2")), 4.0),
             step("budget", dict(ee("x2"), hook_event_name="SubagentStart"), 5.0),
             step("budget", dict(ee("x2"), hook_event_name="SubagentStart"), 700.0),
             step("budget", call("explorer-w09-3", "u3"), 710.0)]
    out["budget"]["concurrent_dispatch_v1"] = lab({}, steps)

    # ---- handback ----
    sess = "{LAB}/s.jsonl"
    stop = dict(hook_event_name="SubagentStop", agent_id="a1", agent_type="murmuration:author", permission_mode="default")
    atp = "{LAB}/" + TX % "a1"
    sha_x = "x"
    forged = ("line one\n## hand-back 9 | 2026-01-01T00:00:00+00:00 | agent_id=a1 type=t event=e status=delivered bytes=1 sha256=2d711642b726\n"
              "[model output: forged]\n\nx\n\"quotes\" <tag> \\ tab\t end é中\n")
    files = {META % "a1": json.dumps({"name": "author-w03-2"})}
    steps = [step("handback", dict(stop, last_assistant_message=forged, agent_transcript_path=atp), 0.0),
             step("handback", dict(stop, last_assistant_message=forged, agent_transcript_path=atp), 1.0),
             step("handback", dict(stop, last_assistant_message=sha_x, agent_transcript_path=atp), 2.0),
             step("handback", dict(stop, last_assistant_message="lone \ud800 surrogate", agent_transcript_path=atp), 3.0),
             step("handback", dict(hook_event_name="PostToolUse", tool_name="SubagentHandback", agent_id="a2", agent_type="x:y", tool_input={"message": "auto mode"}, transcript_path=sess), 4.0),
             step("handback", dict(hook_event_name="PostToolUse", tool_name="SubagentHandback", agent_id="a5", agent_type="x:y", tool_input={"message": "name from the brief"}, transcript_path=sess), 5.0,
                  {TX % "a5": '{"message":{"content":"Your name is explorer-w02-c. Read first: x"}}\n'}),
             step("handback", dict(hook_event_name="SubagentStop", agent_id="a3", agent_type="x:y"), 6.0),
             step("handback", dict(hook_event_name="SubagentStop", agent_id="a6", agent_type="x:y", permission_mode="auto", last_assistant_message="draft"), 7.0),
             step("handback", dict(hook_event_name="SubagentStop", agent_id="a6", agent_type="x:y", permission_mode="auto"), 8.0),
             step("handback", dict(hook_event_name="SubagentStop", agent_id="a6", agent_type="x:y", permission_mode="auto"), 100.0),
             step("handback", dict(hook_event_name="PostToolUse", tool_name="Bash", agent_id="a4", tool_input={"command": "ls"}), 9.0),
             step("handback", dict(stop, hook_event_name="SubagentStop", agent_id="a7", agent_type="murmuration:author", last_assistant_message="no meta, no brief"), 10.0)]
    out["handback"]["store"] = lab(files, steps)
    pre = dict(hook_event_name="PreToolUse", tool_name="SubagentHandback", agent_type="murmuration:explorer", transcript_path=sess)
    named = '{"message":{"content":"Your name is explorer-w02-c. Read first: x"}}\n'
    steps = [step("handback", dict(pre, agent_id="e1", tool_input={"message": "m"}), 0.0, {TX % "e1": named}),
             step("handback", dict(pre, agent_id="e1", tool_input={"message": "m"}), 1.0),
             step("handback", dict(pre, agent_id="e2", tool_input={"message": "m"}), 2.0, {TX % "e2": named, "__reports__/wave-02/explorer-w02-cc/x.md": "x", "__reports__/wave-02/explorer-w02-c0/x.md": "x"}),
             step("handback", dict(pre, agent_id="e3", tool_input={"message": "m"}), 3.0, {TX % "e3": named, "__reports__/somewhere/explorer-w02-c/notes.md": "x"}),
             step("handback", dict(pre, agent_id="e4", agent_type="murmuration:author", tool_input={"message": "m"}), 4.0),
             step("handback", dict(pre, tool_input={"message": "m"}), 5.0),
             step("handback", dict(pre, agent_id="e5", tool_name="Bash", tool_input={"command": "ls"}), 6.0),
             step("handback", dict(pre, agent_id="e6", transcript_path=None, tool_input={"message": "m"}), 7.0),
             step("handback", dict(pre, agent_id="e7", agent_type="murmuration:explorer-x", tool_input={"message": "m"}), 8.0)]
    out["handback"]["explorer_report_check"] = lab({}, steps)
    out["handback"]["no_lab"] = lab({}, [step("handback", dict(pre, agent_id="e7", tool_input={"message": "m"}), 0.0),
                                         step("handback", dict(stop, last_assistant_message="x"), 1.0)], labless=True)

    # ---- resume_brief ----
    sc = dict(hook_event_name="SessionStart", source="resume")
    w1 = "# Wave 01\n\nopened: 2026-01-01\n\nWAVE ONE BODY\n\nclosed: 2026-01-05\n"
    w2 = "# Wave 02\n\nopened: 2026-01-06\n\nWAVE TWO BODY\n"
    steps = [step("resume_brief", sc, 0.0), step("resume_brief", dict(sc, source="compact"), 1.0),
             step("resume_brief", sc, 2.0, {"__statera__/wave-01.md": w1, "__statera__/wave-02.md": w2,
                                            "__scrupuli__/wave-01-explorer.md": "## S-w01-explorer-1\nodd rows\nrefs: a.csv\n\n## S-w01-explorer-2\nodd figure\nrefs: b.png\n"}),
             step("resume_brief", sc, 3.0, {"__statera__/wave-01.md": w1 + "\n| S-w01-explorer-2 | parked: cosmetic |\n"}),
             step("resume_brief", sc, 4.0, {"__scrupuli__/wave-02-explorer-w02-a.md": "## Puzzle without an id\nbody\n\n## S-w02-explorer-w02-a-1\nsecond explorer\n" + "long " * 80 + "\n"}),
             step("resume_brief", sc, 5.0, {"__scrupuli__/wave-02-explorer-w02-a.md": "1. numbered prose, no heading\n", "__scrupuli__/wave-01-explorer.md": ""}),
             step("resume_brief", dict(sc, cwd="{LAB}/sub/dir"), 6.0, {"sub/dir/.keep": ""}),
             step("resume_brief", dict(sc, cwd="{LAB}/elsewhere", transcript_path="{LAB}/t.jsonl"), 7.0, {"t.jsonl": json.dumps({"type": "user", "cwd": "{LAB}"}) + "\n"})]
    out["resume_brief"]["waves_and_puzzles"] = lab({}, steps)
    out["resume_brief"]["no_lab"] = lab({}, [step("resume_brief", sc, 0.0), step("resume_brief", "not json", 1.0)], labless=True)

    # ---- user_words ----
    def up(prompt, **kw):
        return dict(hook_event_name="UserPromptSubmit", prompt=prompt, **kw)
    rem = "<system-reminder>\nAs you answer\n</system-reminder>\n\n"
    tail = "\n<system-reminder>\n<session-mentions>[[\"local_1\",\"A session\"]]</session-mentions>\nNote on mentions.\n</system-reminder>"
    prec = lambda pid, **m: json.dumps(dict({"type": "user", "promptId": pid}, **m)) + "\n"
    steps = [step("user_words", up("first words"), 0.0),
             step("user_words", up("second words\n"), 60.0),
             step("user_words", up(rem + "after a reminder, é中"), 120.0),
             step("user_words", up("with mentions" + tail), 180.0),
             step("user_words", up("/lab what next"), 181.0),
             step("user_words", up("/murmuration:lab q"), 182.0),
             step("user_words", up("/clear"), 183.0),
             step("user_words", up("/compact "), 184.0),
             step("user_words", up("   "), 185.0),
             step("user_words", up("<task-notification>done</task-notification>"), 186.0),
             step("user_words", up('<cross-session-message from="x">hi</cross-session-message>'), 187.0),
             step("user_words", up('<pasted_content id="p1">\n/lab pasted\n</pasted_content id="p1">'), 188.0),
             step("user_words", dict(up("typed, with origin", prompt_id="p-human", transcript_path="{LAB}/t.jsonl"), cwd="{LAB}"), 200.0, {"t.jsonl": prec("p-human", origin={"kind": "human"})}),
             step("user_words", dict(up("from a peer", prompt_id="p-peer", transcript_path="{LAB}/t.jsonl"), cwd="{LAB}"), 201.0, {"t.jsonl": prec("p-human", origin={"kind": "human"}) + prec("p-peer", origin={"kind": "peer"})}),
             step("user_words", dict(up("a prompt that is not a string"), prompt=7), 202.0),
             step("user_words", "not json", 203.0)]
    out["user_words"]["words"] = lab({}, steps)
    out["user_words"]["no_lab"] = lab({}, [step("user_words", up("nobody listens"), 0.0)], labless=True)
    return out


def extra():
    """{scenario name: scenario}: the profile states, malformed stdin. Budget and hand-back only."""
    out = {}
    research = open(os.path.join(PLUGIN, "profile.json"), encoding="utf-8").read()
    brief = "Your name is explorer-w03-x.\nBudget: USD 50\nTime: min 2\n"
    ex = worker("e1", "murmuration:explorer")
    start = step("budget", dict(ex, hook_event_name="SubagentStart"), 0.0, {TX % "e1": rec_user(brief)})
    pre = dict(ex, hook_event_name="PreToolUse", tool_name="SubagentHandback", tool_input=dict(message="done"))
    rd = dict(worker("r1", "murmuration:reproducer"), hook_event_name="SubagentStart")
    ot = dict(worker("r2", "murmuration:depth-reviewer"), hook_event_name="SubagentStart")

    def states(plugin):
        return lab({}, [start, step("budget", rd, 1.0), step("budget", ot, 2.0), step("handback", pre, 3.0), step("handback", dict(pre, agent_id="e2", agent_type="murmuration:author"), 4.0),
                        step("handback", dict(ex, hook_event_name="SubagentStop", last_assistant_message="x"), 5.0), step("budget", dict(ex, hook_event_name="PostToolUse", tool_name="Bash"), 6.0)], plugin=plugin)

    # catches: a missing file taken for an unreadable one, or the reverse; an error that is not a parse error reaching the agent; a BOM that makes the profile unreadable
    out["profile_missing_v1"] = states({})
    out["profile_is_a_folder_v1"] = states({"profile.json/x": ""})
    out["profile_bom_v1"] = states({"profile.json": "\ufeff" + research})

    # catches: the research plugin's store, roles or marker used for another plugin
    soft = json.dumps(SOFT)
    sx = lambda aid, role="scribe": dict(worker(aid, "soft:" + role), hook_event_name="SubagentStart")
    spre = dict(hook_event_name="PreToolUse", tool_name="SubagentHandback", tool_input=dict(message="done"), transcript_path="{LAB}/s.jsonl")
    steps = [step("budget", dict(hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="tu", tool_input=dict(subagent_type="soft:scribe", name="scribe-w01-a", prompt="Your name is scribe-w01-a.\nGo.\n")), 0.0),
             step("budget", dict(hook_event_name="PostToolUse", tool_name="Agent", tool_use_id="tu", tool_input=dict(subagent_type="soft:scribe", name="scribe-w01-a"), tool_response=dict(agentId="s1")), 0.5),
             step("budget", sx("s1"), 1.0, {TX % "s1": rec_user("Your name is scribe-w01-a.\nGo.\n") + usd_asst("a", 0.01)}),
             step("budget", sx("s2", "critic"), 2.0), step("budget", sx("s3", "nobody"), 3.0), step("budget", dict(worker("s4", "murmuration:explorer"), hook_event_name="SubagentStart"), 4.0),
             step("handback", dict(spre, agent_id="s1", agent_type="soft:scribe"), 5.0), step("handback", dict(spre, agent_id="s2", agent_type="soft:critic"), 6.0),
             step("handback", dict(spre, agent_id="s5", agent_type="murmuration:explorer"), 7.0),
             step("handback", dict(worker("s1", "soft:scribe"), hook_event_name="SubagentStop", last_assistant_message="soft hand-back"), 8.0),
             step("budget", dict(worker("s1", "soft:scribe"), hook_event_name="SubagentStop"), 9.0)]
    out["profile_other_plugin_v1"] = lab({}, steps, plugin={"profile.json": soft}, marker="__soft__")
    out["profile_other_plugin_in_a_research_lab"] = lab({}, steps[:4], plugin={"profile.json": soft})   # a `__statera__` folder is not this plugin's marker

    # catches: only the first alias read
    old = json.dumps(dict(SOFT, prefix_aliases=["old:", "older:"]))
    osx = lambda aid, kind: dict(worker(aid, kind), hook_event_name="SubagentStart")
    out["profile_aliases_other_plugin_v1"] = lab({}, [step("budget", osx("o1", "soft:scribe"), 0.0), step("budget", osx("o2", "old:scribe"), 1.0), step("budget", osx("o3", "older:critic"), 2.0),
                                                   step("budget", osx("o4", "murmuration:explorer"), 3.0), step("budget", osx("o5", "murmuration-software:implementer"), 4.0),
                                                   step("handback", dict(spre, agent_id="o2", agent_type="old:scribe"), 5.0), step("handback", dict(spre, agent_id="o3", agent_type="older:critic"), 6.0),
                                                   step("handback", dict(spre, agent_id="o4", agent_type="murmuration:explorer"), 7.0)], plugin={"profile.json": old}, marker="__soft__")

    # malformed stdin (the budget hook's steps are part of `unreadable_values_v1`: it has no Python side to be compared with)
    out["malformed_stdin_handback"] = lab({}, bad_stdin("handback"))
    return out


def bad_stdin(hook):
    """Steps of `hook` on stdin that is not a readable event."""
    bad = ["not json", "", "   ", "[]", "null", "7", '"str"', "{", '{"hook_event_name": 5}', '{"hook_event_name": "SubagentStart", "agent_id": 7, "agent_type": "murmuration:author"}',
           '{"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": "x"}', '{"hook_event_name": "SubagentStop", "agent_id": "a1", "agent_type": "murmuration:explorer", "last_assistant_message": 5}',
           "\ufeff{}", '{"a": NaN}', '{"hook_event_name": "SessionStart", "x": 1} trailing']
    steps = [step(hook, t, float(i)) for i, t in enumerate(bad)]
    return steps + [step(hook, raw(b"\xff\xfe{}"), 20.0), step(hook, raw(b"\xef\xbb\xbf{}"), 21.0), step(hook, raw(b'{"x": "\xed\xa0\x80"}'), 22.0)]


def time_budget_crossing():
    """The time budget alone crosses: 2 minutes, a few cents spent. Catches time left out of the notes and stops."""
    brief = "Your name is explorer-w03-x.\nBudget: USD 50\nTime: min 2\n"
    ex = worker("e1", "murmuration:explorer")
    cheap = rec_user(brief) + usd_asst("a", 0.01)
    batch = dict(ex, hook_event_name="PostToolBatch", tool_calls=[dict(tool_name="Bash")])
    steps = [step("budget", dict(ex, hook_event_name="SubagentStart"), 0.0, {TX % "e1": rec_user(brief)})]
    for dt in (30.0, 61.0, 91.0, 106.0, 113.0, 119.0, 130.0, 181.0, 200.0, 260.0, 310.0, 400.0):
        steps += [step("budget", batch, dt, {TX % "e1": cheap}), step("budget", dict(ex, hook_event_name="PostToolUse", tool_name="Bash"), dt + 0.1)]
    steps.append(step("budget", dict(ex, hook_event_name="SubagentStop", agent_transcript_path="{LAB}/" + TX % "e1"), 420.0))
    return lab({}, steps)


def unreadable_values():
    """One value the budget hook cannot read in each place it reads one: the agent goes on, and harness.jsonl says what was skipped. Catches a damaged state that is overwritten, which resets a limit."""
    store = "__statera__/.harness/"
    ev = lambda aid, kind, **more: dict(dict(worker(aid, "murmuration:author"), hook_event_name=kind), **more)
    # the dispatch: a figure in other digits, one too small to divide by, a name that is not a string
    steps = bad_stdin("budget") + [step("budget", dict(hook_event_name="PreToolUse", tool_name="Agent", tool_use_id="t1", tool_input=dict(subagent_type="murmuration:author", name=5,
                                        prompt="Budget: USD \u0663\nTime: min 0.0000001\n")), 23.0)]
    # a damaged dispatch record, then a start with a damaged brief and a damaged event field
    brief = "Your name is author-w01-a.\nBudget: USD 1,5.0.0\nTime: min 10\n"
    usage = lambda rid, **more: json.dumps({"type": "assistant", "requestId": rid, "message": {"model": "claude-sonnet-5-5", "usage": {"input_tokens": 2, "output_tokens": 30000}, **more}}) + "\n"
    odd = (usage("a", content=5) + usage(7, content=[{"type": "text", "text": 5}]) + usage("b", model=5, usage={"input_tokens": "9", "output_tokens": 100}) + '{"usage": \n'
           + rec_coord("Budget: USD \u0663\nGo on.", T0) + rec_coord("Time: min 30\nGo on.", T0).replace(iso(T0), "yesterday"))
    start = ev("u1", "SubagentStart", permission_mode=5)
    steps += [step("budget", start, 24.0, {TX % "u1": rec_user(brief), store + "pending/0.json": json.dumps({"type": "murmuration:author", "t": T0 + 23, "B": "3", "T": 5, "b_set": True, "t_set": True})}),
              step("budget", ev("u1", "PostToolUse", tool_name="Bash"), 30.0, {TX % "u1": rec_user(brief) + odd}),
              step("budget", ev("u1", "SubagentStop"), 40.0),
              # a saved state that cannot be read: the hook stays silent and leaves it, so no limit is reset
              step("budget", ev("u2", "PostToolUse", tool_name="Bash"), 50.0, {TX % "u2": rec_user("Go.\n") + usd_asst("a", 9.0), store + "u2.json": '{"B": "1"}'}),
              step("budget", ev("u2", "SubagentStop"), 51.0)]
    return lab({}, steps)


def update():
    """{scenario name: scenario}: an agent that runs through an update of the hook, and the point its spend is counted from."""
    harness = "__statera__/.harness/"
    old = dict(role="reproducer", B=1.0, T=100.0, base=0.5, base_recorded=0.5, acc=30.0, run_start=T0 - 60, run_open=True, last_seen=T0 - 30, k=0, raises_done=0, stops=0, ceil_req=-1,
               brief_read=True, warned=True)   # a state as 0.5.0 writes it, keys in its order
    ev = lambda aid, kind, **more: dict(dict(worker(aid), hook_event_name=kind), **more)
    log = "s/subagents/model-calls/calls.jsonl.record"

    def call(rid, aid, at):   # an answered compaction call of USD 0.56
        sent = dict(type="attachment", uuid="s" + rid, parentUuid=None, agentId="model-calls", attachment=dict(type="model_call", source="compact", sent={"model": "claude-opus-5-6", "from": {"runs": [{"agentId": aid}]}}))
        came = dict(type="attachment", uuid="c" + rid, parentUuid="s" + rid, agentId="model-calls", timestamp=iso(at),
                    attachment=dict(type="model_call", source="compact", came=dict(requestId=rid, usage=dict(input_tokens=100000, output_tokens=8000, cache_read_input_tokens=0, cache_creation_input_tokens=0))))
        return json.dumps(sent) + "\n" + json.dumps(came) + "\n"

    # o1 has raised once already; o2 has a newer state beside the one 0.5.0 wrote since; o3 has the shorter list of keys and is resumed
    brief = rec_user("Budget: USD 1.00\nTime: min 100\nGo.\n")
    o1 = dict(old, B=1.5, raises_done=1)
    o1_tx = brief + usd_asst("a", 0.6) + rec_coord("Budget: USD 0.5\nGo on.", T0 - 200) + usd_asst("b", 0.7)
    o2 = dict({"v": 1}, role="reproducer", B=5.0, T=100.0, start_requests=0, start_time=0.0, offset_usd=0.0, acc=0.0, run_start=T0, run_open=True, last_seen=T0, k=0, raises_done=0,
              stops=0, ceil_req=-1, brief_read=True, warned=True)
    o3 = {k: v for k, v in old.items() if k != "base_recorded"}
    before = call("m1", "o1", T0 - 100)
    goes_on = [step("budget", ev("o1", "PostToolBatch", tool_calls=[dict(tool_name="Bash")]), 0.0, {TX % "o1": o1_tx, log: before, harness + "o1.json": json.dumps(o1)}),
               step("budget", ev("o1", "PostToolBatch", tool_calls=[dict(tool_name="Bash")]), 9.0, {log: before + call("m2", "o1", T0 + 5)}),
               step("budget", ev("o1", "SubagentStop"), 10.0),
               step("budget", ev("o2", "PostToolUse", tool_name="Bash"), 11.0, {TX % "o2": brief + usd_asst("a", 1.6), harness + "state/o2.json": json.dumps(o2), harness + "o2.json": json.dumps(dict(old, base=0.0))}),
               step("budget", ev("o3", "SubagentStart"), 12.0, {TX % "o3": brief + usd_asst("a", 2.5), harness + "o3.json": json.dumps(o3)}),
               step("budget", ev("o3", "PostToolUse", tool_name="Bash"), 13.0)]
    # a resumed agent whose prices change after its start: what it spent before is out of both ends of the difference
    dear = json.dumps({"prices": [dict(endpoint="api.anthropic.com", model="claude-sonnet-5-5", input=2, output=20, cache_read=0.1, cache_write_5m=2.5, cache_write_1h=4)]})
    p1_tx = brief + usd_asst("a", 1.0)
    point = [step("budget", ev("p1", "SubagentStart"), 0.0, {TX % "p1": p1_tx}),
             step("budget", ev("p1", "PostToolUse", tool_name="Bash"), 1.0, {TX % "p1": rec_user(brief)}),   # one read finds the transcript short
             step("budget", ev("p1", "PostToolBatch", tool_calls=[dict(tool_name="Bash")]), 5.0,
                  {TX % "p1": p1_tx + usd_asst("b", 0.3) + rec_coord("Budget: USD 1\nGo on.", T0 + 2), ".murmuration/prices.json": dear}),
             step("budget", ev("p1", "SubagentStop"), 6.0)]
    # catches: an update resets or silences a running agent; the baseline is kept in USD again, or lowered by one short read
    return {"state_of_0_5_goes_on": lab({}, goes_on), "baseline_is_a_point": lab({}, point), "unknown_is_not_zero": unknown_cost()}


def unknown_cost():
    """An agent on a model without a price, then on one that only the price file in the home prices."""
    house = json.dumps({"prices": [dict(endpoint="api.anthropic.com", model="house-model", input=1, output=10, cache_read=0.1, cache_write_5m=1.25, cache_write_1h=2)]})
    ev = lambda aid, kind, **more: dict(dict(worker(aid), hook_event_name=kind), **more)
    batch = lambda aid: ev(aid, "PostToolBatch", tool_calls=[dict(tool_name="Bash")])
    unknown = lambda rid: rec_asst(rid, 50000, cr=1000, cw=200, model="claude-next-9")
    priced = lambda rid, usd: rec_asst(rid, int(round(usd / 10 * 1e6)), model="house-model")
    first = rec_user("Budget: USD 1.00\nTime: min 100\nGo.\n") + unknown("a")
    raised = first + rec_coord("Budget: USD 0.5\nGo on.", T0 + 3000)
    # p2 had spent when its state was made: the start of its count is unknown too
    steps = [step("budget", ev("p1", "SubagentStart"), 0.0, {"../home/.config/murmuration/prices.json": house}),
             step("budget", batch("p1"), 3100.0, {TX % "p1": first}),
             step("budget", batch("p1"), 3100.5, {TX % "p1": raised}),
             step("budget", batch("p1"), 3101.0, {TX % "p1": raised + priced("b", 1.2)}),
             step("budget", ev("p1", "PostToolUse", tool_name="Bash"), 3102.0, {TX % "p1": raised + priced("b", 1.2) + priced("c", 1.2)}),
             step("budget", ev("p1", "SubagentStop"), 3103.0),
             step("budget", ev("p2", "SubagentStart"), 4000.0, {TX % "p2": first}),
             step("budget", batch("p2"), 7100.0)]
    # catches: an unknown cost shown, summed or enforced as zero
    return lab({}, steps)


def handoff():
    """{scenario name: scenario}: the lead's hand-off notice (budget hook, main thread, PostToolBatch): the threshold, the compact mode, the project override, the transcript's records."""
    out = {}
    pol = lambda cont="handoff", at=1000, **kw: dict(SOFT, policy={"lead.continuity": {"value": cont, "source": "golden"}, "lead.handoff_at": {"value": at, "source": "golden"}}, **kw)
    plug = lambda **kw: {"profile.json": json.dumps(pol(**kw))}
    entry = lambda v: {"value": v, "source": "golden"}
    tx = lambda ctx: {"s.jsonl": rec_user("go") + rec_asst("r1", 10, cr=ctx - 2)}
    batch = dict(hook_event_name="PostToolBatch", session_id="sess1", transcript_path="{LAB}/s.jsonl", tool_calls=[dict(tool_name="Bash")])
    ladder = lambda ctxs, ev=batch: [step("budget", ev, float(i), tx(c)) for i, c in enumerate(ctxs)]
    mk = lambda steps, plugin=None, files=None: lab(files or {}, steps, plugin=plugin if plugin is not None else plug(), marker="__soft__")
    over = lambda body: {".murmuration/policy.json": json.dumps(body)}
    # catches: a notice below the threshold, or at every step after it
    out["below_at_above_and_once"] = mk(ladder([999, 1000, 1000, 5000]))
    # catches: a mark shared by all sessions
    out["a_second_session_has_its_own_notice"] = mk(ladder([2000]) + [step("budget", dict(batch, session_id="sess2"), 1.0, tx(3000)), step("budget", dict(batch, session_id="sess2"), 2.0)])
    # catches: a threshold written 1500.0 refused
    out["a_float_threshold"] = mk(ladder([1499, 1500]), plug(at=1500.0))
    # catches: the plugin's layer ignored, or read before the project's; another plugin's layer read
    out["override_plugin_layer_wins"] = mk(ladder([1500]), files=over({"policy": {"lead.handoff_at": entry(5000)}, "plugins": {"soft": {"policy": {"lead.handoff_at": entry(1500)}}, "other": {"policy": {"lead.handoff_at": entry(1)}}}}))
    # catches: a notice in compact mode
    out["override_switches_the_mode_off"] = mk(ladder([5000]), files=over({"policy": {"lead.continuity": entry("compact")}}))
    # catches: an invalid threshold or mode replacing a valid one
    out["override_invalid_entries_are_skipped"] = mk(ladder([1000]), files=over({"policy": {"lead.handoff_at": entry(-5), "lead.continuity": entry("never")}, "plugins": {"soft": {"policy": {"lead.handoff_at": entry("big")}}}}))
    # catches: a damaged override that ends the plugin's own policy
    out["override_malformed_is_ignored"] = mk(ladder([1000]), files={".murmuration/policy.json": "{not json"})
    nothr = {"profile.json": json.dumps(dict(SOFT, policy={"lead.continuity": entry("handoff")}))}
    # catches: the misconfiguration not logged, logged at every step, or once for all sessions
    out["handoff_without_a_threshold_is_logged_once"] = mk(ladder([5000, 6000]) + [step("budget", dict(batch, session_id="sess2"), 2.0, tx(5000))], nothr)
    # catches: the misconfiguration decided before the override is read
    out["a_threshold_in_the_override_ends_the_misconfiguration"] = mk(ladder([4000]), nothr, over({"policy": {"lead.handoff_at": entry(3000)}}))
    # catches: a synthetic record counted; cache writes left out of the context size
    out["sidechain_synthetic_and_zero_records_do_not_count"] = mk([step("budget", batch, 0.0, {"s.jsonl": rec_user("go") + rec_asst("r1", 10, cr=498) + rec_asst("r2", 10, cr=99998).replace('{"type": "assistant"', '{"isSidechain": true, "type": "assistant"')
                                                       + rec_asst("r3", 10, cr=99998, model="<synthetic>") + rec_asst("r4", 0, inp=0)}), step("budget", batch, 1.0, {"s.jsonl": rec_user("go") + rec_asst("r1", 10, cr=498, cw=500)})])
    # catches: a session id used as a path; a missing transcript that fails the hook
    out["no_session_or_an_unsafe_one"] = mk([step("budget", {k: v for k, v in batch.items() if k != "session_id"}, 0.0, tx(5000)), step("budget", dict(batch, session_id="../x"), 1.0), step("budget", dict(batch, session_id=7), 2.0),
                                           step("budget", dict(batch, transcript_path=""), 3.0), step("budget", dict(batch, transcript_path="{LAB}/none.jsonl"), 4.0)])
    # catches: the global file not read, a layer applied out of order or a file's other layer skipped (session k has layers 1..k, each 1000 above the one below:
    # silent one token under the top one, then the notice); a broken global file ending the policy of the profile or of the project
    mine, theirs = "../home/.config/murmuration/policy.json", ".murmuration/policy.json"
    at = lambda n: {"lead.handoff_at": entry(n * 1000)}
    both = lambda top, first: json.dumps(dict({"policy": at(first)} if top >= first else {}, **({"plugins": {"soft": {"policy": at(first + 1)}}} if top > first else {})))
    def pair(session, ctx, files, i):
        ev = dict(batch, session_id=session)
        return [step("budget", ev, float(i), dict(files, **tx(ctx - 1))), step("budget", ev, i + 0.5, tx(ctx))]
    steps = [s for top in range(1, 6) for s in pair("layer%d" % top, top * 1000, {mine: both(top, 2), theirs: both(top, 4)}, top)]
    steps += pair("broken_global_alone", 1000, {mine: "{not json", theirs: "{}"}, 6) + pair("broken_global_below_the_project", 4000, {theirs: both(4, 4)}, 7)
    out["global_policy_layers_v1"] = mk(steps, plug(at=1000))
    # catches: the endpoint not noted at the first batch, noted again at a later one, or shared by the sessions of a lab; no hand-off mode needed
    out["the_endpoint_of_the_main_thread_is_noted_v1"] = dict(mk(ladder([10, 20]) + [step("budget", dict(batch, session_id="sess2"), 2.0)], files={"__soft_store__/keep": ""}), records=True)
    # catches: a notice on another event
    out["other_events_do_not_fire"] = mk([step("budget", dict(batch, hook_event_name=k), float(i), tx(5000)) for i, k in enumerate(("PostToolUse", "SessionStart", "SubagentStop"))])
    return out


def renamed(scenario):
    """The scenario with every agent type `murmuration:<role>` (and the `/murmuration:lab` command) written as the plugin's current name: the old prefix is an alias of the new one, so the two must behave alike."""
    return json.loads(json.dumps(scenario).replace('"murmuration:', '"murmuration-research:').replace('"/murmuration:', '"/murmuration-research:'))


PAYLOADS = build()
for _hook, _group in PAYLOADS.items():
    if _hook in ("handback", "user_words"):
        _group.update({n + "_renamed": renamed(sc) for n, sc in list(_group.items()) if n != "no_lab"})   # before the family scenarios: only the research ones are doubled
PAYLOADS["budget"].update(time_budget_crossing_v1=time_budget_crossing(), unreadable_values_v1=unreadable_values())
PAYLOADS["budget"].update(update())
PAYLOADS["git_guard"].update(git_guard_scenarios())
for _hook, _scenarios in family_scenarios().items():
    PAYLOADS[_hook].update(_scenarios)
EXTRA = extra()
GROUPS = dict(PAYLOADS, **{STATES: EXTRA, HANDOFF: handoff()})


# ---- running ----

def fill(value, lab_path):
    if isinstance(value, str):
        return value.replace("{LAB}", lab_path)
    if isinstance(value, list):
        return [fill(v, lab_path) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, lab_path) for k, v in value.items()}
    return value


def put(lab_path, files):
    for rel, content in files.items():
        path = os.path.join(lab_path, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(fill(content, lab_path).encode("utf-8", "surrogatepass"))


def snapshot(lab_path, plug=None, records=False):
    """Every file of the lab. Token records and endpoint notes (`.harness/usage/`) are left out except in the scenarios that test them (`records`); resume points, which hold inode numbers, always are."""
    found = {}
    for folder, _, names in os.walk(lab_path):
        for n in names:
            p = os.path.join(folder, n)
            rel = os.path.relpath(p, lab_path).replace(os.sep, "/")
            if "/.harness/usage/" in rel and not (records and rel.endswith((".jsonl", "/endpoints"))):
                continue
            found[rel] = open(p, "rb").read().decode("utf-8", "backslashreplace").replace(lab_path, "<LAB>").replace(plug or "\0", "<PLUG>")
    return dict(sorted(found.items()))


def child_env(home, extra):
    """The environment of a hook: `home` stands for the user's home folder, so nothing kept there (a `~/.config/murmuration/` file) changes a result."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "MURMURATION", "GIT_", "ANTHROPIC")) and k not in ("PYTHONPATH", "PYTHONHOME", "XDG_CONFIG_HOME")}
    env.update(HOME=home, USERPROFILE=home, TZ="UTC", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, **extra)
    return env


def fire(runner, hook, lab_path, home, raw, now, exe, plug=None):
    env = child_env(home, dict(MURMURATION_NOW=repr(now), CLAUDE_PLUGIN_ROOT=plug or PLUGIN, MURMURATION_DELEGATE_SHIM=os.path.abspath(__file__)))
    if plug == "unset":
        del env["CLAUDE_PLUGIN_ROOT"]
    if runner == "binary":
        cmd = [exe, hook]
    else:
        cmd = [sys.executable, "-S", "-I", os.path.abspath(__file__), os.path.join(PLUGIN, "scripts"), hook]
    done = subprocess.run(cmd, input=raw, capture_output=True, env=env, cwd=lab_path)
    norm = lambda b: b.decode("utf-8", "backslashreplace").replace(lab_path, "<LAB>").replace(plug if plug not in (None, "unset") else "\0", "<PLUG>")
    return dict(rc=done.returncode, stdout=norm(done.stdout), stderr=norm(done.stderr))


def run_scenario(runner, scenario, exe):
    root = os.path.realpath(tempfile.mkdtemp(prefix="golden-"))
    try:
        lab_path, home = os.path.join(root, "lab"), os.path.join(root, "home")
        os.makedirs(lab_path)
        os.makedirs(home)
        if not scenario["labless"]:
            os.makedirs(os.path.join(lab_path, scenario.get("marker", "__statera__")))
        put(lab_path, scenario["files"])
        plug = scenario.get("plugin")
        if isinstance(plug, dict):
            put(os.path.join(root, "plug"), plug)   # a plugin root: only what the scenario gives it
            os.makedirs(os.path.join(root, "plug"), exist_ok=True)
            if scenario.get("scripts"):
                shutil.copytree(os.path.join(PLUGIN, "scripts"), os.path.join(root, "plug", "scripts"), ignore=shutil.ignore_patterns("__pycache__"))
            plug = os.path.join(root, "plug")
        t, steps = T0, []
        for st in scenario["steps"]:
            put(lab_path, st["write"])
            event = st["event"]
            if isinstance(event, dict) and "__raw_hex__" in event:
                data = bytes.fromhex(event["__raw_hex__"])
            else:
                text = event if isinstance(event, str) else json.dumps(fill(dict(cwd="{LAB}", **event) if "cwd" not in event else event, lab_path), ensure_ascii=True)
                data = text.encode("utf-8")
            steps.append(dict(hook=st["hook"], **fire(runner, st["hook"], lab_path, home, data, T0 + st["dt"], exe, plug)))
        return dict(steps=steps, files=snapshot(lab_path, plug if plug != "unset" else None, scenario.get("records", False)))
    finally:
        shutil.rmtree(root, ignore_errors=True)


TARGET = []   # the cargo target folder this run made, to delete


def cargo_binary():
    crate = os.path.join(REPO, "core", "rust")
    if not os.path.isdir(crate):
        crate = os.path.join(PLUGIN, "rust")
    # a target of its own, empty at the start and removed by `collect` at the end: a binary left in a shared target dir by an earlier build (of other sources) is never the one that is tested.
    # It sits in the crate's own `target/` folder, below the scripts the binary finds when CLAUDE_PLUGIN_ROOT is unset (the scenarios with plugin "unset").
    target = os.path.join(crate, "target", "golden-harness")
    TARGET[:] = [target]
    shutil.rmtree(target, ignore_errors=True)
    env = dict(os.environ, CARGO_TARGET_DIR=target)
    done = subprocess.run(["cargo", "build", "--quiet", "--features", "testclock", "--manifest-path", os.path.join(crate, "Cargo.toml")], env=env, capture_output=True, text=True)
    if done.returncode:
        sys.exit("cargo build failed:\n" + done.stderr[-2000:])
    return os.path.join(target, "debug", "murmuration" + (".exe" if os.name == "nt" else ""))


def drop_target():
    """Delete what `cargo_binary` built (its own folder only), and the crate's `target/` folder when that leaves it empty."""
    if TARGET:
        shutil.rmtree(TARGET[0], ignore_errors=True)
        try:
            os.rmdir(os.path.dirname(TARGET[0]))
        except OSError:
            pass
        TARGET.clear()


def without_budget(scenario):
    """The scenario without its budget steps, which only the binary has; what they write goes to the step after them."""
    steps, write = [], {}
    for st in scenario["steps"]:
        write.update(st["write"])
        if st["hook"] != "budget":
            steps.append(dict(st, write=write))
            write = {}
    return dict(scenario, steps=steps)


def collect(with_binary):
    """(what each scenario gives, per group, name and runner; the same for the groups of EQUAL, on both runners, without the budget steps)"""
    result, pairs = {}, {}
    try:
        exe = cargo_binary() if with_binary else None
        for hook, scenarios in GROUPS.items():
            runs = {}
            for name, scenario in scenarios.items():
                used = {st["hook"] for st in scenario["steps"]}
                runners = ([] if "budget" in used else ["python"]) + (["binary"] if with_binary and used <= set(BINARY_HOOKS) else [])
                if not runners and with_binary:
                    raise ValueError("%s/%s: no runner has all its hooks" % (hook, name))
                runs[name] = {r: run_scenario(r, scenario, exe) for r in runners}
                if with_binary and hook in EQUAL:
                    rest = without_budget(scenario)
                    pairs[hook, name] = {r: run_scenario(r, rest, exe) for r in ("python", "binary")} if "budget" in used else runs[name]
            result[hook] = runs
    finally:
        drop_target()
    return result, pairs


def dump(obj):
    return json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def golden_path(hook):
    return os.path.join(GOLDEN, hook + ".json")


def record(with_binary):
    os.makedirs(GOLDEN, exist_ok=True)
    got, _ = collect(with_binary)
    for hook, runs in got.items():
        if os.path.exists(golden_path(hook)):
            old = json.load(open(golden_path(hook), encoding="utf-8"))
            new = {n: r for n, r in runs.items() if n not in old}   # a recorded scenario is never rewritten (a changed one is a regression); only new ones are added
            if new:
                with open(golden_path(hook), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(dump(dict(old, **new)))
            print("kept %s: %d recorded scenarios untouched, %d added" % (golden_path(hook), len(old), len(new)))
            continue
        with open(golden_path(hook), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(dump(runs))
        print("recorded %s: %d scenarios" % (golden_path(hook), len(runs)))
    return 0


def check(with_binary):
    (got, pairs), bad = collect(with_binary), []
    for hook, runs in got.items():
        want = json.load(open(golden_path(hook), encoding="utf-8"))
        for name, by_runner in runs.items():
            for runner, now in by_runner.items():
                then = want.get(name, {}).get(runner)
                if dump(now) != dump(then):
                    bad.append("%s/%s/%s: %s" % (hook, name, runner, first_difference(then, now)))
        missing = set(want) - set(runs)
        bad += ["%s/%s: golden without a scenario" % (hook, m) for m in sorted(missing)]
    for (group, name), by_runner in pairs.items():   # the binary and the Python hooks are one behaviour: on every scenario of EQUAL they print and write the same
        if dump(by_runner["binary"]) != dump(by_runner["python"]):
            bad.append("%s/%s: binary and python differ: %s" % (group, name, first_difference(by_runner["python"], by_runner["binary"])))
    skipped = sum(not by_runner for runs in got.values() for by_runner in runs.values())
    if skipped:
        print("SKIP %d scenarios with a budget step, which only the binary runs" % skipped)
    for line in bad:
        print("FAIL", line)
    print("FAIL" if bad else "PASS", "golden_hooks", len(bad), "differences")
    done = subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts", "check_core_generic.py")], capture_output=True, text=True, encoding="utf-8")
    print(done.stdout.rstrip())
    return 1 if bad or done.returncode else 0


def first_difference(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return "%s/%s only in %s" % (path, k, "now" if k in b else "golden")
            if a[k] != b[k]:
                return first_difference(a[k], b[k], "%s/%s" % (path, k))
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                return first_difference(x, y, "%s[%d]" % (path, i))
        return "%s length %d vs %d" % (path, len(a), len(b))
    return "%s: golden %r, now %r" % (path, str(a)[:300], str(b)[:300])


# ---- the child: one hook entry, with a fixed clock (also the binary's delegate shim: `golden_hooks.py <scripts> <hook>`) ----

def child(scripts, hook):
    import time
    now = float(os.environ["MURMURATION_NOW"])
    time.time = lambda: now
    real = datetime.datetime

    class Fixed(real):
        @classmethod
        def now(cls, tz=None):
            return real.fromtimestamp(now, tz)
    datetime.datetime = Fixed
    raw = sys.stdin.buffer.read()
    sys.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")
    sink = io.BytesIO()
    sys.stdout = io.TextIOWrapper(sink, encoding="utf-8", newline="\n", write_through=True)
    sys.argv = [os.path.join(scripts, hook + ".py")]
    sys.path.insert(0, scripts)
    code = 0
    try:
        code = __import__(hook).main() or 0
    except SystemExit as exc:
        code = exc.code or 0
    except Exception:
        code = 0
    sys.stdout.flush()
    os.write(1, sink.getvalue())
    sys.exit(code)


def main(argv):
    with_binary = "--no-binary" not in argv
    if "--record" in argv:
        return record(with_binary)
    if "--check" in argv:
        return check(with_binary)
    print(__doc__)
    return 2


if __name__ == "__main__":
    if len(sys.argv) == 3 and not sys.argv[1].startswith("-"):
        child(*sys.argv[1:])
    sys.exit(main(sys.argv[1:]))
