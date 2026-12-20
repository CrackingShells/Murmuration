#!/usr/bin/env python3
"""The report check of a subagent that stops without calling `SubagentHandback`: a SubagentStop hook.

`handback.gate()` checks the report a role owes (the leaf report its brief names, or the findings report of a `report` role) when the agent calls the `SubagentHandback` tool. A runtime in which
no subagent has that tool (Claude Code headless, `claude -p`) never reaches it: every agent ends its turn with plain text. This hook asks the same question at the stop. It builds the
PreToolUse event the gate expects from the SubagentStop event and calls `handback.gate()` itself, so the rule, the once-per-agent marker, the `deny` and `leaf_report_unchecked` lines of
harness.jsonl and the text are those of the hand-back path, and an agent denied there is not denied again here (nor the other way round). The answer is the stop form of a deny, which
gives the agent one more turn with the reason:

    {"decision": "block", "reason": "..."}

The reason names the file and says to end the turn again with a short message (the gate's text asks for a `SubagentHandback` call, which this agent does not have). A failing check never
blocks an agent.

    report_check.py             read a SubagentStop event from stdin, print the block (nothing when the report is there, or owed by no one, or already asked for)
    report_check.py --selftest
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import handback  # noqa: E402  (a sibling script: the gate, the hooks' JSON reader and writer)

CALL = "call SubagentHandback again with a short message that points to it"
STOP = "end your turn again with a short final message that points to it"


def check(event):
    """The SubagentStop block for an agent whose report is missing (once), else None."""
    if event.get("hook_event_name") != "SubagentStop" or not event.get("agent_id"):
        return None
    asked = dict(event, hook_event_name="PreToolUse", tool_name="SubagentHandback", tool_input={"message": event.get("last_assistant_message") or ""})
    answer = handback.gate(asked)
    if not answer:
        return None
    why = answer["hookSpecificOutput"]["permissionDecisionReason"]
    return {"decision": "block", "reason": why.replace(CALL, STOP)}


def _utf8_stdio():
    """Hook JSON is UTF-8 on every OS, whatever the locale (see check_text_io.py)."""
    for stream, extra in ((sys.stdin, {}), (sys.stdout, {"newline": "\n"}), (sys.stderr, {"newline": "\n"})):
        try:
            stream.reconfigure(encoding="utf-8", **extra)
        except (AttributeError, ValueError, OSError):
            pass


def main():
    _utf8_stdio()
    try:
        event = handback.loads(sys.stdin.buffer.read() or b"{}")
        answer = check(event) if isinstance(event, dict) else None
        if answer:
            print(handback.dumps(answer))
    except Exception:
        pass   # a failing check never blocks an agent
    return 0


def selftest():
    import json
    import subprocess
    import tempfile
    handback.pin_selftest_profile()

    def fire(env, cwd, script=os.path.abspath(__file__), **kw):
        env = dict(env)
        env.pop("CLAUDE_PROJECT_DIR", None)
        done = subprocess.run([sys.executable, "-I", script], input=json.dumps(dict(cwd=cwd, **kw)), capture_output=True, text=True, env=env, encoding="utf-8")
        assert done.returncode == 0 and done.stderr == "", (done.returncode, done.stderr)
        return json.loads(done.stdout) if done.stdout else None

    def lines(lab, folder):
        path = os.path.join(lab, folder, handback.LOG)
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(x) for x in fh.read().splitlines()]

    def brief(sub, aid, text):
        with open(os.path.join(sub, "agent-%s.jsonl" % aid), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")

    role = dict(budget_usd=1, time_min=1, model="m")
    with tempfile.TemporaryDirectory() as plug, tempfile.TemporaryDirectory() as lab, tempfile.TemporaryDirectory() as bare:
        with open(os.path.join(plug, handback.PROFILE_FILE), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(dict(name="lf", prefix="lf:", marker="__m__", store="__m__", scratch="__m__", other_role=dict(budget_usd=1, time_min=1),
                           roles={"builder": dict(role, handback_check="leaf_report"), "finder": dict(role, handback_check="report"), "looker": dict(role, handback_check="none")}), fh)
        env = dict(os.environ, CLAUDE_PLUGIN_ROOT=plug)
        os.makedirs(os.path.join(lab, "__m__"))
        sub = os.path.join(lab, "s", "subagents")
        os.makedirs(sub)

        def stop(aid, agent_type="lf:builder", **kw):
            ev = dict(dict(hook_event_name="SubagentStop", agent_id=aid, agent_type=agent_type, last_assistant_message="done", stop_hook_active=False,
                           agent_transcript_path=os.path.join(sub, "agent-%s.jsonl" % aid)), **kw)
            return fire(env, lab, **ev)

        # the leaf report the brief names: asked for once, at the stop, in the words of a stop
        brief(sub, "b1", "Your name is builder-1.\nreport: __reports__/x/report.md\nGo.")
        out = stop("b1")
        assert out and out["decision"] == "block" and "__reports__/x/report.md" in out["reason"], out
        assert "SubagentHandback" not in out["reason"] and "end your turn again" in out["reason"] and set(out) == {"decision", "reason"}, out
        assert stop("b1") is None, "once per agent: the second stop goes through"
        assert stop("b1", stop_hook_active=True) is None
        got = lines(lab, "__m__")
        assert [x["event"] for x in got] == ["deny"] and got[0]["agent_id"] == "b1" and got[0]["expected"] == "__reports__/x/report.md", got
        # the hand-back path and the stop path share one ask per agent, in either order
        brief(sub, "b2", "report: out/r.md\n")
        pre = dict(hook_event_name="PreToolUse", tool_name="SubagentHandback", tool_input={"message": "m"}, agent_id="b2", agent_type="lf:builder", agent_transcript_path=os.path.join(sub, "agent-b2.jsonl"))
        hand = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handback.py")   # the hand-back hook, as the SubagentHandback row runs it
        assert fire(env, lab, hand, **pre)["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert stop("b2") is None, "denied at the hand-back already"
        brief(sub, "b3", "report: out/r.md\n")
        assert stop("b3")["decision"] == "block"
        assert fire(env, lab, hand, **dict(pre, agent_id="b3", agent_transcript_path=os.path.join(sub, "agent-b3.jsonl"))) is None, "asked at the stop already"
        # the report is there; an empty file is not a report
        os.makedirs(os.path.join(lab, "out"))
        open(os.path.join(lab, "out", "r.md"), "w", encoding="utf-8", newline="\n").close()
        brief(sub, "b4", "report: out/r.md\n")
        assert stop("b4")["decision"] == "block", "an empty file is not a report"
        open(os.path.join(lab, "out", "r.md"), "w", encoding="utf-8", newline="\n").write("done\n")
        brief(sub, "b5", "report: out/r.md\n")
        before = len(lines(lab, "__m__"))
        assert stop("b5") is None and len(lines(lab, "__m__")) == before, "the report is there: no block, no line"
        # a brief that names no report: nothing to check, and a line says so
        brief(sub, "b6", "Your name is builder-6.\nGo.")
        assert stop("b6") is None and lines(lab, "__m__")[-1]["event"] == "leaf_report_unchecked"
        # the findings report of a `report` role, found by the agent's name in a path under __reports__
        brief(sub, "f1", "Your name is finder-w02-c.\nRead first: x")
        out = stop("f1", "lf:finder")
        assert out and out["decision"] == "block" and "__reports__/wave-02/finder-w02-c/00-findings_v0.md" in out["reason"] and "SubagentHandback" not in out["reason"], out
        assert stop("f1", "lf:finder") is None
        # roles that owe nothing, another family's agents, the main thread, other events, no lab
        assert stop("l1", "lf:looker") is None and stop("l2", "other:builder") is None
        assert fire(env, lab, **dict(hook_event_name="SubagentStop", agent_type="lf:builder", agent_transcript_path=os.path.join(sub, "agent-b1.jsonl"))) is None
        assert fire(env, lab, **dict(pre, agent_id="b7", agent_transcript_path=os.path.join(sub, "agent-b1.jsonl"), hook_event_name="PostToolUse")) is None
        assert fire(env, bare, hook_event_name="SubagentStop", agent_id="n1", agent_type="lf:builder", agent_transcript_path=os.path.join(sub, "agent-b1.jsonl")) is None and not os.listdir(bare), "no lab, no block, no folder"
        for raw in ("not json", "[]", "null", "{}"):
            done = subprocess.run([sys.executable, "-I", os.path.abspath(__file__)], input=raw, capture_output=True, text=True, env=env, encoding="utf-8")
            assert done.returncode == 0 and done.stdout == "" and done.stderr == "", (raw, done.stdout, done.stderr)
    print("PASS report_check")


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        selftest()
        sys.exit(0)
    try:
        code = main()
    except Exception:
        code = 0
    sys.exit(code)
