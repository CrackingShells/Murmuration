#!/usr/bin/env python3
"""Hand a resumed or compacted session what it needs to pick the work back up.

Runs as a SessionStart hook (matcher `resume|compact`). In an initialized lab project (one with a
profile `marker` folder, found from the session's first recorded `cwd`, else the payload `cwd`, else
CLAUDE_PROJECT_DIR: see `user_words.project_root`) it prints, on stdout, the brief of the profile's provider; the
platform adds that output to the session's context. Anywhere else it prints nothing.

What it prints is the profile's `resume_brief` provider (see PROVIDERS); `research_brief` is the research plugin's.

The script never fails the session: it always exits 0.

Usage:
    resume_brief.py              read a hook event from stdin, print the brief
    resume_brief.py --selftest   check the script on a temporary project
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import handback  # noqa: E402  (a sibling script: the plugin's profile)
import user_words  # noqa: E402  (a sibling script: one rule for which lab a hook event belongs to)

project_root = user_words.project_root  # session's first cwd, else payload cwd, else CLAUDE_PROJECT_DIR; None outside a lab


def research_brief(root):
    """The research lab's brief: the current wave note (the highest-numbered `__statera__/wave-NN.md` without a `closed:` date, else the latest) and the open puzzles (raised in `__scrupuli__/`, not disposed of by a closed wave note). The plugin's own `lab_status` reads them (imported here: a plugin with another provider has none)."""
    import lab_status
    out = ["# Lab brief (resumed session)", ""]
    wave = lab_status.current_wave(root)
    if wave:
        number, path, text = wave
        out += ["## Current wave note: %s" % lab_status.shown_path(path, root), "", text.rstrip(), ""]
    else:
        out += ["No wave note yet in `__statera__/`.", ""]
    puzzles = lab_status.open_puzzles(root)
    out.append("## Open puzzles (%d)" % len(puzzles))
    if puzzles:
        out.append("Each needs a disposition (followed or parked, with a reason) in a wave note at close.")
    for p in puzzles:
        text = p["text"] if len(p["text"]) <= 300 else p["text"][:297] + "..."
        out.append("- %s (%s): %s" % (p["id"], p["file"], text))
    warnings = lab_status.puzzle_warnings(root)
    if not puzzles:
        out.append("none among the puzzles that could be read: see the warnings below" if warnings else "none")
    out += ["! " + w for w in warnings]
    out += ["", "Claim labels and spend: run `/lab-status`."]
    return "\n".join(out)


BRIEF_LINES, REGISTRY_TAIL, REGISTRY_SHOWN, POINTER_LINES = 40, 1 << 16, 8, 8


def read_registry(root, store):
    """The registry's lines (dicts), oldest first, from the last REGISTRY_TAIL bytes of `<store>/agents.jsonl`; [] when there is none or it cannot be read."""
    path = os.path.join(root, store, "agents.jsonl")
    try:
        with open(path, "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            fh.seek(max(0, size - REGISTRY_TAIL))
            data = fh.read(REGISTRY_TAIL)
    except OSError:
        return []
    out = {}   # the last line of an id wins (the registry completes a line by appending it again), at the place of its first
    for raw in data.split(b"\n")[1 if size > REGISTRY_TAIL else 0:]:
        try:
            rec = json.loads(raw.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(rec, dict) and isinstance(rec.get("id"), str):
            out[rec["id"]] = rec
    return list(out.values())


def registry_partial(root, store):
    """(KB read, KB in the file) when `read_registry` sees only the tail of `<store>/agents.jsonl`, else None. A statement derived from a partial read must say so."""
    try:
        size = os.path.getsize(os.path.join(root, store, "agents.jsonl"))
    except OSError:
        return None
    return (REGISTRY_TAIL >> 10, -(-size // 1024)) if size > REGISTRY_TAIL else None


def partial_text(partial):
    return "registry read partially (last %d KB of %d KB); open reviews may be missing" % partial


def has_verdict(root, rec):
    """True when the agent's hand-back file holds a section of its id whose text parses as a verdict (verdict.parse_verdict)."""
    import verdict
    try:
        with open(handback.file_for(root, str(rec.get("name"))), "rb") as fh:
            secs = handback.sections(fh.read())
    except (OSError, ValueError):
        return False
    for sec in secs:
        if sec["agent_id"] == rec["id"] and sec["status"].startswith("delivered"):
            try:
                verdict.parse_verdict(sec["text"].decode("utf-8", "replace"))
                return True
            except verdict.VerdictError:
                pass
    return False


def latest_note(root, store):
    """The newest hand-off note under `<store>/handoffs/` (project-relative, `/`-separated), or None. Names are `<UTC stamp>.md` or `<stamp>-<n>.md` for a second note in the same second."""
    import re
    folder = os.path.join(root, store, "handoffs")
    try:
        names = [n for n in os.listdir(folder) if re.fullmatch(r"\d{8}T\d{6}Z(-\d+)?\.md", n) and os.path.isfile(os.path.join(folder, n))]
    except OSError:
        return None
    if not names:
        return None
    key = lambda n: (n[:16], int(n[17:-3] or 1))
    return "%s/handoffs/%s" % (store, max(names, key=key))


def open_leaves(root, store):
    """[(slug, branch)] of the leaves with a `new` record and no later `done` in `<store>/leaves.jsonl` (the records leaf.py appends), oldest first; a line that is not a record is skipped; [] when there is no file or it cannot be read."""
    out = {}
    try:
        with open(os.path.join(root, store, "leaves.jsonl"), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and isinstance(rec.get("slug"), str):
            if rec.get("event") == "new":
                out[rec["slug"]] = rec.get("branch") if isinstance(rec.get("branch"), str) else "task/" + rec["slug"]
            elif rec.get("event") == "done":
                out.pop(rec["slug"], None)
    return list(out.items())


def note_pointers(root, note):
    """The bullets under `## Locating code` of the hand-off note `note` (project-relative), without the line that says no pointers were given; [] when it cannot be read."""
    import re
    try:
        with open(os.path.join(root, *note.split("/")), encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError):
        return []
    m = re.search(r"^## Locating code\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return [x for x in (m.group(1).splitlines() if m else []) if x.startswith("- ")]


def software_brief(root):
    """The software lab's brief, at most BRIEF_LINES lines: the open leaves (worktrees not yet closed), the open reviews (registered agents of a role whose name has `review` in it, with no verdict in their hand-back), the last registered agents, and the pointers of the latest hand-off note. It reads no roadmap: the lead names it among the note's pointers."""
    profile = handback.hook_profile()
    out = ["# Software brief (resumed session)", ""]
    note = latest_note(root, profile["store"])
    if note:
        out += ["Latest hand-off note: %s" % note, "Decisions are recorded in that note.", ""]
    leaves = open_leaves(root, profile["store"])
    out.append("## Open leaves (%d)" % len(leaves))
    out += ["- %s (%s)" % (slug, branch) for slug, branch in leaves[:6]]
    if len(leaves) > 6:
        out.append("... and %d more" % (len(leaves) - 6))
    agents = read_registry(root, profile["store"])
    reviews = [a for a in agents if "review" in str(a.get("role", "")) and not has_verdict(root, a)]
    partial = registry_partial(root, profile["store"])
    out += ["", "## Open reviews (%d%s)" % (len(reviews), " in the part read" if partial else "")]
    if partial:
        out.append("! " + partial_text(partial))
    out += ["- %s (%s)%s" % (a.get("name"), a.get("id"), " on %s" % a["leaf"] if a.get("leaf") else "") for a in reviews[-6:]]
    if len(reviews) > 6:
        out.append("... and %d older" % (len(reviews) - 6))
    out += ["", "## Agents (last %d of %d; the `registry_list` tool has the rest)" % (min(len(agents), REGISTRY_SHOWN), len(agents))]
    out += ["- %s [%s]%s %s" % (a.get("name"), a.get("role"), " " + a["leaf"] if a.get("leaf") else "", a.get("ts") or "") for a in agents[-REGISTRY_SHOWN:]]
    if not agents:
        out.append("none registered")
    if partial:
        out.append("! the agents above are the last of a registry that was read partially")
    pointers = note_pointers(root, note) if note else []
    if pointers:
        out += ["", "## Pointers from the latest hand-off note"] + pointers[:POINTER_LINES]
        if len(pointers) > POINTER_LINES:
            out.append("... and %d more in the note" % (len(pointers) - POINTER_LINES))
    out = [x if len(x) <= 200 else x[:197] + "..." for x in out]
    if len(out) > BRIEF_LINES:
        out = out[:BRIEF_LINES - 1] + ["... (%d more lines cut)" % (len(out) - BRIEF_LINES + 1)]
    return "\n".join(out)


PROVIDERS = {"research": research_brief, "software": software_brief}   # the profile's `resume_brief` names one


def brief(root):
    """The brief for a project as text, or '' when the project is not a lab or the profile names no provider this file has."""
    if not root or not os.path.isdir(os.path.join(root, handback.hook_profile()["marker"])):
        return ""
    provider = PROVIDERS.get(handback.hook_profile()["resume_brief"])
    return provider(root) if provider else ""


def selftest():
    import subprocess
    import tempfile

    handback.pin_selftest_profile()

    with tempfile.TemporaryDirectory() as tmp:
        def run(extra_env=None):
            env = dict(os.environ)
            env.pop("CLAUDE_PROJECT_DIR", None)
            env.update(extra_env or {})
            proc = subprocess.run([sys.executable, os.path.abspath(__file__)],
                                  input=json.dumps({"cwd": tmp, "source": "resume"}),
                                  capture_output=True, text=True, env=env, encoding="utf-8")
            assert proc.returncode == 0, proc.stderr
            return proc.stdout

        assert run() == "", "must be silent outside a lab"
        os.makedirs(os.path.join(tmp, "__statera__"))
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import lab_status  # noqa: F401  (the research plugin's own script, which the research provider needs)
        except ImportError:
            assert run() == "", "a provider whose script this plugin lacks prints nothing and does not fail"
            selftest_software()
            print("PASS resume_brief (the research provider is not tested here: no lab_status.py in this plugin)")
            return
        out = run()
        assert "No wave note yet" in out and "none" in out
        with open(os.path.join(tmp, "__statera__", "wave-01.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("# Wave 01\n\nopened: 2026-01-01\n\nWAVE ONE BODY\n\nclosed: 2026-01-05\n")
        with open(os.path.join(tmp, "__statera__", "wave-02.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("# Wave 02\n\nopened: 2026-01-06\n\nWAVE TWO BODY\n")
        os.makedirs(os.path.join(tmp, "__scrupuli__"))
        with open(os.path.join(tmp, "__scrupuli__", "wave-01-explorer.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("## S-w01-explorer-1\nodd rows\nrefs: a.csv\n\n## S-w01-explorer-2\nodd figure\nrefs: b.png\n")
        with open(os.path.join(tmp, "__statera__", "wave-01.md"), "a", encoding="utf-8", newline="\n") as fh:
            fh.write("\n| S-w01-explorer-2 | parked: cosmetic |\n")
        out = run()
        assert "WAVE TWO BODY" in out and "WAVE ONE BODY" not in out, out
        assert "## Current wave note: __statera__/wave-02.md\n" in out and "(__scrupuli__/wave-01-explorer.md)" in out, out
        assert "S-w01-explorer-1" in out and "odd rows" in out and "S-w01-explorer-2" not in out, out
        assert "! " not in out, out
        with open(os.path.join(tmp, "__scrupuli__", "wave-02-explorer-w02-a.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("## Puzzle without an id\nbody\n\n## S-w02-explorer-w02-a-1\nsecond explorer\n")
        out = run()
        assert "S-w02-explorer-w02-a-1" in out and "! " in out and "'## Puzzle without an id' is not a puzzle id" in out, out
        with open(os.path.join(tmp, "__scrupuli__", "wave-02-explorer-w02-a.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("1. numbered prose, no heading\n")
        os.remove(os.path.join(tmp, "__scrupuli__", "wave-01-explorer.md"))
        out = run()
        assert "none among the puzzles that could be read" in out and "has text but no `## S-wNN" in out, out
        # CLAUDE_PROJECT_DIR no longer outranks the payload cwd (the lab above cwd is found first)
        assert "WAVE TWO BODY" in run({"CLAUDE_PROJECT_DIR": os.path.join(tmp, "elsewhere")})
        proc = subprocess.run([sys.executable, os.path.abspath(__file__)], input="not json",
                              capture_output=True, text=True, cwd=tmp, env={**os.environ, "CLAUDE_PROJECT_DIR": ""}, encoding="utf-8")
        assert proc.returncode == 0
    selftest_e0()
    selftest_software()
    print("PASS resume_brief")


def selftest_software():
    """The software provider on a temporary project: the open leaves, the open reviews, the registry tail, the latest note's pointers, the caps and the empty project."""
    import tempfile
    store = handback.pin_selftest_profile()   # the research fixture: only its marker and store folder names are used here

    def put(path, text, binary=False):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with (open(path, "wb") if binary else open(path, "w", encoding="utf-8", newline="\n")) as fh:
            fh.write(text)

    def section(aid, name, kind, text):
        body = text.encode("utf-8")
        return ("## hand-back 1 | 2026-12-17T10:00:00+00:00 | agent_id=%s type=%s event=SubagentStop status=delivered bytes=%d sha256=%s\n%s\n\n" % (aid, kind, len(body), "0" * 12, handback.FRAME)).encode("utf-8") + body + b"\n"

    def leaf_events(*events):
        return "\n".join(json.dumps(e) for e in events) + "\n"
    with tempfile.TemporaryDirectory() as tmp:
        lab = os.path.join(tmp, "lab")
        put(os.path.join(lab, store, "leaves.jsonl"), leaf_events(
            {"event": "new", "slug": "camp-a", "branch": "task/camp-a"}, {"event": "new", "slug": "camp-b", "branch": "task/camp-b"},
            {"event": "new", "slug": "camp-c", "branch": "task/camp-c"}, {"event": "done", "slug": "camp-a", "branch": "task/camp-a"}) + "not json\n")
        reg = [dict(id="a1", name="implementer-1", role="implementer", leaf="camp/b", ts="2026-12-17T10:00:00+09:00"),
               dict(id="a2", name="reviewer-1", role="reviewer", leaf="camp/a", ts="2026-12-17T10:01:00+09:00"),
               dict(id="a3", name="reviewer-2", role="reviewer", leaf=None, ts="2026-12-17T10:02:00+09:00"),
               dict(id="a4", name="reviewer-3", role="reviewer", leaf=None, ts="2026-12-17T10:03:00+09:00")]
        put(os.path.join(lab, store, "agents.jsonl"), "\n".join(json.dumps(r) for r in reg + [dict(reg[0], leaf="camp/b")]) + "\nnot json\n")
        put(os.path.join(lab, store, "handbacks", "reviewer-1.md"), section("a2", "reviewer-1", "x:reviewer", "looked at it.\n\nverdict: ACCEPT\n"), True)
        put(os.path.join(lab, store, "handbacks", "reviewer-2.md"), section("a3", "reviewer-2", "x:reviewer", "I looked at it and it seems fine.\n"), True)
        os.chdir(tmp)
        out = software_brief(lab)
        lines = out.split("\n")
        assert "## Open leaves (2)" in out and "- camp-b (task/camp-b)" in out and "- camp-c (task/camp-c)" in out and "camp-a" not in out, out
        assert "## Open reviews (2)" in out and "- reviewer-2 (a3)" in out and "- reviewer-3 (a4)" in out and "reviewer-1 (a2)" not in out, out
        assert "## Agents (last 4 of 4" in out and "- implementer-1 [implementer] camp/b 2026-12-17T10:00:00+09:00" in out, out
        assert len(lines) <= BRIEF_LINES and out.index("## Open leaves") < out.index("## Open reviews") < out.index("## Agents"), out
        assert "Latest hand-off note" not in out and "Pointers" not in out and "oadmap" not in out, out
        for n in ("20261217T090000Z.md", "20261217T090000Z-2.md", "20261217T085959Z-9.md", "notes.md", "99999999T999999Z.txt"):   # the newest is the second note of one second; names off the pattern do not count
            put(os.path.join(lab, store, "handoffs", n), "# note\n\n## Locating code\n- colgrep search the old way in old/\n")
        put(os.path.join(lab, store, "handoffs", "20261217T090000Z-2.md"), "# note\n\n## Goal\nx\n\n## Locating code\n- colgrep search the plan in docs/roadmap\n- colgrep search the budget notice in core\n\n## Artefacts and contracts\nnone named\n")
        out = software_brief(lab)
        assert "Latest hand-off note: %s/handoffs/20261217T090000Z-2.md" % store in out and "Decisions are recorded in that note." in out, out
        assert "## Pointers from the latest hand-off note\n- colgrep search the plan in docs/roadmap\n- colgrep search the budget notice in core" in out and "old way" not in out and "none named" not in out, out
        put(os.path.join(lab, store, "handoffs", "20261217T090000Z-2.md"), "# note\n\n## Locating code\nNo pointers given: use colgrep search with a natural-language query on the project root.\n")
        assert "Pointers" not in software_brief(lab), "no bullets, no section"
        for k in range(60):   # a long registry, many open leaves and many pointers: capped
            reg.append(dict(id="n%d" % k, name="scout-%d" % k, role="scout", leaf="x" * 400, ts="t"))
        put(os.path.join(lab, store, "agents.jsonl"), "\n".join(json.dumps(r) for r in reg) + "\n")
        put(os.path.join(lab, store, "leaves.jsonl"), leaf_events(*[{"event": "new", "slug": "m%d" % k, "branch": "task/m%d" % k} for k in range(30)]))
        put(os.path.join(lab, store, "handoffs", "20261217T090000Z-2.md"), "## Locating code\n" + "".join("- colgrep search q%d in p\n" % k for k in range(20)))
        big = software_brief(lab)
        assert len(big.split("\n")) <= BRIEF_LINES and max(len(x) for x in big.split("\n")) <= 200 and "... and 24 more" in big and "(last 8 of 64" in big and "... and 12 more in the note" in big, big
        lab2 = os.path.join(tmp, "lab2")   # the registry's first line is an open reviewer, then 84 KB of implementers: the tail read must not say "none"
        rows = [dict(id="early", name="reviewer-early", role="reviewer", leaf=None, ts="t")] + [dict(id="i%d" % k, name="implementer-%d" % k, role="implementer", leaf=None, ts="t") for k in range(1000)]
        put(os.path.join(lab2, store, "agents.jsonl"), "\n".join(json.dumps(r) for r in rows) + "\n")
        assert registry_partial(lab2, store) is not None and registry_partial(lab, store) is None
        out = software_brief(lab2)
        assert "## Open reviews (0 in the part read)" in out and "! registry read partially (last 64 KB of " in out and "open reviews may be missing" in out and "reviewer-early" not in out, out
        out = software_brief(os.path.join(tmp, "empty"))
        assert "## Open leaves (0)" in out and "none registered" in out and "## Open reviews (0)" in out, out


def selftest_e0():
    """The E0 cases for a resumed session: the brief comes from the session's lab, not from CLAUDE_PROJECT_DIR or the shell's cwd."""
    import subprocess
    import tempfile

    def lab(path, body, git):
        os.makedirs(os.path.join(path, "__statera__"))
        with open(os.path.join(path, "__statera__", "wave-01.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("# Wave 01\n\nopened: 2026-01-01\n\n%s\n" % body)
        if git == "dir":
            os.makedirs(os.path.join(path, ".git"))
        else:
            with open(os.path.join(path, ".git"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write("gitdir: /elsewhere/.git/worktrees/x\n")

    def session(path, cwds):
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"type": "queue-operation"}) + "\n")
            for cwd in cwds:
                fh.write(json.dumps({"type": "user", "cwd": cwd}) + "\n")
        return path

    with tempfile.TemporaryDirectory() as tmp:
        main, wt, other = (os.path.join(tmp, d) for d in ("main", "wt", "other"))
        lab(main, "MAIN BODY", "dir")
        lab(wt, "WT BODY", "file")
        lab(other, "OTHER BODY", "dir")
        plain = os.path.join(tmp, "plain")
        os.makedirs(os.path.join(plain, ".git"))

        def run(cwd, transcript=None, project_dir=None, source="compact"):
            env = dict(os.environ)
            env.pop("CLAUDE_PROJECT_DIR", None)
            if project_dir:
                env["CLAUDE_PROJECT_DIR"] = project_dir
            event = {"cwd": cwd, "source": source}
            if transcript:
                event["transcript_path"] = transcript
            proc = subprocess.run([sys.executable, os.path.abspath(__file__)], input=json.dumps(event),
                                  capture_output=True, text=True, env=env, cwd=tmp, encoding="utf-8")
            assert proc.returncode == 0, proc.stderr
            return proc.stdout

        who = lambda out: sorted(w for w in ("MAIN BODY", "WT BODY", "OTHER BODY") if w in out)
        # Desktop worktree pair: CLAUDE_PROJECT_DIR = main checkout, session started in the worktree
        assert who(run(wt, session(os.path.join(tmp, "a"), [wt]), main)) == ["WT BODY"]
        assert who(run(wt, None, main)) == ["WT BODY"]  # no transcript path in the payload
        # the shell sits in another checkout when the session is compacted
        for moved in (main, other, plain):
            assert who(run(moved, session(os.path.join(tmp, "b"), [wt, moved]), main)) == ["WT BODY"], moved
        # started in main, shell now in the worktree
        assert who(run(wt, session(os.path.join(tmp, "c"), [main, wt]), main)) == ["MAIN BODY"]
        # headless start in a lab, with and without CLAUDE_PROJECT_DIR
        assert who(run(main, session(os.path.join(tmp, "d"), [main]))) == ["MAIN BODY"]
        assert who(run(main, session(os.path.join(tmp, "d"), [main]), main, "resume")) == ["MAIN BODY"]
        # no lab anywhere: silent
        assert run(plain, session(os.path.join(tmp, "e"), [plain]), plain) == ""
        assert run(plain) == ""
        assert run(plain, None, os.path.join(tmp, "nowhere")) == ""


def _utf8_stdio():
    """Hook JSON and reports are UTF-8 on every OS, whatever the locale: `python -I` ignores PYTHONUTF8 and PYTHONIOENCODING, and a Windows pipe is otherwise read and written in the ANSI code page."""
    for stream, extra in ((sys.stdin, {}), (sys.stdout, {"newline": "\n"}), (sys.stderr, {"newline": "\n"})):
        try:
            stream.reconfigure(encoding="utf-8", **extra)
        except (AttributeError, ValueError, OSError):
            pass


def main():
    _utf8_stdio()
    if "--selftest" in sys.argv[1:]:
        selftest()
        return 0
    try:
        raw = sys.stdin.read()
        try:
            event = json.loads(raw) if raw.strip() else {}
        except ValueError:
            event = {}
        text = brief(project_root(event))
        if text:
            print(text)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except AssertionError:
        raise
    except Exception:
        code = 0
    sys.exit(code)
