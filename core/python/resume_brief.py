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


ROADMAP_TOOL = ("skills", "managing-roadmaps", "scripts", "dirtree-rdm.sh")   # the roadmap tool the plugin vendors, from the plugin root
BRIEF_LINES, TOOL_SECONDS, TOOL_DIRS, REGISTRY_TAIL, REGISTRY_SHOWN = 40, 6.0, 80, 1 << 16, 8


def roadmap_rows(tool, folder):
    """[(name, is_directory, status)] from `dirtree-rdm ls <folder>`: the status is the table's last column without its symbol, lower case. Raises OSError, ValueError or subprocess errors."""
    import re
    import subprocess
    done = subprocess.run(["bash", tool, "ls", folder], capture_output=True, timeout=TOOL_SECONDS, stdin=subprocess.DEVNULL)
    if done.returncode:
        raise ValueError("dirtree-rdm exited %d" % done.returncode)
    rows = []
    for line in done.stdout.decode("utf-8", "replace").splitlines()[2:]:
        cells = re.split(r"\s{2,}", line.strip())
        if len(cells) >= 3:
            rows.append((cells[0], "Directory" in cells[1], " ".join(cells[-1].split()[1:]).lower() or cells[-1].lower()))
    return rows


def roadmap_tool():
    """The path of the vendored roadmap tool, from the plugin root (the folder above this script's)."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), *ROADMAP_TOOL)


def roadmap_status(root, marker):
    """{campaign: {"counts": {status: n}, "open": [relative paths of the leaves in progress], "note": None or why it is partial}} for every folder under `marker`, walking each by `dirtree-rdm ls`; (that, None), or (None, why) when the tool cannot run."""
    import time
    tool = roadmap_tool()
    if not os.path.isfile(tool):
        return None, "the roadmap tool is not in this plugin"
    base, out, seen, stop = os.path.join(root, marker), {}, 0, time.time() + 2 * TOOL_SECONDS
    try:
        campaigns = sorted(n for n in os.listdir(base) if os.path.isfile(os.path.join(base, n, "README.md")) and n[0] not in "._")
    except OSError as e:
        return None, "%s cannot be read (%s)" % (marker, e.strerror or e)
    for camp in campaigns:
        info = out[camp] = {"counts": {}, "open": [], "note": None}
        queue = [""]
        while queue:
            rel = queue.pop(0)
            seen += 1
            if seen > TOOL_DIRS or time.time() > stop:
                info["note"] = "partial: the walk stopped at its limit"
                break
            try:
                rows = roadmap_rows(tool, os.path.join(base, camp, rel))
            except Exception as e:
                if seen == 1 and camp == campaigns[0]:   # the very first call fails: the tool does not run here
                    return None, "the roadmap tool failed: %s" % (str(e) or type(e).__name__)[:80]
                info["note"] = "partial: the tool failed under %s" % (rel or ".")
                continue
            for name, is_dir, status in rows:
                if is_dir:
                    queue.append(os.path.join(rel, name.rstrip("/")))
                else:
                    info["counts"][status] = info["counts"].get(status, 0) + 1
                    if status == "in progress":
                        info["open"].append("/".join(x for x in (marker, camp, rel.replace(os.sep, "/"), name) if x))
    return out, None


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
    out = []
    for raw in data.split(b"\n")[1 if size > REGISTRY_TAIL else 0:]:
        try:
            rec = json.loads(raw.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(rec, dict) and isinstance(rec.get("id"), str):
            out.append(rec)
    return out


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


def software_brief(root):
    """The software lab's brief, at most BRIEF_LINES lines: the status of each roadmap campaign (leaves by status, the ones in progress), the open reviews (registered agents of a role whose name has `review` in it, with no verdict in their hand-back), and the last registered agents. A roadmap tool that cannot run is one line."""
    profile = handback.hook_profile()
    status, why = roadmap_status(root, profile["marker"])
    out = ["# Software brief (resumed session)", ""]
    note = latest_note(root, profile["store"])
    if note:
        out.append("Latest hand-off note: %s" % note)
    out += ["Decisions are recorded in the roadmap's READMEs (deviations and amendments)%s." % (" and in the latest hand-off note" if note else ""), "", "## Roadmap"]
    if status is None:
        out.append("status unavailable: %s" % why)
    for camp, info in (status or {}).items():
        counts = ", ".join("%d %s" % (n, k) for k, n in sorted(info["counts"].items())) or "no leaves"
        out.append("- %s: %s%s" % (camp, counts, " (%s)" % info["note"] if info["note"] else ""))
        for path in info["open"][:6]:
            out.append("  in progress: %s" % path)
        if len(info["open"]) > 6:
            out.append("  ... and %d more in progress" % (len(info["open"]) - 6))
    if status is not None and not status:
        out.append("no campaign under `%s`" % profile["marker"])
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


FAKE_TOOL = r"""#!/usr/bin/env bash
# a stand-in for dirtree-rdm.sh ls <dir>: a leaf's status is the word after `status:` in its file
[ "$1" = ls ] || exit 2
printf 'Node   Type   Status\n----------\n'
for f in "$2"/*; do
  n=$(basename "$f")
  if [ -d "$f" ]; then printf '%-20s  %-16s  %s\n' "$n/" "d Directory" "o Planned"
  else s=$(sed -n 's/^status: *//p' "$f" | head -1); printf '%-20s  %-16s  %s\n' "$n" "f Leaf Task" "o ${s:-planned}"; fi
done
"""


def selftest_software():
    """The software provider on a temporary project: the roadmap table of each campaign, the open reviews, the registry tail, the caps and the degraded notes."""
    import shutil
    import tempfile
    store = handback.pin_selftest_profile()   # the research fixture: only its marker and store folder names are used here
    marker = handback.hook_profile()["marker"]
    keep = roadmap_tool
    bash = shutil.which("bash")

    def put(path, text, binary=False):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb" if binary else "w", **({} if binary else dict(encoding="utf-8", newline="\n"))) as fh:
            fh.write(text)

    def section(aid, name, kind, text):
        body = text.encode("utf-8")
        return ("## hand-back 1 | 2026-12-17T10:00:00+00:00 | agent_id=%s type=%s event=SubagentStop status=delivered bytes=%d sha256=%s\n%s\n\n" % (aid, kind, len(body), "0" * 12, handback.FRAME)).encode("utf-8") + body + b"\n"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tool = os.path.join(tmp, "fake-rdm.sh")
            put(tool, FAKE_TOOL)
            lab = os.path.join(tmp, "lab")
            camp = os.path.join(lab, marker, "camp")
            for rel, status in (("a.md", "done"), ("next/b.md", "in progress"), ("next/c.md", "planned"), ("next/next/d.md", "in progress"), ("next/next/e.md", "done")):
                put(os.path.join(camp, rel), "# leaf\nstatus: %s\n" % status)
            put(os.path.join(lab, marker, "done_camp", "x.md"), "status: done\n")
            for name in ("camp", "done_camp", ".hidden"):
                put(os.path.join(lab, marker, name, "README.md"), "# campaign\n")
            reg = [dict(id="a1", name="implementer-1", role="implementer", leaf=marker + "/camp/next/b.md", ts="2026-12-17T10:00:00+09:00"),
                   dict(id="a2", name="reviewer-1", role="reviewer", leaf=marker + "/camp/a.md", ts="2026-12-17T10:01:00+09:00"),
                   dict(id="a3", name="reviewer-2", role="reviewer", leaf=None, ts="2026-12-17T10:02:00+09:00"),
                   dict(id="a4", name="reviewer-3", role="reviewer", leaf=None, ts="2026-12-17T10:03:00+09:00")]
            put(os.path.join(lab, store, "agents.jsonl"), "\n".join(json.dumps(r) for r in reg) + "\nnot json\n")
            put(os.path.join(lab, store, "handbacks", "reviewer-1.md"), section("a2", "reviewer-1", "x:reviewer", "looked at it.\n\nverdict: ACCEPT\n"), True)
            put(os.path.join(lab, store, "handbacks", "reviewer-2.md"), section("a3", "reviewer-2", "x:reviewer", "I looked at it and it seems fine.\n"), True)
            os.chdir(tmp)
            if bash:
                globals()["roadmap_tool"] = lambda: tool
                out = software_brief(lab)
                lines = out.split("\n")
                assert "- camp: 2 done, 2 in progress, 2 planned" in out and "- done_camp: 1 done, 1 planned" in out and ".hidden" not in out and "handbacks" not in out, out
                assert "  in progress: %s/camp/next/b.md" % marker in out and "  in progress: %s/camp/next/next/d.md" % marker in out, out
                assert "## Open reviews (2)" in out and "- reviewer-2 (a3)" in out and "- reviewer-3 (a4)" in out and "reviewer-1 (a2)" not in out, out
                assert "## Agents (last 4 of 4" in out and "- implementer-1 [implementer] %s/camp/next/b.md 2026-12-17T10:00:00+09:00" % marker in out, out
                assert len(lines) <= BRIEF_LINES and out.index("## Roadmap") < out.index("## Open reviews") < out.index("## Agents"), out
                assert "Latest hand-off note" not in out and "Decisions are recorded in the roadmap's READMEs (deviations and amendments)." in out, out
                for n in ("20261217T090000Z.md", "20261217T090000Z-2.md", "20261217T085959Z-9.md", "notes.md", "99999999T999999Z.txt"):   # the newest is the second note of one second; names off the pattern do not count
                    put(os.path.join(lab, store, "handoffs", n), "# note\n")
                out = software_brief(lab)
                assert "Latest hand-off note: %s/handoffs/20261217T090000Z-2.md" % store in out and "and in the latest hand-off note." in out and len(out.split("\n")) <= BRIEF_LINES, out
                for k in range(60):   # a long registry and many in-progress leaves: capped
                    reg.append(dict(id="n%d" % k, name="scout-%d" % k, role="scout", leaf="x" * 400, ts="t"))
                    put(os.path.join(camp, "many", "m%d.md" % k), "status: in progress\n")
                put(os.path.join(lab, store, "agents.jsonl"), "\n".join(json.dumps(r) for r in reg) + "\n")
                big = software_brief(lab)
                assert len(big.split("\n")) <= BRIEF_LINES and max(len(x) for x in big.split("\n")) <= 200 and "... and 56 more in progress" in big and "(last 8 of 64" in big, big
                with open(tool, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write("#!/usr/bin/env bash\nexit 3\n")
                assert "status unavailable: the roadmap tool failed" in software_brief(lab), "a failing tool is one line"
                lab2 = os.path.join(tmp, "lab2")   # the registry's first line is an open reviewer, then 84 KB of implementers: the tail read must not say "none"
                put(os.path.join(lab2, marker, "camp", "README.md"), "# campaign\n")
                rows = [dict(id="early", name="reviewer-early", role="reviewer", leaf=None, ts="t")] + [dict(id="i%d" % k, name="implementer-%d" % k, role="implementer", leaf=None, ts="t") for k in range(1000)]
                put(os.path.join(lab2, store, "agents.jsonl"), "\n".join(json.dumps(r) for r in rows) + "\n")
                assert registry_partial(lab2, store) is not None and registry_partial(lab, store) is None
                out = software_brief(lab2)
                assert "## Open reviews (0 in the part read)" in out and "! registry read partially (last 64 KB of " in out and "open reviews may be missing" in out and "reviewer-early" not in out, out
            globals()["roadmap_tool"] = lambda: os.path.join(tmp, "missing.sh")
            out = software_brief(lab)
            assert "status unavailable: the roadmap tool is not in this plugin" in out and "## Agents" in out, out
            out = software_brief(os.path.join(tmp, "empty"))
            assert "status unavailable" in out and "none registered" in out and "## Open reviews (0)" in out, out
    finally:
        globals()["roadmap_tool"] = keep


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
