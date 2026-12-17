#!/usr/bin/env python3
"""The lead's hand-off: write the note, and tell the user how a new session starts from it.

    handoff.py write --goal T --decision T... --constraint T... --done T... [--find "QUERY | PATH"]... [--artefact P]... [--contract P]... [--root DIR]
    handoff.py start [--note FILE] [--host H] [--root DIR] [--run]
    handoff.py --selftest

`write` assembles `<store>/handoffs/<UTC timestamp>.md` under the brief contract (skills/brief-contract): the lead gives the four parts
(goal, decisions already made, constraints, when done) and the colgrep pointers; the script adds what the files hold: roadmap status (the
Nodes tables under the profile's `marker` folder), the agent registry (`<store>/agents.jsonl`) and open reviews (registry reviewers whose
hand-back in `<store>/handbacks/` has no `verdict:` line). What does not exist yet is named in the note as missing, never invented. The note is
refused (nothing written, exit 1) when a part is empty or when it names a file that is neither an `--artefact` nor a `--contract`.

`start` prints the first message for the new lead and, per host, how to start from it (`claude "<message>"`, `codex "<message>"`,
`kiro-cli chat --no-interactive "<message>"`; the Claude desktop app and VS Code only prefill, so a link). The host comes from `--host` or from
`CLAUDE_CODE_ENTRYPOINT`; when it is unknown every form is printed. It runs nothing: `--run` executes only the argv the user put in
`MURMURATION_HANDOFF_COMMAND` (a JSON list of strings, `{message}` replaced by the first message), else it refuses. It never touches the old
session's state. Each call appends one `restart` line to `<store>/harness.jsonl` (see the build-loop skill) for the ledger to complete.

The script never fails a session by itself: exit 0 on success, 1 on a refusal, 2 on usage.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("CLAUDE_PLUGIN_ROOT", os.path.dirname(HERE))   # this script belongs to the software plugin: its profile, not the research fallback
sys.path.insert(0, HERE)
import handback  # noqa: E402  (a sibling script: the plugin's profile and the harness log)

REGISTRY = "agents.jsonl"
HANDOFFS = "handoffs"
PARTS = ("Goal", "Decisions already made", "Constraints", "When done")
STATE = ("Roadmap status", "Open reviews", "Agent registry", "Locating code", "Artefacts and contracts")
FIRST_MESSAGE = ("You are the new lead of this project. Read the hand-off note %s: it holds the goal, the decisions already made, the roadmap status, "
                 "the open reviews and the agent registry. Continue from it; do not start over.")
EXTENSIONS = "py|rs|md|json|jsonl|toml|sh|ps1|ts|tsx|js|yml|yaml|txt|cfg|lock|html|css|c|h|cpp|go|java|rb"
FILE_TOKEN = re.compile(r"(?<![\w/.-])[\w.-]+(?:/[\w.-]+)*\.(?:%s)\b" % EXTENSIONS)
URL = re.compile(r"\w+://\S+")
ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|([^|]*)\|([^|]*)\|")
VERDICT = re.compile(r"^verdict:[ \t]*(ACCEPT|FIX|DRIFT|OVER-DEFENCE|ESCALATE)[ \t]*$", re.M)
MAX_README, MAX_LINES, MAX_AGENTS = 60, 24, 25
HOSTS = {
    "claude": ("Claude Code CLI", [("interactive", "claude %(m)s"), ("headless", "claude -p %(m)s")]),
    "codex": ("Codex", [("interactive", "codex %(m)s"), ("headless", "codex exec %(m)s")]),
    "kiro": ("Kiro CLI", [("headless", "kiro-cli chat --no-interactive %(m)s")]),
    "desktop": ("Claude desktop app (prefill only: you press send)", [("link", "claude://code/new?q=%(q)s&folder=%(f)s")]),
    "vscode": ("VS Code (link only; whether it sends by itself is not documented)", [("link", "vscode://GitHub.Copilot-Chat/chat?prompt=%(q)s")]),
}
ENTRYPOINTS = {"cli": "claude", "claude-desktop": "desktop", "claude-vscode": "vscode"}   # CLAUDE_CODE_ENTRYPOINT; anything else is unknown


def profile():
    return handback.hook_profile()


def find_root(given=None):
    """The project root: `--root`, else the nearest folder from the cwd upward with the profile's `marker` folder, else the cwd."""
    if given:
        return os.path.abspath(given)
    here = os.path.abspath(os.getcwd())
    p = here
    while True:
        if os.path.isdir(os.path.join(p, profile()["marker"])):
            return p
        if os.path.dirname(p) == p:
            return here
        p = os.path.dirname(p)


def store(root):
    return os.path.join(root, profile()["store"])


def node_name(raw):
    """A node as the Nodes table names it, without its folder slash or `.md`: a name, never a file."""
    name = raw.strip().rstrip("/")
    return name[:-3] if name.endswith(".md") else name


def roadmap_lines(root):
    """(lines, missing): one line per campaign README under the marker folder: counts by status, then the in-progress and blocked nodes."""
    base = os.path.join(root, profile()["marker"])
    if not os.path.isdir(base):
        return [], "no %s folder: the project has no roadmap yet" % profile()["marker"]
    out, seen = [], 0
    for folder, dirs, files in os.walk(base):
        dirs.sort()
        if "README.md" not in files:
            continue
        seen += 1
        if seen > MAX_README:
            out.append("... more campaign folders than the note lists")
            break
        count, names = {}, {"inprogress": [], "blocked": []}
        try:
            with open(os.path.join(folder, "README.md"), encoding="utf-8") as fh:
                rows = [m for m in (ROW.match(line) for line in fh) if m]
        except (OSError, UnicodeDecodeError):
            continue
        for m in rows:
            status = m.group(3)
            key = ("done" if "Done" in status else "inprogress" if "In Progress" in status else "blocked" if "Blocked" in status
                   else "planned" if "Planned" in status else "other")
            count[key] = count.get(key, 0) + 1
            if key in names:
                names[key].append(node_name(m.group(1)))
        if not rows:
            continue
        rel = os.path.relpath(folder, base).replace(os.sep, "/")
        line = "- %s: %s" % ("(root)" if rel == "." else rel, ", ".join("%d %s" % (count[k], k.replace("inprogress", "in progress")) for k in ("done", "inprogress", "blocked", "planned", "other") if k in count))
        for k, label in (("inprogress", "in progress"), ("blocked", "blocked")):
            if names[k]:
                line += "; %s: %s" % (label, ", ".join(names[k]))
        out.append(line)
    return out, None if out else "the %s folder holds no Nodes table" % profile()["marker"]


def registry(root):
    """(agents, missing): the registry's latest line per agent id, in file order; each dict has name, role, leaf."""
    path = os.path.join(store(root), REGISTRY)
    if not os.path.isfile(path):
        return [], "no agent registry yet (the software plugin's SubagentStart hook writes it)"
    seen = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and isinstance(rec.get("name") or rec.get("id"), str):
                    seen[rec.get("id") or rec["name"]] = rec
    except (OSError, UnicodeDecodeError):
        return [], "the agent registry cannot be read"
    return list(seen.values()), None


def short_role(role):
    return str(role or "?").rsplit(":", 1)[-1]


def verdict_of(root, name):
    """The last verdict word in the agent's hand-back file, or None."""
    safe = re.sub(r"[^\w.-]", "_", str(name))
    try:
        with open(os.path.join(store(root), "handbacks", safe + ".md"), encoding="utf-8", errors="replace") as fh:
            found = VERDICT.findall(fh.read())
    except OSError:
        return None
    return found[-1] if found else None


def bullets(items):
    return "\n".join("- " + i for i in items)


def file_tokens(text):
    return sorted(set(FILE_TOKEN.findall(URL.sub(" ", text))))


def beyond(text, allowed):
    """The file names in `text` that are neither an allowed artefact or contract nor the basename of one."""
    ok = set(allowed) | {os.path.basename(a) for a in allowed}
    return [t for t in file_tokens(text) if t not in ok]


def assemble(root, goal, decisions, constraints, done, finds, artefacts, contracts):
    """The note's text. Raises ValueError for an empty part."""
    for label, value in (("goal", goal), ("decision", decisions), ("constraint", constraints), ("done", done)):
        if not value or not "".join(value if isinstance(value, list) else [value]).strip():
            raise ValueError("the %s part is empty; the brief contract needs all four" % label)
    lines, missing = roadmap_lines(root)
    agents, reg_missing = registry(root)
    out = ["# Hand-off note", "", "## Goal", goal.strip(), "", "## Decisions already made", bullets(decisions), "", "## Constraints", bullets(constraints), "", "## When done", bullets(done), ""]
    out += ["## Roadmap status", "\n".join(lines) if lines else "Missing: " + missing, ""]
    if reg_missing:
        out += ["## Open reviews", "Unknown: " + reg_missing, ""]
    else:
        pending = [a for a in agents if short_role(a.get("role")) == "reviewer" and not verdict_of(root, a.get("name") or a.get("id"))]
        out += ["## Open reviews", bullets("%s (leaf %s)" % (a.get("name") or a.get("id"), node_name(os.path.basename(str(a.get("leaf") or "?")))) for a in pending) if pending
                else "none: every registered reviewer has a verdict", ""]
    if reg_missing:
        out += ["## Agent registry", "Missing: " + reg_missing, ""]
    else:
        shown = agents[-MAX_AGENTS:]
        out += ["## Agent registry", bullets("%s: %s, leaf %s" % (a.get("name") or a.get("id"), short_role(a.get("role")), node_name(os.path.basename(str(a.get("leaf") or "?")))) for a in shown) if shown
                else "empty", ""]
    out += ["## Locating code", bullets("colgrep search %s in %s" % (q.strip(), p.strip()) for q, _, p in (f.partition("|") for f in finds)) if finds
            else "No pointers given: use colgrep search with a natural-language query on the project root.", ""]
    out += ["## Artefacts and contracts"]
    out += [bullets(["to change: " + a for a in artefacts] + ["to obey: " + c for c in contracts]) if artefacts or contracts else "none named", ""]
    return "\n".join(out)


def check_note(text, artefacts=(), contracts=()):
    """Problems of a note against the contract: the four parts in order and non-empty, the state sections, and no file beyond the artefacts and contracts. [] when it passes."""
    problems = []
    heads = [(m.start(), m.group(1)) for m in re.finditer(r"^## (.+)$", text, re.M)]
    order = [h for _, h in heads]
    for part in PARTS + STATE:
        if part not in order:
            problems.append("missing section: " + part)
    mine = [h for h in order if h in PARTS]
    if mine != [p for p in PARTS if p in mine]:
        problems.append("the four parts are not in order")
    for i, (start, head) in enumerate(heads):
        body = text[start:heads[i + 1][0] if i + 1 < len(heads) else len(text)].split("\n", 1)[-1]
        if head in PARTS + STATE and not body.strip():
            problems.append("empty section: " + head)
    extra = beyond(text.split("## Artefacts and contracts")[0], list(artefacts) + list(contracts))
    if extra:
        problems.append("names files beyond the artefacts and contracts: " + ", ".join(extra))
    return problems


def write_note(root, goal, decisions, constraints, done, finds=(), artefacts=(), contracts=(), now=None):
    """Write the note; returns its path. ValueError (nothing written) when a part is empty or the note names a file it should not."""
    import datetime
    text = assemble(root, goal, list(decisions), list(constraints), list(done), list(finds), list(artefacts), list(contracts))
    problems = check_note(text, artefacts, contracts)
    if problems:
        raise ValueError("; ".join(problems))
    folder = os.path.join(store(root), HANDOFFS)
    os.makedirs(folder, exist_ok=True)
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    path, n = os.path.join(folder, stamp + ".md"), 1
    while True:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0))
            break
        except FileExistsError:
            n += 1
            path = os.path.join(folder, "%s-%d.md" % (stamp, n))
    with os.fdopen(fd, "wb") as fh:
        fh.write(text.encode("utf-8"))
    return path


def latest_note(root):
    folder = os.path.join(store(root), HANDOFFS)
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".md"))
    except OSError:
        return None
    return os.path.join(folder, names[-1]) if names else None


def detect_host(given=None, env=None):
    """`claude`, `codex`, `kiro`, `desktop`, `vscode`, or None when unknown (R05 names no environment variable for Codex or Kiro: pass `--host`)."""
    if given:
        return given
    return ENTRYPOINTS.get((env if env is not None else os.environ).get("CLAUDE_CODE_ENTRYPOINT", ""))


def start_command(root, note, host=None, env=None):
    """{host, message, forms}: forms is a list of (host label, mode, command or link) for the detected host, or for every host when it is unknown. Runs nothing."""
    rel = os.path.relpath(note, root).replace(os.sep, "/")
    message = FIRST_MESSAGE % rel
    which = detect_host(host, env)
    keys = [which] if which in HOSTS else list(HOSTS)
    q, f = urllib.parse.quote(message, safe=""), urllib.parse.quote(root, safe="")
    forms = [(HOSTS[k][0], mode, tpl % dict(m=shlex.quote(message), q=q, f=f)) for k in keys for mode, tpl in HOSTS[k][1]]
    return dict(host=which, message=message, rel=rel, forms=forms)


def configured_command(env=None):
    """The argv the user configured in MURMURATION_HANDOFF_COMMAND (a JSON list of strings with one `{message}`), or None."""
    raw = (env if env is not None else os.environ).get("MURMURATION_HANDOFF_COMMAND")
    try:
        argv = json.loads(raw) if raw else None
    except ValueError:
        return None
    ok = isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv) and any("{message}" in a for a in argv)
    return argv if ok else None


def record_restart(root, info, note_text, started):
    """One `restart` line in harness.jsonl: host, note (project-relative), brief_tokens (characters / 4), brief_files (files the note names), started."""
    handback.log_line(root, dict(event="restart", host=info["host"] or "unknown", note=info["rel"], brief_tokens=-(-len(note_text) // 4), brief_files=len(file_tokens(note_text)), started=started))


def cmd_write(args, root):
    opts = {"--goal": [], "--decision": [], "--constraint": [], "--done": [], "--find": [], "--artefact": [], "--contract": []}
    i = 0
    while i < len(args):
        if args[i] not in opts or i + 1 >= len(args):
            print("handoff.py write: unknown or incomplete option %r" % args[i], file=sys.stderr)
            return 2
        opts[args[i]].append(args[i + 1])
        i += 2
    try:
        path = write_note(root, " ".join(opts["--goal"]), opts["--decision"], opts["--constraint"], opts["--done"], opts["--find"], opts["--artefact"], opts["--contract"])
    except ValueError as e:
        print("handoff.py: note refused: %s" % e, file=sys.stderr)
        return 1
    print(path)
    return 0


def cmd_start(args, root):
    note, host, run, i = None, None, False, 0
    while i < len(args):
        if args[i] == "--run":
            run, i = True, i + 1
        elif args[i] in ("--note", "--host") and i + 1 < len(args):
            note, host = (args[i + 1], host) if args[i] == "--note" else (note, args[i + 1])
            i += 2
        else:
            print("handoff.py start: unknown or incomplete option %r" % args[i], file=sys.stderr)
            return 2
    note = os.path.abspath(note) if note else latest_note(root)
    if not note or not os.path.isfile(note):
        print("handoff.py start: no hand-off note; run `handoff.py write` first", file=sys.stderr)
        return 1
    info = start_command(root, note, host)
    with open(note, encoding="utf-8") as fh:
        text = fh.read()
    print("Note: %s\nFirst message for the new lead:\n%s\n" % (info["rel"], info["message"]))
    if info["host"] is None:
        print("The host is not known (set --host claude, codex, kiro, desktop or vscode); every form follows.")
    for label, mode, cmd in info["forms"]:
        print("%s, %s:\n  %s" % (label, mode, cmd))
    code, started = 0, False
    if run:
        argv = configured_command()
        if not argv:
            print("handoff.py start --run: nothing is configured. Set MURMURATION_HANDOFF_COMMAND to a JSON list of strings with one {message}; nothing was run.", file=sys.stderr)
            code = 1
        else:
            argv = [a.replace("{message}", info["message"]) for a in argv]
            print("Running the command you configured: %s" % " ".join(shlex.quote(a) for a in argv))
            code, started = subprocess.run(argv, cwd=root).returncode, True
    record_restart(root, info, text, started)
    return code


def selftest():
    import contextlib
    import io
    import tempfile
    import datetime

    def project(with_registry=True, with_roadmap=True):
        tmp = tempfile.mkdtemp(prefix="handoff-")
        marker, st = profile()["marker"], profile()["store"]
        os.makedirs(os.path.join(tmp, st, "handbacks"))
        if with_roadmap:
            os.makedirs(os.path.join(tmp, marker, "camp", "next"))
            with open(os.path.join(tmp, marker, "camp", "README.md"), "w", encoding="utf-8") as fh:
                fh.write("## Nodes\n| Node | Type | Status |\n|:--|:--|:--|\n| `next/` | Directory | Planned |\n| `alpha.md` | Leaf Task | Done |\n| `beta.md` | Leaf Task | In Progress |\n| `gamma.md` | Leaf Task | Blocked |\n")
        if with_registry:
            with open(os.path.join(tmp, st, REGISTRY), "w", encoding="utf-8") as fh:
                for rec in ({"id": "a1", "name": "implementer-beta", "role": "murmuration-software:implementer", "leaf": "beta.md"},
                            {"id": "r1", "name": "reviewer-alpha", "role": "reviewer", "leaf": "alpha"}, {"id": "r2", "name": "reviewer-beta", "role": "reviewer", "leaf": "beta"}):
                    fh.write(json.dumps(rec) + "\n")
            with open(os.path.join(tmp, st, "handbacks", "reviewer-alpha.md"), "w", encoding="utf-8") as fh:
                fh.write("review text\n\nverdict: ACCEPT\nfindings:\n")
        return tmp

    parts = dict(goal="Ship the hand-off.", decisions=["Notice once per session."], constraints=["Worktree only; no push."], done=["Gates pass; report under 200 words."])
    when = datetime.datetime(2026, 12, 17, 9, 0, 0, tzinfo=datetime.timezone.utc)

    def write(root, **kw):
        a = dict(parts, finds=["where the budget notice fires | core/python"], artefacts=["handoff.py"], contracts=["brief-contract"], now=when)
        a.update(kw)
        return write_note(root, a["goal"], a["decisions"], a["constraints"], a["done"], a["finds"], a["artefacts"], a["contracts"], a["now"])

    root = project()
    try:
        path = write(root)
        assert os.path.basename(path) == "20261217T090000Z.md" and os.path.dirname(path).endswith(os.path.join(profile()["store"], HANDOFFS)), path
        text = open(path, encoding="utf-8").read()
        assert check_note(text, ["handoff.py"], ["brief-contract"]) == [], check_note(text, ["handoff.py"], ["brief-contract"])
        for want in ("## Goal\nShip the hand-off.", "- camp: 1 done, 1 in progress, 1 blocked, 1 planned; in progress: beta; blocked: gamma", "- reviewer-beta (leaf beta)", "- implementer-beta: implementer, leaf beta",
                     "colgrep search where the budget notice fires in core/python", "- to change: handoff.py"):
            assert want in text, (want, text)
        assert "reviewer-alpha (leaf" not in text.split("## Open reviews")[1].split("##")[0], "a reviewer with a verdict is not open"
        assert write(root).endswith("20261217T090000Z-2.md"), "two notes in one second keep both"
        # refusals: an empty part; a file beyond the artefacts and contracts, in any part; nothing is written
        count = len(os.listdir(os.path.dirname(path)))
        for bad in (dict(goal=" "), dict(decisions=[]), dict(constraints=[""]), dict(done=[]), dict(decisions=["Read core/python/budget.py first."]),
                    dict(goal="Edit a.py, b.rs and notes.md"), dict(constraints=["see `src/lib/x.ts`"]), dict(finds=["a query | plugins/x/y.json"])):
            try:
                write(root, **bad)
            except ValueError:
                assert len(os.listdir(os.path.dirname(path))) == count, "a refused note leaves nothing"
                continue
            raise AssertionError("accepted %r" % bad)
        write(root, decisions=["Docs at https://example.org/a/b.md are the contract.", "Version 0.3.2 and e.g. stay."], artefacts=[], contracts=[])   # a URL and a version are not files
        write(root, decisions=["Change plugins/x/handoff.py"], artefacts=["plugins/x/handoff.py"])   # an artefact is allowed by its path, and by its basename
        write(root, decisions=["Change handoff.py"], artefacts=["plugins/x/handoff.py"])
        assert check_note("## Goal\nx\n", [], []) != [], "a note without the sections fails the check"
        shuffled = text.replace("## Goal", "## Decisions already made", 1)
        assert any("order" in p or "missing" in p for p in check_note(shuffled)), "sections out of order"
        # start: per host, a command or a link; nothing is run; the restart record is written
        calls = []
        real_run = subprocess.run
        subprocess.run = lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("start must run nothing"))
        try:
            expect = {"claude": ["claude '", "claude -p '"], "codex": ["codex '", "codex exec '"], "kiro": ["kiro-cli chat --no-interactive '"], "desktop": ["claude://code/new?q="], "vscode": ["vscode://GitHub.Copilot-Chat/chat?prompt="]}
            for host, wants in expect.items():
                info = start_command(root, path, host)
                got = [c for _, _, c in info["forms"]]
                assert len(got) == len(wants) and all(c.startswith(w) for c, w in zip(got, wants)), (host, got)
                assert info["rel"] in info["message"]
            assert len(start_command(root, path, None, env={})["forms"]) == sum(len(v[1]) for v in HOSTS.values()), "an unknown host gets every form"
            assert start_command(root, path, None, env={"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"})["host"] == "desktop"
            assert start_command(root, path, None, env={"CLAUDE_CODE_ENTRYPOINT": "cli"})["host"] == "claude"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                assert cmd_start(["--note", path, "--host", "claude"], root) == 0
            assert "claude -p " in out.getvalue() and not calls
            os.environ.pop("MURMURATION_HANDOFF_COMMAND", None)
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                assert cmd_start(["--run", "--host", "claude"], root) == 1, "--run with nothing configured"
            assert "nothing is configured" in err.getvalue() and not calls
        finally:
            subprocess.run = real_run
        log = [json.loads(x) for x in open(os.path.join(store(root), "harness.jsonl"), encoding="utf-8")]
        assert [r["event"] for r in log] == ["restart", "restart"] and log[0]["started"] is False and log[0]["host"] == "claude", log
        assert set(log[0]) == {"event", "host", "note", "brief_tokens", "brief_files", "started", "t"} and log[0]["brief_files"] == 1 and log[0]["brief_tokens"] > 100, log[0]
        # the configured command runs, with the message substituted
        assert configured_command({"MURMURATION_HANDOFF_COMMAND": '["echo", "{message}"]'}) == ["echo", "{message}"]
        for bad in ('["echo"]', "echo hi", "[1]", "{}", ""):
            assert configured_command({"MURMURATION_HANDOFF_COMMAND": bad}) is None, bad
        os.environ["MURMURATION_HANDOFF_COMMAND"] = json.dumps([sys.executable, "-I", "-c", "import sys; print('stub got', sys.argv[1][:20])", "{message}"])
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                assert cmd_start(["--note", path], root) == 0 and "stub got" not in out.getvalue(), "no --run: nothing runs"
                assert cmd_start(["--note", path, "--run", "--host", "claude"], root) == 0
        finally:
            del os.environ["MURMURATION_HANDOFF_COMMAND"]
        assert json.loads(open(os.path.join(store(root), "harness.jsonl"), encoding="utf-8").read().splitlines()[-1])["started"] is True
        assert os.path.exists(os.path.join(store(root), REGISTRY)) and os.path.exists(path), "the old state stays"
    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)
    # degradation: no registry, no roadmap: the note says so
    root = project(with_registry=False, with_roadmap=False)
    try:
        text = open(write(root), encoding="utf-8").read()
        assert "Missing: no %s folder" % profile()["marker"] in text and "Missing: no agent registry yet" in text and "Unknown: no agent registry" in text, text
        assert check_note(text, ["handoff.py"], ["brief-contract"]) == []
        assert latest_note(root) and start_command(root, latest_note(root), "codex")["forms"]
    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)
    print("PASS handoff")


def _utf8_stdio():
    """Notes and commands are UTF-8 on every OS, whatever the locale (check_text_io.py requires it of every script that ships)."""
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
    args = list(argv)
    root = None
    if "--root" in args:
        i = args.index("--root")
        root, args = args[i + 1] if i + 1 < len(args) else None, args[:i] + args[i + 2:]
    if args and args[0] in ("write", "start"):
        return (cmd_write if args[0] == "write" else cmd_start)(args[1:], find_root(root))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
