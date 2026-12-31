#!/usr/bin/env python3
"""End-to-end checks of the two plugins together, on a scratch project (repository tool, not shipped; Python standard library only).

    python3 -I scripts/e2e_family.py             gates 2-4: overrides, coexistence, the software loop; no model session, no tokens, no network
    python3 -I scripts/e2e_family.py --install   the same, then the install check: a scratch local marketplace, `claude plugin install` into a temporary
                                                 CLAUDE_CONFIG_DIR (and HOME), the installed skills, agents and MCP tools listed, the directory deleted

Gate 1 is `scripts/golden_hooks.py --check` and the hand-off scorer is `scripts/e2e_handoff.py`; both are run or imported here, not copied.
Hooks run the way hooks.json runs them: `install_binary.py` puts `${CLAUDE_PLUGIN_DATA}/bin/murmuration-hooks.exe` in a data folder of its own per plugin (a launcher without budgets when the plugin
ships no verified binary), and the hook rows exec that file with the event on stdin. The MCP servers run over stdio with JSON-RPC lines. Nothing needs a model: where a check would,
it is not made here and the report says so.

Everything lives under one temporary root (TMPDIR) removed at the end; the plugin trees are hashed before and after and must not change (parameters are swapped without a rebuild).
Exit 0 when every check passes.
"""
import hashlib
import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
sys.dont_write_bytecode = True
import e2e_handoff as eh  # noqa: E402  (the hand-off scorer's stub and scorer)
import golden_hooks as gh  # noqa: E402  (transcript records)

PLUGINS = {}
for _key, _dir in (("research", "murmuration-research"), ("software", "murmuration-software")):
    _root = os.path.join(REPO, "plugins", _dir)
    with open(os.path.join(_root, "profile.json"), encoding="utf-8") as _fh:
        PLUGINS[_key] = dict(json.load(_fh), key=_key, root=_root, scripts=os.path.join(_root, "scripts"))
FAILURES = []


def check(ok, label, detail=""):
    print("%s %s%s" % ("PASS" if ok else "FAIL", label, "" if ok or not detail else ": " + str(detail)[:600]))
    if not ok:
        FAILURES.append(label)
    return ok


def tree_digest(root):
    """sha256 over the paths and bytes of a plugin tree, bytecode caches left out."""
    h = hashlib.sha256()
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for f in sorted(files):
            p = os.path.join(base, f)
            h.update(os.path.relpath(p, root).encode() + b"\0")
            with open(p, "rb") as fh:
                h.update(fh.read())
    return h.hexdigest()


GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GIT_ENV.update(GIT_AUTHOR_NAME="e2e", GIT_AUTHOR_EMAIL="e2e@example.invalid", GIT_COMMITTER_NAME="e2e", GIT_COMMITTER_EMAIL="e2e@example.invalid", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def git(cwd, *args, check_rc=True):
    done = subprocess.run(["git"] + list(args), cwd=cwd, env=GIT_ENV, capture_output=True, text=True, encoding="utf-8")
    if check_rc and done.returncode:
        raise RuntimeError("git %s: %s" % (" ".join(args), done.stderr.strip()))
    return done


def env_for(plug, data=None, project=None, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "MURMURATION")) or k == "MURMURATION_EXE"}
    env["CLAUDE_PLUGIN_ROOT"] = plug["root"]
    if data:
        env["CLAUDE_PLUGIN_DATA"] = data
    if project:
        env["CLAUDE_PROJECT_DIR"] = project
    env.update(extra)
    return env


def run(plug, script, args, cwd, data=None, stdin=None, **extra):
    return subprocess.run([sys.executable, "-I", os.path.join(plug["scripts"], script)] + list(args), input=stdin, capture_output=True, text=True, encoding="utf-8", cwd=cwd,
                          env=env_for(plug, data, **extra))


def install_hooks(plug, tmp):
    """SessionStart's install_binary.py into a data folder of this plugin's own; returns (data folder, what was installed)."""
    data = os.path.join(tmp, "data-" + plug["key"])
    os.makedirs(data)
    done = run(plug, "install_binary.py", [], tmp, data=data)
    if done.returncode:
        raise RuntimeError("install_binary %s: %s" % (plug["key"], done.stderr.strip()))
    exe = os.path.join(data, "bin", "murmuration-hooks.exe")
    with open(exe, "rb") as fh:
        head = fh.read(2)
    return data, ("launcher (scripts/run_hook.py)" if head == b"#!" else "binary" + (" from MURMURATION_EXE" if os.environ.get("MURMURATION_EXE") else "")) + ("; " + done.stderr.strip().splitlines()[0][:100] if done.stderr.strip() else "")


def hook(plug, data, sub, event, cwd):
    """The hooks.json row: `${CLAUDE_PLUGIN_DATA}/bin/murmuration-hooks.exe <sub>` with the event on stdin. (returncode, parsed stdout or None)."""
    done = subprocess.run([os.path.join(data, "bin", "murmuration-hooks.exe"), sub], input=json.dumps(event), capture_output=True, text=True, encoding="utf-8", cwd=cwd, env=env_for(plug, data))
    out = None
    if done.stdout.strip():
        try:
            out = json.loads(done.stdout)
        except ValueError:
            out = done.stdout
    return done.returncode, out


def note_of(out):
    return (out or {}).get("hookSpecificOutput", {}).get("additionalContext") if isinstance(out, dict) else None


def denied(out):
    return isinstance(out, dict) and (out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny" or out.get("decision") == "block")


def mcp(plug, project, calls, server=None, schemas=None):
    """One stdio session: initialize, then each (tool, arguments); returns (serverInfo, [tool names], [results as dicts or error text]). `server` overrides the plugin root (an installed copy)."""
    root = server or plug["root"]
    msgs = [dict(jsonrpc="2.0", id=1, method="initialize", params=dict(protocolVersion="2025-11-25", capabilities={}, clientInfo=dict(name="e2e_family", version="0"))),
            dict(jsonrpc="2.0", method="notifications/initialized"), dict(jsonrpc="2.0", id=2, method="tools/list")]
    msgs += [dict(jsonrpc="2.0", id=10 + i, method="tools/call", params=dict(name=n, arguments=a)) for i, (n, a) in enumerate(calls)]
    env = env_for(dict(plug, root=root), project=project)
    done = subprocess.run([sys.executable, "-I", os.path.join(root, "scripts", "mcp_server.py")], input="".join(json.dumps(m) + "\n" for m in msgs), capture_output=True, text=True,
                          encoding="utf-8", cwd=project, env=env, timeout=60)
    by = {}
    for line in done.stdout.splitlines():
        m = json.loads(line)
        by[m.get("id")] = m
    results = []
    for i in range(len(calls)):
        r = by.get(10 + i, {}).get("result", {})
        text = (r.get("content") or [{}])[0].get("text", "")
        try:
            results.append(dict(json.loads(text), isError=bool(r.get("isError"))) if not r.get("isError") else dict(error=text, isError=True))
        except ValueError:
            results.append(dict(error=text, isError=True))
    if schemas is not None:   # the live input schemas, by tool name
        schemas.update({t["name"]: t["inputSchema"] for t in by[2]["result"]["tools"]})
    return by[1]["result"]["serverInfo"], [t["name"] for t in by[2]["result"]["tools"]], results


SKILL_WITH_EXAMPLES = {"software": os.path.join("skills", "build-loop", "SKILL.md"), "research": os.path.join("skills", "research-loop", "SKILL.md")}
SCHEMA_CHECK = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nimport mcp_server\nerrors = []\nvalue, schema = json.load(sys.stdin)\nmcp_server.check_args(value, schema, 'arguments', errors)\nprint(json.dumps(errors))\n")


def check_skill_examples(tmp):
    """The example arguments the loop skills print for ledger_predict and ledger_close validate against the live input schemas, and the calls succeed, restarts and merges filed (the docs cannot drift
    from the tools); the only ledger.py command a loop skill shows is the one with no tool, `review`, and it runs."""
    for key, marker in (("software", "__opificium__"), ("research", "__statera__")):
        plug = PLUGINS[key]
        text = open(os.path.join(plug["root"], SKILL_WITH_EXAMPLES[key]), encoding="utf-8").read()
        examples = dict(re.findall(r"```json (ledger_predict|ledger_close)\n(.*?)\n```", text, re.S))
        check(set(examples) == {"ledger_predict", "ledger_close"}, "%s: the loop skill shows one example call each of ledger_predict and ledger_close" % key, sorted(examples))
        if set(examples) != {"ledger_predict", "ledger_close"}:
            continue
        proj = os.path.join(tmp, key)
        os.makedirs(os.path.join(proj, marker))
        # the worker transcript the ledger_close example names, at `<session dir>` (a placeholder in the skill, this project here)
        os.makedirs(os.path.join(proj, "subagents"), exist_ok=True)
        with open(os.path.join(proj, "subagents", "agent-a1.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(gh.rec_user("Goal: add x. Find it with colgrep.") + gh.usd_asst("q1", 1.0) + gh.usd_asst("q2", 1.0))
        args = {name: json.loads(body.replace("<session dir>", proj.replace(os.sep, "/"))) for name, body in examples.items()}
        schemas = {}
        _, _, (pred, closed) = mcp(plug, proj, [("ledger_predict", args["ledger_predict"]), ("ledger_close", args["ledger_close"])], schemas=schemas)
        for name in args:
            got = subprocess.run([sys.executable, "-I", "-c", SCHEMA_CHECK, plug["scripts"]], input=json.dumps([args[name], schemas[name]]), capture_output=True, text=True, encoding="utf-8")
            problems = json.loads(got.stdout) if got.returncode == 0 else [got.stderr[-200:]]
            check(not problems, "%s: the %s example validates against the live input schema" % (key, name), problems)
        check(not pred.get("isError") and pred.get("recorded") and not closed.get("isError") and closed.get("closed"), "%s: the example calls succeed (predict, then close)" % key, (pred, closed))
        kinds = {"software": ["merge", "restart"], "research": ["restart"]}[key]
        check(sorted(f["kind"] for f in closed.get("filed", [])) == kinds and not closed.get("errors"), "%s: the ledger_close example files %s through the tool" % (key, " and ".join(kinds)),
              (closed.get("filed"), closed.get("errors")))
        # the documented ledger.py commands, which exist only for a step with no tool, run against this project's store: a reviewer hand-back is made at the path the example names
        cmds = dict(re.findall(r"```sh (ledger_\w+)\n(.*?)\n```", text, re.S))
        want = {"software": {"ledger_review"}, "research": set()}[key]
        check(set(cmds) == want, "%s: the loop skill shows a ledger.py command only for the step no tool covers" % key, sorted(cmds))
        os.makedirs(os.path.join(proj, "__opificium__", "handbacks"), exist_ok=True)
        with open(os.path.join(proj, "__opificium__", "handbacks", "reviewer-alpha.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("Reviewed.\n\nverdict: FIX\nfindings:\n- core/x.py: a defect\n")
        for name, line in sorted(cmds.items()):
            argv = [w.replace("${CLAUDE_PLUGIN_ROOT}", plug["root"]) for w in shlex.split(line)]
            argv[0] = sys.executable
            done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", cwd=proj, env=env_for(plug, project=proj))
            kind = name.split("_")[1]
            rec = json.loads(done.stdout) if done.returncode == 0 else {}
            check(done.returncode == 0 and rec.get("kind") == kind, "%s: the documented `ledger.py %s` command runs and files a %s record" % (key, kind, kind), (done.stdout[-200:], done.stderr[-300:]))
        check(all(x["calibrated_as"] for x in pred.get("per_session", [])) and all(x["role"] in plug["roles"] for x in pred.get("per_session", [])) if pred.get("per_session") else True,
              "%s: the example roles are the plugin's own roles" % key)


def policy_file(project, top=None, plugins=None):
    os.makedirs(os.path.join(project, ".murmuration"), exist_ok=True)
    body = {}
    if top is not None:
        body["policy"] = top
    if plugins is not None:
        body["plugins"] = {k: {"policy": v} for k, v in plugins.items()}
    with open(os.path.join(project, ".murmuration", "policy.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(body, fh)


def decide(plug, project, question):
    """`cost_model.decide` under the plugin's profile merged with the project's override, in a fresh process (nothing cached, nothing rebuilt)."""
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import profile, cost_model; prof, over = profile.load_profile(sys.argv[2], sys.argv[3]); "
            "r = cost_model.decide.decide(sys.argv[4], prof['policy']); print(json.dumps(dict(choice=r['choice'], break_even=r['break_even'], margin=r['margin'], over=over)))")
    done = subprocess.run([sys.executable, "-I", "-c", code, plug["scripts"], plug["root"], project, question], capture_output=True, text=True, encoding="utf-8", env=env_for(plug))
    if done.returncode:
        raise RuntimeError("decide: " + done.stderr[-300:])
    return json.loads(done.stdout)


def toy_repo(tmp, name="toy", both=False):
    """A git repository whose `leaves.jsonl` holds three leaves (alpha closed, beta and gamma open), one commit on main.
    `both` adds the research plugin's `__statera__` folder, so that a project holds the markers of the two plugins."""
    repo = os.path.join(tmp, name)
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    eh.write_leaves(repo)
    with open(os.path.join(repo, "src.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("one\n")
    with open(os.path.join(repo, ".gitignore"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("__opificium__/\n__instrumenta__/\n__statera__/\n.murmuration/\n")
    if both:
        os.makedirs(os.path.join(repo, "__statera__"))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "toy")
    return repo


def subagent_start(plug, data, repo, aid, atype, name, leaf=None, session="s1"):
    """A SubagentStart event as the platform sends it, with the brief in the agent's transcript."""
    sess = os.path.join(repo, ".sessions", session)
    tx = os.path.join(sess, "subagents", "agent-%s.jsonl" % aid)
    os.makedirs(os.path.dirname(tx), exist_ok=True)
    with open(tx, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(gh.rec_user("Your name is %s.\n%sGo.\n" % (name, "leaf: %s\n" % leaf if leaf else "")))
    return dict(hook_event_name="SubagentStart", cwd=repo, agent_id=aid, agent_type=atype, transcript_path=sess + ".jsonl", permission_mode="default", session_id=session)


def jsonl(path):
    try:
        return [json.loads(x) for x in open(path, encoding="utf-8")]
    except OSError:
        return []


def find_files(root):
    out = []
    for base, _, files in os.walk(root):
        out += [os.path.relpath(os.path.join(base, f), root) for f in files]
    return sorted(out)


# ---------------------------------------------------------------- gate 2

def check_overrides(tmp):
    """Changing lambda, restart_overhead_K or lead.continuity in `.murmuration/policy.json` changes the answers, with no rebuild; `status` shows the override and its source."""
    soft, res = PLUGINS["software"], PLUGINS["research"]
    proj = os.path.join(tmp, "over")
    os.makedirs(os.path.join(proj, "__opificium__"))
    data, mode = install_hooks(soft, tmp)
    print("INFO software hooks run as: " + mode)

    base2, base1 = decide(soft, proj, "second_reviewer"), decide(soft, proj, "lead_continuity")
    check((base2["choice"], base1["choice"]) == ("one_reviewer", "restart") and not base2["over"], "baseline: lambda 9 gives one reviewer, K 3-20 gives restart", (base2, base1))

    policy_file(proj, {"lambda": {"value": 20, "source": "e2e: lambda"}})
    got = decide(soft, proj, "second_reviewer")
    check(got["choice"] == "two_reviewers" and got["over"] == {"lambda": "e2e: lambda"}, "lambda 9 -> 20 flips second_reviewer to two reviewers", got)
    got = decide(res, proj, "second_reviewer")
    check(got["choice"] == "two_reviewers", "the same override reaches the research plugin", got)

    policy_file(proj, {"restart_overhead_K": {"low": 40, "high": 60, "source": "e2e: K"}})
    got = decide(soft, proj, "lead_continuity")
    check(got["choice"] == "compaction" and got["over"] == {"restart_overhead_K": "e2e: K"}, "restart_overhead_K 3-20 -> 40-60 flips lead_continuity to compaction", got)

    # lead.continuity and the hand-off threshold: the budget hook's notice, through the installed hook row
    def notice(ctx, session):
        return note_of(hook(soft, data, "budget", eh.record(proj, ctx, session=session), proj)[1])
    policy_file(proj, {})
    base = [notice(199999, "a"), notice(200000, "b")]
    policy_file(proj, {"lead.handoff_at": {"value": 250000, "source": "e2e: handoff_at"}})
    raised = [notice(200000, "c"), notice(250000, "d")]
    policy_file(proj, {"lead.continuity": {"value": "compact", "source": "e2e: continuity"}})
    compact = notice(400000, "e")
    check(base[0] is None and base[1] and "lead.handoff_at" in base[1], "hand-off notice at the profile's handoff_at (200000), not below", base)
    check(raised[0] is None and raised[1], "lead.handoff_at 250000 moves the notice with it", raised)
    check(compact is None, "lead.continuity compact: no notice at 400000", compact)

    # status shows the override with its source
    policy_file(proj, {"lambda": {"value": 20, "source": "e2e: lambda"}, "lead.continuity": {"value": "compact", "source": "e2e: continuity"}})
    info, _, (status, shown) = mcp(soft, proj, [("status", {}), ("policy_show", {"key": "lambda"})])
    check(status.get("overridden") == {"lambda": "e2e: lambda", "lead.continuity": "e2e: continuity"} and shown["policy"]["lambda"]["value"] == 20 and shown["overridden"] == {"lambda": "e2e: lambda"},
          "status and policy_show show the overrides and their sources", (status, shown))


# ---------------------------------------------------------------- gate 3

def check_coexistence(tmp):
    """Both plugins enabled in one project: each budget hook budgets only its own family, each server answers under its own name, the data folders differ."""
    soft, res = PLUGINS["software"], PLUGINS["research"]
    repo = toy_repo(tmp, "both", both=True)
    d_s, m_s = install_hooks(soft, tmp)
    d_r, m_r = install_hooks(res, tmp)
    print("INFO hooks run as: software %s; research %s" % (m_s, m_r))
    check(soft["store"] != res["store"] and soft["marker"] != res["marker"] and d_s != d_r, "the stores, the markers and the data folders differ", (soft["store"], res["store"]))

    cases = [("e1", "murmuration-research:explorer", "explorer-1", "res"), ("e2", "murmuration:explorer", "explorer-2", "res"),
             ("i1", "murmuration-software:implementer", "implementer-1", "soft"), ("i2", "murmuration-software:reviewer", "reviewer-1", "soft")]
    want = {"res": "USD 3.00 and 20 minutes", "soft": None}
    for aid, atype, name, owner in cases:
        ev = subagent_start(soft, d_s, repo, aid, atype, name)
        (rc_s, out_s), (rc_r, out_r) = hook(soft, d_s, "budget", ev, repo), hook(res, d_r, "budget", ev, repo)
        mine, other = (out_r, out_s) if owner == "res" else (out_s, out_r)
        check(rc_s == rc_r == 0 and note_of(mine) and "USD" in note_of(mine) and note_of(other) is None, "SubagentStart %s: budgeted by the %s hook only" % (atype, "research" if owner == "res" else "software"),
              (note_of(out_r), note_of(out_s)))
        for row in ("registry",):
            hook(soft, d_s, row, ev, repo), hook(res, d_r, row, ev, repo)
    notes = {k: note_of(hook(p, d, "budget", subagent_start(soft, d_s, repo, "g1", "general-purpose", "builtin-1"), repo)[1]) for k, p, d in (("research", res, d_r), ("software", soft, d_s))}
    check(not any(notes.values()), "an unprefixed built-in agent (general-purpose) is budgeted by neither hook", notes)

    files = {k: find_files(os.path.join(repo, p["store"])) for k, p in (("research", res), ("software", soft))}
    ids = lambda k: sorted({m for f in files[k] for m in re.findall(r"/(?:agent-)?([a-z]\d)\.", "/" + f)})   # noqa: E731
    reg_r = [r["id"] for r in jsonl(os.path.join(repo, res["store"], "agents.jsonl"))]
    reg_s = [r["id"] for r in jsonl(os.path.join(repo, soft["store"], "agents.jsonl"))]
    check(sorted(set(reg_r) - {"g1"}) == ["e1", "e2"] and sorted(set(reg_s) - {"g1"}) == ["i1", "i2"], "each registry holds its own family's agents", (reg_r, reg_s))
    log_r = {r.get("agent_id") for r in jsonl(os.path.join(repo, res["store"], "harness.jsonl"))} - {"g1", None}
    log_s = {r.get("agent_id") for r in jsonl(os.path.join(repo, soft["store"], "harness.jsonl"))} - {"g1", None}
    check(log_r == {"e1", "e2"} and log_s == {"i1", "i2"}, "each harness.jsonl holds its own agents' lines", (log_r, log_s))
    check(files["research"] and files["software"] and os.path.realpath(os.path.join(repo, res["store"])) != os.path.realpath(os.path.join(repo, soft["store"])),
          "each plugin's state landed in its own store folder (%d and %d files)" % (len(files["research"]), len(files["software"])), files)

    # distinct overrides per plugin through `plugins.<name>.policy`
    policy_file(repo, plugins={res["name"]: {"lambda": {"value": 3, "source": "e2e: research"}}, soft["name"]: {"lambda": {"value": 30, "source": "e2e: software"}}})
    (i_s, t_s, (st_s, pol_s, reg_ss)), (i_r, t_r, (st_r, pol_r, reg_rr)) = [mcp(p, repo, [("status", {}), ("policy_show", {"key": "lambda"}), ("registry_list", {})]) for p in (soft, res)]
    check((i_s["name"], i_r["name"]) == ("murmuration-software", "murmuration-research"), "each MCP server answers under its own name", (i_s, i_r))
    check({"status", "policy_show", "cost_predict", "ledger_predict", "ledger_close", "registry_list"} <= set(t_s) and set(t_s) == set(t_r), "both servers list the family's tools", (t_s, t_r))
    check(pol_s["policy"]["lambda"]["value"] == 30 and pol_r["policy"]["lambda"]["value"] == 3 and st_s["overridden"] == {"lambda": "e2e: software"} and st_r["overridden"] == {"lambda": "e2e: research"},
          "a per-plugin override reaches only its plugin (status shows its source)", (st_s["overridden"], st_r["overridden"]))
    check(sorted(a["id"] for a in reg_ss["agents"] if a["id"] != "g1") == ["i1", "i2"] and sorted(a["id"] for a in reg_rr["agents"] if a["id"] != "g1") == ["e1", "e2"],
          "registry_list of each server shows its own agents", (reg_ss, reg_rr))
    spent = lambda st: sorted(a["agent_id"] if "agent_id" in a else a.get("id") for a in st.get("agents", []))   # noqa: E731
    check(set(spent(st_s)) - {"g1"} == {"i1", "i2"} and set(spent(st_r)) - {"g1"} == {"e1", "e2"}, "status of each server lists its own agents' spend", (spent(st_s), spent(st_r)))


# ---------------------------------------------------------------- gate 4

GUARD_DENY = ["git checkout -- src.txt", "git checkout .", "git restore src.txt", "git restore .", "git stash", "git stash pop", "git -C . stash push -m x", "cd . && git restore src.txt",
              "git config user.name x", "git rebase -x true main", "bash -c 'git stash'"]
GUARD_ALLOW = ["git status", "git log --oneline", "git stash list", "git commit -m x", "git checkout -b topic", "git config --get user.name", "ls"]


def bash(repo, command, **more):
    return dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input=dict(command=command), cwd=repo, **more)


def check_software_loop(tmp):
    soft = PLUGINS["software"]
    repo = toy_repo(tmp, "loop")
    data, _ = install_hooks(soft, tmp)

    # /leaf: create, list, refuse an unmerged close, merge, clean
    def leaf(*args, cwd=repo):
        return run(soft, "leaf.py", ["--project", repo] + list(args), cwd, data=data)
    made = leaf("new", "camp/alpha")
    rec = json.loads(made.stdout.split("\nexport")[0]) if made.returncode == 0 else {}
    wt, target = rec.get("worktree", ""), rec.get("target", "")
    check(made.returncode == 0 and os.path.isdir(wt) and os.path.isdir(target) and os.path.dirname(wt) == repo + "-worktrees" and git(repo, "branch", "--list", "task/camp-alpha").stdout.strip(),
          "/leaf new: a worktree, the branch task/camp-alpha and a target dir outside the worktree", made.stdout + made.stderr)
    listed = leaf("list")
    check(listed.returncode == 0 and re.search(r"camp-alpha\s.*\bok\b", listed.stdout), "/leaf list shows the leaf with no leftovers", listed.stdout)
    with open(os.path.join(wt, "alpha.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("work\n")
    refused_dirty = leaf("done", "camp-alpha")
    git(wt, "add", "-A")
    git(wt, "commit", "-q", "-m", "alpha")
    refused_unmerged = leaf("done", "camp-alpha")
    check(refused_dirty.returncode != 0 and refused_unmerged.returncode != 0 and os.path.isdir(wt), "/leaf done refuses uncommitted work and an unmerged branch, and removes nothing", (refused_dirty.stderr, refused_unmerged.stderr))
    git(repo, "merge", "-q", "--no-ff", "-m", "merge alpha", "task/camp-alpha")
    closed = leaf("done", "camp-alpha")
    check(closed.returncode == 0 and not os.path.lexists(wt) and not os.path.lexists(target) and not git(repo, "branch", "--list", "task/camp-alpha").stdout.strip() and not os.path.exists(repo + "-worktrees"),
          "/leaf done after the merge: worktree, target dir, branch and the shared folders are gone", closed.stdout + closed.stderr)
    events = [r.get("event") or r.get("kind") for r in jsonl(os.path.join(repo, soft["store"], "leaves.jsonl"))]
    check(len(events) >= 2, "/leaf records its events in the store's leaves.jsonl", events)

    # the git guard: the M4 commands, over uncommitted work
    with open(os.path.join(repo, "src.txt"), "a", encoding="utf-8", newline="\n") as fh:
        fh.write("uncommitted\n")
    bad = [c for c in GUARD_DENY if not denied(hook(soft, data, "git_guard", bash(repo, c), repo)[1])]
    check(not bad, "git guard denies the M4 commands over uncommitted work (%d)" % len(GUARD_DENY), bad)
    bad = [c for c in GUARD_ALLOW if denied(hook(soft, data, "git_guard", bash(repo, c), repo)[1])]
    check(not bad, "git guard lets the safe forms through (%d)" % len(GUARD_ALLOW), bad)
    sub = dict(agent_id="x1", agent_type="murmuration-software:implementer")
    push_sub, push_main = hook(soft, data, "git_guard", bash(repo, "git push origin main", **sub), repo)[1], hook(soft, data, "git_guard", bash(repo, "git push origin main"), repo)[1]
    other = hook(soft, data, "git_guard", bash(repo, "git push origin main", agent_id="x2", agent_type="murmuration-research:author"), repo)[1]
    check(denied(push_sub) and not denied(push_main) and not denied(other), "git push: denied to a software subagent, allowed to the main thread, none of this plugin's business for another family's agent", (push_sub, push_main, other))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "tidy")
    clean = [denied(hook(soft, data, "git_guard", bash(repo, c), repo)[1]) for c in ("git stash", "git checkout -- src.txt")]
    check(clean == [False, False], "on a clean tree stash and checkout -- pass (nothing to lose: the guard asks git status)", clean)

    # the leaf records and the registry before a hand-off; the hooks register the agents
    for aid, name, role, leaf_name in eh.AGENTS:
        ev = subagent_start(soft, data, repo, aid, "murmuration-software:" + role, name, leaf="camp/%s.md" % leaf_name)
        hook(soft, data, "registry", ev, repo)
    reg = jsonl(os.path.join(repo, soft["store"], "agents.jsonl"))
    check([(a["name"], a["role"]) for a in reg] == [(n, r) for _, n, r, _ in eh.AGENTS], "the registry hook wrote the three agents", reg)

    # verdicts: a reviewer's hand-back through the SubagentStop hook, then the ledger's review records
    texts = {"reviewer-alpha": "Looks right.\n\nverdict: ACCEPT\nfindings:\n", "reviewer-beta": "Two things.\n\nverdict: FIX\nfindings:\n- parser: drops the last line\n- tests: no case for an empty file\n"}
    for aid, name in (("r1", "reviewer-alpha"), ("r2", "reviewer-beta")):
        ev = subagent_start(soft, data, repo, aid, "murmuration-software:reviewer", name)
        stop = dict(ev, hook_event_name="SubagentStop", last_assistant_message=texts[name] if name == "reviewer-alpha" else texts[name])
        if name == "reviewer-alpha":   # the other stays open: no hand-back yet
            hook(soft, data, "handback", stop, repo)
    back = os.path.join(repo, soft["store"], "handbacks", "reviewer-alpha.md")
    check(os.path.isfile(back) and b"verdict: ACCEPT" in open(back, "rb").read(), "the SubagentStop hook stored the reviewer's hand-back", find_files(os.path.join(repo, soft["store"])))
    fix = os.path.join(tmp, "fix.md")
    with open(fix, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(texts["reviewer-beta"])
    r1 = run(soft, "ledger.py", ["--lab", repo, "review", "camp/alpha", back], repo)
    r2 = run(soft, "ledger.py", ["--lab", repo, "review", "camp/beta", fix], repo)
    junk = os.path.join(tmp, "junk.md")
    with open(junk, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("no verdict here\n")
    r3 = run(soft, "ledger.py", ["--lab", repo, "review", "camp/beta", junk], repo)
    recs = [r for r in jsonl(os.path.join(repo, soft["store"], "ledger.jsonl")) if r.get("kind") == "review"]
    check(r1.returncode == r2.returncode == 0 and r3.returncode != 0 and [(r["leaf"], r["verdict"], len(r["findings"])) for r in recs] == [("camp/alpha", "ACCEPT", 0), ("camp/beta", "FIX", 2)],
          "verdicts parse into review records (ACCEPT, FIX with two findings); a text with no verdict is refused and files nothing", (r1.stderr, r2.stderr, r3.stderr, recs))

    # the lead hand-off: the note, the stub host command that reads only the note, the SessionStart brief; the leaf records and the registry untouched
    keep = {p: open(os.path.join(repo, p), "rb").read() for p in [os.path.join(soft["store"], "leaves.jsonl"), os.path.join(soft["store"], "agents.jsonl")]}
    want = dict(open_leaves=sorted(eh.OPEN_LEAVES), roadmap=eh.ROADMAP, open_reviews=["reviewer-beta"], registry=sorted(n for _, n, _, _ in eh.AGENTS), decisions=sorted(eh.DECISIONS))
    written = run(soft, "handoff.py", ["write", "--goal", "Finish camp.", "--decision", eh.DECISIONS[0], "--decision", eh.DECISIONS[1], "--constraint", "no push", "--done", "alpha merged", "--find", eh.FIND], repo, data=data)
    note = written.stdout.strip()
    with open(os.path.join(tmp, "stub.py"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(eh.STUB)
    command = json.dumps([sys.executable, "-I", os.path.join(tmp, "stub.py"), "{message}"])
    started = run(soft, "handoff.py", ["start", "--run", "--host", "claude"], repo, data=data, MURMURATION_HANDOFF_COMMAND=command)
    shown = re.search(r"^ANSWER (\{.*\})$", started.stdout, re.M)
    right = eh.score(json.loads(shown.group(1)), want) if shown else []
    check(written.returncode == 0 and os.path.isfile(note) and len(right) == len(want), "a new lead resumes from the note: %d of %d answers match the files" % (len(right), len(want)),
          (written.stderr, started.stdout[-300:], started.stderr[-300:], shown and shown.group(1)))
    brief = run(soft, "resume_brief.py", [], repo, data=data, stdin=json.dumps(dict(cwd=repo, source="compact"))).stdout
    got = eh.from_brief(brief, repo)
    check(len(eh.score(got, want)) == len(want), "the SessionStart compact brief carries the same open leaves, roadmap pointer, reviews, registry and decisions", (got, want))
    check(all(open(os.path.join(repo, p), "rb").read() == b for p, b in keep.items()), "the hand-off left the leaf records and the registry as they were")

    # a predicted level closes with a drift verdict
    prices = dict(u=3.0, r=0.3, y=15.0, w=3.75)
    topo = dict(sessions=[dict(role="general-purpose", label="implementer", n=2)])
    info, _, (pred, ) = mcp(soft, repo, [("ledger_predict", dict(level="e2e-l1", topology=topo, prices=prices))])
    ev = subagent_start(soft, data, repo, "w1", "murmuration-software:implementer", "implementer-w1", session="s2")
    hook(soft, data, "budget", ev, repo)
    tx = os.path.join(repo, ".sessions", "s2", "subagents", "agent-w1.jsonl")
    with open(tx, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(timed(gh.usd_asst("q1", 4.0)))
    hook(soft, data, "budget", dict(ev, hook_event_name="SubagentStop"), repo)
    _, _, (closed_rec, shown) = mcp(soft, repo, [("ledger_close", dict(level="e2e-l1", agents=["w1"])), ("status", {})])
    check(pred.get("recorded") and not closed_rec.get("isError") and closed_rec.get("inside") is False and closed_rec.get("drift"),
          "a predicted level closes with a drift verdict (predicted USD %s, actual outside the interval)" % pred.get("predicted_usd"), (pred, closed_rec))
    last = (shown.get("ledger") or {})
    check(bool(last), "status shows the closed level's prediction against its actuals", shown.get("ledger"))

    # the hand-off scorer's own harness (a toy project of its own, the mutation checks included)
    done = subprocess.run([sys.executable, "-I", os.path.join(REPO, "scripts", "e2e_handoff.py")], capture_output=True, text=True, encoding="utf-8", env=env_for(soft))
    check(done.returncode == 0, "scripts/e2e_handoff.py passes (%s)" % (done.stdout.strip().splitlines() or ["no output"])[-1], done.stdout[-500:] + done.stderr[-300:])


def timed(line):
    """A transcript line stamped now, as the host writes it: a request without a time is in no level's window."""
    return json.dumps(dict(json.loads(line), timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"))) + "\n"


def check_resumed_spend(tmp):
    """The hooks' `used` runs on from one resume to the next: a level's actual is what its agent added in the level's runs, each dollar once, and a finished agent is not "still running"."""
    soft = PLUGINS["software"]
    repo = toy_repo(tmp, "resume")
    data, _ = install_hooks(soft, tmp)
    prices = dict(u=3.0, r=0.3, y=15.0, w=3.75)
    ev = None

    def predict(level):
        mcp(soft, repo, [("ledger_predict", dict(level=level, topology=dict(sessions=[dict(role="implementer", n=2)]), prices=prices))])

    def work(rid, usd):
        """One run as the platform plays it: start (again, on a resume), a request, stop, then the hand-back check, which logs a line after the run's end."""
        nonlocal ev
        if ev is None:
            ev = subagent_start(soft, data, repo, "w1", "murmuration-software:implementer", "implementer-w1")
        hook(soft, data, "budget", ev, repo)
        with open(os.path.join(repo, ".sessions", "s1", "subagents", "agent-w1.jsonl"), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(timed(gh.usd_asst(rid, usd)))
        hook(soft, data, "budget", dict(ev, hook_event_name="SubagentStop"), repo)
        hook(soft, data, "handback", dict(ev, hook_event_name="PreToolUse", tool_name="SubagentHandback", tool_input={}), repo)

    def close(level):
        _, _, (rec, ) = mcp(soft, repo, [("ledger_close", dict(level=level))])
        return rec

    predict("l1")
    work("q1", 1.0)
    work("q2", 0.5)
    one = close("l1")
    check(abs(one.get("actual_usd", 0) - 1.5) < 1e-3, "an agent resumed within a level costs what its transcript holds (USD 1.50), not the sum of its running totals", one)
    check(one.get("partial") is False, "an agent that ended is not reported as still running because of the lines logged after its end", one)
    predict("l2")
    work("q3", 0.25)
    two = close("l2")
    check(abs(two.get("actual_usd", 0) - 0.25) < 1e-3, "an agent resumed in a later level costs that level only what it added there (USD 0.25)", two)


# ---------------------------------------------------------------- gate 5 (install)

def check_install(tmp):
    """A scratch local marketplace listing both plugins; `claude plugin install` into a temporary CLAUDE_CONFIG_DIR (and HOME); what the install holds; the directory removed."""
    if not shutil.which("claude"):
        print("UNVERIFIED install: no `claude` on PATH")
        return
    mkt, cfg, home = (os.path.join(tmp, n) for n in ("marketplace", "claude-config", "home"))
    os.makedirs(os.path.join(mkt, ".claude-plugin"))
    os.makedirs(cfg)
    os.makedirs(home)
    entries = []
    for p in PLUGINS.values():
        shutil.copytree(p["root"], os.path.join(mkt, "plugins", p["name"]), ignore=shutil.ignore_patterns("__pycache__", "target"))
        entries.append(dict(name=p["name"], source="./plugins/" + p["name"], description=p["name"]))
    with open(os.path.join(mkt, ".claude-plugin", "marketplace.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(dict(name="e2e-family", owner=dict(name="e2e"), plugins=entries), fh)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
    env.update(CLAUDE_CONFIG_DIR=cfg, HOME=home)

    def cli(*args):
        done = subprocess.run(["claude", "plugin"] + list(args), capture_output=True, text=True, encoding="utf-8", env=env, cwd=tmp, timeout=180)
        print("INFO claude plugin %s -> exit %d: %s" % (" ".join(args), done.returncode, (done.stdout + done.stderr).strip().replace("\n", " | ")[:300]))
        return done
    added = cli("marketplace", "add", mkt)
    if not check(added.returncode == 0, "claude plugin marketplace add <scratch marketplace>", added.stderr):
        return
    for p in PLUGINS.values():
        done = cli("install", "%s@e2e-family" % p["name"])
        check(done.returncode == 0, "claude plugin install %s@e2e-family" % p["name"], done.stdout + done.stderr)
    listed = cli("list", "--json")
    try:
        names = sorted(x.get("id", x.get("name", "")) for x in json.loads(listed.stdout))
    except ValueError:
        names = []
    check(names == ["murmuration-research@e2e-family", "murmuration-software@e2e-family"], "both plugins are listed as installed", listed.stdout[:300])
    for p in PLUGINS.values():
        found = []
        for base, dirs, _ in os.walk(os.path.join(cfg, "plugins")):
            if os.path.isfile(os.path.join(base, "profile.json")) and os.path.basename(os.path.dirname(os.path.join(base, "profile.json"))) and json.load(open(os.path.join(base, "profile.json"), encoding="utf-8")).get("name") == p["name"]:
                found.append(base)
        if not check(len(found) == 1, "%s: one installed copy in the config directory" % p["name"], found):
            continue
        root = found[0]
        skills = sorted(os.path.basename(os.path.dirname(f)) for f in (os.path.join(b, "SKILL.md") for b, _, fs in os.walk(os.path.join(root, "skills")) if "SKILL.md" in fs) if os.path.isfile(f))
        agents = sorted(f[:-3] for f in os.listdir(os.path.join(root, "agents")) if f.endswith(".md"))
        cmds = sorted(f[:-3] for f in os.listdir(os.path.join(root, "commands")) if f.endswith(".md")) if os.path.isdir(os.path.join(root, "commands")) else []
        project = os.path.join(tmp, "proj-" + p["key"])
        os.makedirs(project)
        info, tools, _ = mcp(p, project, [], server=root)
        print("INFO %s installed: skills %s; agents %s; commands %s; MCP server %s tools %s" % (p["name"], skills, agents, cmds, info["name"], tools))
        check(info["name"] == p["name"] and len(tools) >= 6 and skills and agents, "%s: the installed copy has skills, agents and an MCP server that answers under its own name" % p["name"], (info, tools, skills, agents))
        details = cli("details", p["name"] + "@e2e-family")
        check(details.returncode == 0, "claude plugin details %s" % p["name"], details.stderr)
    # the loader itself starts the plugins' MCP servers (the ${CLAUDE_PLUGIN_ROOT} in their args is its to substitute): `claude mcp list` health-checks them
    project = os.path.join(tmp, "proj-mcp")
    os.makedirs(project)
    done = subprocess.run(["claude", "mcp", "list"], capture_output=True, text=True, encoding="utf-8", env=env, cwd=project, timeout=180)
    lines = [l.strip() for l in (done.stdout + done.stderr).splitlines() if "murmuration" in l]
    print("INFO claude mcp list -> exit %d: %s" % (done.returncode, " | ".join(lines)[:500] or (done.stdout + done.stderr).strip()[:300]))
    check(len(lines) == 2 and all("Connected" in l or "\u2713" in l for l in lines), "claude mcp list: both plugin MCP servers connect through the loader", lines)
    # nothing of the user's own configuration was involved: the temporary directory is the one that grew
    check(os.path.isfile(os.path.join(cfg, "plugins", "installed_plugins.json")) or any(os.scandir(cfg)), "the temporary config directory holds the install")


def main(argv):
    base = tempfile.mkdtemp(prefix="e2e-family-")
    tmp = os.path.realpath(base)
    before = {k: tree_digest(p["root"]) for k, p in PLUGINS.items()}
    try:
        eh.isolate(os.path.join(tmp, "home"))
        for step in (check_overrides, check_coexistence, check_software_loop, check_resumed_spend, check_skill_examples) + ((check_install,) if "--install" in argv else ()):
            sub = os.path.join(tmp, step.__name__)
            os.makedirs(sub)
            try:
                step(sub)
            except Exception as e:   # a harness failure is a failure, with where it happened
                import traceback
                FAILURES.append("%s raised %s" % (step.__name__, e))
                print("FAIL %s raised: %s" % (step.__name__, traceback.format_exc()[-800:]))
        after = {k: tree_digest(p["root"]) for k, p in PLUGINS.items()}
        check(before == after, "the plugin trees are byte-identical after the run (no rebuild, nothing written into them)")
    finally:
        shutil.rmtree(base, ignore_errors=True)
        for p in PLUGINS.values():
            for base_dir, dirs, _ in os.walk(p["root"]):
                for d in [d for d in dirs if d == "__pycache__"]:
                    shutil.rmtree(os.path.join(base_dir, d), ignore_errors=True)
    print("FAIL" if FAILURES else "PASS", "e2e_family", len(FAILURES), "failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
