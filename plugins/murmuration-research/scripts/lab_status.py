#!/usr/bin/env python3
"""Report the state of a lab project: open puzzles, the current label of each claim, and spend.

Changes no file of the project's. Python standard library only.

    lab_status.py [--project DIR]   print the report for DIR (default: the project directory)
    lab_status.py --spend [--project DIR]   print only the spend section (DIR needs no `__statera__/`)
    lab_status.py --selftest        check the reports on a temporary project

The project directory is CLAUDE_PROJECT_DIR, else the current directory.

What it reads
    Markdown files are read without their HTML comments (`<!-- ... -->`).

    __scrupuli__/wave-NN-<name>.md   puzzles: `## S-wNN-<name>-<n>` headings (characters a-z 0-9 -).
                           Puzzles are kept per (file, id); duplicate ids and headings that are
                           not puzzle ids produce a warning line, never silence.
    __statera__/wave-NN.md wave notes; a note is closed when it has a `closed: YYYY-MM-DD` line.
                           A puzzle is disposed when a closed note has its id followed by a cell or
                           text starting `followed:` or `parked:`. (If the note has a heading
                           containing "disposition", only the lines under it count.)
    __pondus__/<id>.md     claims: a head (`# <id>: <statement>`, `label:`, optional `supersedes:`),
                           then one section per verifier, from `## verdict: <name>` to the next such
                           heading, whose last `verdict:` line counts when it is exactly a verdict
                           (case, bold and a trailing period tolerated; extra text warns). A verifier that
                           revises in place adds a new `verdict:` line and a `changed_by:` line below
                           the earlier one; with no `changed_by:` the script warns.
                           A PI decision is a section `## decision: research-pi` with one `decision:` line
                           (`stands at <LABEL>`, `restated at <LABEL>`, `withdrawn`, `superseded by <id>`), a `ref:`
                           line (`__statera__/wave-NN.md:LINE`, a wave note that names the claim) and, for `restated at`,
                           a `statement:` line. It runs to the next level-2 heading. It sets the state shown
                           (`<LABEL> (PI decided)`) unless it would give a label no verifier's evidence carries or is
                           malformed: then it warns and changes nothing. A verdict section written after it is read afresh.
                           A claim without such a section is read exactly as before.
    spend                  asked of `murmuration usage` (the binary) for the project directory and the
                           other git worktrees of its repository (needs `git`; without it only the
                           project directory). The binary reads Claude Code's transcripts, prices them
                           and keeps what it read in `__statera__/.harness/`; nothing is written where
                           there is no `__statera__/`. This script only lays its answer out.

Claim states shown: `unverified <LABEL>`, `cited (not verified)`, `<LABEL>`, `<LABEL> (gap)`, `below <LABEL>: restate`,
`<LABEL> (may restate higher)`, `withdrawn`, `escalated: PI decides`, `disputed: PI decides`,
`superseded by <id>`; after a PI decision section `<LABEL> (PI decided)`, `<LABEL> (PI decided: restated, not re-verified)`,
`withdrawn (PI decided)`, `superseded by <id> (PI decided)`. Lines starting with `!` are warnings about files the script could not
read as specified.
"""
import contextlib
import glob
import io
import json
import os
import re
import subprocess
import sys
import tempfile

# A puzzle id is `S-wNN-<agent name>-<n>`; agent names use a-z, 0-9 and "-".
PUZZLE_ID = r"S-w\d+-[a-z0-9]+(?:-[a-z0-9]+)*-\d+"
PUZZLE_RE = re.compile(PUZZLE_ID)
PUZZLE_HEADING_RE = re.compile(r"^(%s)(?:\s|:|$)" % PUZZLE_ID)
PUZZLE_CLUSTER_RE = re.compile(r"%s(?:[\s,;|/&]*(?:and\s+)?%s)*" % (PUZZLE_ID, PUZZLE_ID))
CLOSED_RE = re.compile(r"^\s*closed:\s*\d{4}-\d{2}-\d{2}", re.M | re.I)
DISPOSITION_RE = re.compile(r"^[\s|:\-–—*)(\]]*(?:followed|parked)\s*:", re.I)
WAVE_RE = re.compile(r"wave-(\d+)\.md$")

# Verdict -> family. SUPPORTED/SOUND keep the label, SOUND WITH GAP keeps it marked gap,
# OVERSTATED/LABEL TOO STRONG need a lower label, LABEL TOO WEAK allows a higher one,
# UNSUPPORTED/WRONG withdraw the claim, ESCALATE leaves the claim with the PI.
VERDICTS = {
    "SUPPORTED": "accept",
    "SOUND": "accept",
    "SOUND WITH GAP": "gap",
    "OVERSTATED": "lower",
    "LABEL TOO STRONG": "lower",
    "LABEL TOO WEAK": "higher",
    "UNSUPPORTED": "withdraw",
    "WRONG": "withdraw",
    "ESCALATE": "escalate",
}
LABELS = ["THEOREM", "CHECKED", "MEASURED", "ESTIMATE", "CONJECTURE", "CITED"]
# What each kind of verifier may say; the kind is recognised by its name (`reproducer-w03-2`).
ROLE_VERDICTS = {
    "reproducer": ["SUPPORTED", "OVERSTATED", "UNSUPPORTED", "ESCALATE"],
    "proof-adversary": ["SOUND", "SOUND WITH GAP", "WRONG", "LABEL TOO STRONG", "LABEL TOO WEAK", "ESCALATE"],
}

# The state shown is decided by the weakest standing verdict; any escalation comes first because
# it needs a person whatever the other verifiers said.
WEAKNESS = ["escalate", "withdraw", "lower", "gap", "accept", "higher"]
# Two standing verdicts disagree when one stands behind the claim (accept, gap, higher) and
# another rejects it (lower, withdraw).
STANCE = {"accept": "stands", "gap": "stands", "higher": "stands", "lower": "rejects", "withdraw": "rejects"}


def project_root():
    return os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()


def natural(path):
    """Sort key putting w01-c2 before w01-c10."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", path)]


def shown_path(path, root):
    """`path` relative to `root` with `/` between its parts, as the reports print it on every OS (Windows' relpath gives `\\`)."""
    return os.path.relpath(path, root).replace(os.sep, "/")


COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


def strip_comments(text):
    """Remove HTML comments (`<!-- ... -->`, also across lines), keeping the line count."""
    return COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def read(path):
    """The file's text; markdown files come back without their HTML comments, which are not content."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    return strip_comments(text) if path.endswith(".md") else text


# ---------------------------------------------------------------- waves and puzzles

def wave_notes(root):
    """[(number, path, text, closed)] for each `__statera__/wave-NN.md`, in order."""
    notes = []
    for path in glob.glob(os.path.join(root, "__statera__", "wave-*.md")):
        match = WAVE_RE.search(path)
        if match:
            text = read(path)
            notes.append((int(match.group(1)), path, text, bool(CLOSED_RE.search(text))))
    return sorted(notes)


def current_wave(root):
    """(number, path, text) of the highest wave note without a `closed:` date, else the latest; or None."""
    notes = wave_notes(root)
    if not notes:
        return None
    open_notes = [n for n in notes if not n[3]]
    number, path, text, _ = (open_notes or notes)[-1]
    return number, path, text


def disposed_puzzles(root):
    """Ids a closed wave note disposes of: the id's cell or line continues with `followed:` or `parked:`."""
    disposed = set()
    for _, _, text, closed in wave_notes(root):
        if not closed:
            continue
        lines = text.splitlines()
        start = next((i for i, l in enumerate(lines) if re.match(r"#{1,6}\s.*disposition", l, re.I)), None)
        if start is not None:
            section = []
            for line in lines[start + 1:]:
                if re.match(r"#{1,6}\s", line):
                    break
                section.append(line)
            lines = section
        for line in lines:
            for cluster in PUZZLE_CLUSTER_RE.finditer(line):
                if DISPOSITION_RE.match(line[cluster.end():]):
                    disposed.update(PUZZLE_RE.findall(cluster.group(0)))
    return disposed


def scan_puzzles(root):
    """Read `__scrupuli__/*.md`. Returns (puzzles, warnings).

    Each puzzle is {id, file, text}, one per `## S-wNN-<name>-<n>` heading; puzzles are identified
    by (file, id) and none is dropped. Warnings name duplicate ids and level-2 headings that are
    not puzzle ids.
    """
    puzzles, warnings = [], []
    seen = {}  # id -> first file
    pairs = set()
    for path in sorted(glob.glob(os.path.join(root, "__scrupuli__", "*.md")), key=natural):
        rel = shown_path(path, root)
        current = None
        text = read(path)
        before = len(puzzles)
        for line in text.splitlines():
            other = re.match(r"^(#(?!#)|#{3,6})\s+(.*?)\s*$", line)
            if other and PUZZLE_RE.search(other.group(2)):
                warnings.append("%s: '%s' is a level-%d heading, so the puzzle under it is not tracked; "
                                "a puzzle starts with a level-2 heading `## S-wNN-<agent name>-<n>`"
                                % (rel, line.strip(), len(other.group(1))))
            level2 = re.match(r"^##(?!#)\s+(.*?)\s*$", line)
            if level2:
                heading = re.sub(r"[*`]", "", level2.group(1)).strip()
                match = PUZZLE_HEADING_RE.match(heading)
                if not match and heading.lower() == "symbols":
                    current = None  # new notation proposed to the PI; not a puzzle
                    continue
                if not match:
                    current = None
                    warnings.append("%s: heading '## %s' is not a puzzle id (form S-wNN-<agent name>-<n>, "
                                    "characters a-z 0-9 -); the puzzle under it is not tracked" % (rel, heading))
                    continue
                pid = match.group(1)
                if (rel, pid) in pairs:
                    warnings.append("%s: duplicate puzzle id %s in the same file" % (rel, pid))
                elif pid in seen:
                    warnings.append("%s: puzzle id %s is also raised in %s" % (rel, pid, seen[pid]))
                pairs.add((rel, pid))
                seen.setdefault(pid, rel)
                current = {"id": pid, "file": rel, "lines": []}
                puzzles.append(current)
            elif current is not None:
                current["lines"].append(line)
        if text.strip() and len(puzzles) == before and not any(w.startswith(rel + ":") for w in warnings):
            warnings.append("%s: has text but no `## S-wNN-<agent name>-<n>` heading, so no puzzle in it is "
                            "tracked" % rel)
    for p in puzzles:
        body = [l.strip() for l in p.pop("lines") if l.strip() and not l.strip().lower().startswith("refs:")]
        p["text"] = " ".join(body)
    return puzzles, warnings


def raised_puzzles(root):
    return scan_puzzles(root)[0]


def open_puzzles(root):
    """Puzzles raised in `__scrupuli__/` that no closed wave note has disposed of."""
    disposed = disposed_puzzles(root)
    return [p for p in raised_puzzles(root) if p["id"] not in disposed]


def puzzle_warnings(root):
    """Problems with puzzle ids, plus dispositions naming a puzzle no file raises."""
    puzzles, warnings = scan_puzzles(root)
    raised = {p["id"] for p in puzzles}
    for pid in sorted(disposed_puzzles(root) - raised):
        warnings.append("a closed wave note disposes of %s, which no file in __scrupuli__/ raises" % pid)
    return warnings


def report_puzzles(root):
    puzzles = open_puzzles(root)
    warnings = puzzle_warnings(root)
    out = ["## Open puzzles (%d)" % len(puzzles)]
    if not puzzles:
        if warnings:
            out.append("none among the puzzles that could be read: see the warnings below")
        elif raised_puzzles(root):
            out.append("none: every raised puzzle has a disposition in a closed wave note")
        else:
            out.append("none raised: `__scrupuli__/` holds no puzzles")
    for p in puzzles:
        text = p["text"] if len(p["text"]) <= 160 else p["text"][:157] + "..."
        out.append("- %s (%s) %s" % (p["id"], p["file"], text))
    out += ["! " + w for w in warnings]
    return out


# ---------------------------------------------------------------- claims

def field_re(name):
    """A `name: value` line, tolerating a list bullet, bold around the name or colon, and case."""
    return re.compile(r"^\s*(?:[-*>]\s+)?(?:\*\*|__)?%s\s*(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.*)$" % name, re.I)


LABEL_RE, SUPERSEDES_RE, VERDICT_RE = field_re("label"), field_re("supersedes"), field_re("verdict")
CHANGED_BY_RE = field_re("changed_by")
VERDICT_HEADING_RE = re.compile(r"^##(?!#)\s+(?:\*\*|__)?verdict\s*(?:\*\*|__)?\s*:\s*(.*?)\s*$", re.I)
TITLE_RE = re.compile(r"^#(?!#)\s+(\S+?)\s*:\s*(.*?)\s*$")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
DECISION_HEADING_RE = re.compile(r"^##(?!#)\s+(?:\*\*|__)?decision\s*(?:\*\*|__)?\s*:\s*(.*?)\s*$", re.I)
DECISION_RE, STATEMENT_RE = field_re("decision"), field_re("statement")
# `ref:` is read raw: field_re would eat the leading `__` of `__statera__/...` as bold markup.
REF_RE = re.compile(r"^\s*(?:[-*>]\s+)?(?:\*\*)?ref\s*(?:\*\*)?\s*:\s*(.*)$", re.I)
# The labels a PI decision may name, strongest first (CITED claims are not verified, so nothing is decided on them).
STRENGTH = ["THEOREM", "CHECKED", "MEASURED", "ESTIMATE", "CONJECTURE"]
DECISION_WRITER = "research-pi"
DECISION_OUTCOMES = (  # (kind, pattern); the text is matched whole, case and a trailing period ignored
    ("stands", re.compile(r"stands at (%s)" % "|".join(STRENGTH), re.I)),
    ("restated", re.compile(r"restated at (%s)" % "|".join(STRENGTH), re.I)),
    ("withdrawn", re.compile(r"withdrawn", re.I)),
    ("superseded", re.compile(r"superseded by (w\d+-c\d+)", re.I)),
)
WAVE_REF_RE = re.compile(r"((?:[\w.\-]+/)*wave-\d+\.md)(?::(\d+))?")


def clean_value(value):
    return value.strip().strip("*_`").strip().rstrip(".;,").strip()


def parse_claim(text):
    """Split a claim file (a fenced block counts as text, so a heading inside one starts no section) into {id, statement, label, supersedes, sections, decisions}.

    The head is everything before the first level-2 heading. A verifier section starts at a
    `## verdict: <name>` heading and runs to the next one: sections is [(name, [lines])].
    A decision section starts at a `## decision: <name>` heading and runs to the next level-2 heading
    of any kind: decisions is [{name, lines, after}], `after` being the number of verifier sections
    above it, so a verdict section with an index >= `after` was written after the decision.
    """
    out = {"id": "", "statement": "", "label": "", "supersedes": "", "sections": [], "decisions": []}
    in_head, section, decision, fence = True, None, None, None
    for line in text.splitlines():
        opened = FENCE_RE.match(line)  # a fenced block is text: a heading inside it cuts nothing
        toggled = False
        if opened and fence is None:
            fence, toggled = opened.group(1)[0], True
        elif opened and opened.group(1)[0] == fence:
            fence, toggled = None, True
        literal = fence is not None or toggled
        heading = None if literal else VERDICT_HEADING_RE.match(line)
        decided = None if literal else DECISION_HEADING_RE.match(line)
        if heading:
            in_head, decision = False, None
            section = (re.sub(r"[*_`]", "", heading.group(1)).strip() or "verifier", [])
            out["sections"].append(section)
        elif decided:
            in_head, section = False, None
            decision = {"name": re.sub(r"[*_`]", "", decided.group(1)).strip(), "lines": [],
                        "after": len(out["sections"])}
            out["decisions"].append(decision)
        elif not literal and re.match(r"^##(?!#)\s", line):
            in_head = False
            if decision is not None:
                decision = None  # any other level-2 heading ends a decision section
            elif section is not None:
                section[1].append(line)
        elif decision is not None:
            decision["lines"].append(line)
        elif section is not None:
            section[1].append(line)
        elif in_head:
            title = TITLE_RE.match(line)
            if title and not out["id"]:
                out["id"], out["statement"] = title.group(1), title.group(2)
                continue
            for key, rx in (("label", LABEL_RE), ("supersedes", SUPERSEDES_RE)):
                match = rx.match(line)
                if match and not out[key]:
                    out[key] = clean_value(match.group(1))
    return out


def normalise_verdict(raw):
    """Match `raw` exactly against the verdict vocabulary: (verdict, extra).

    Case, bold, backticks, a trailing period and runs of spaces are ignored. `verdict` is the
    vocabulary entry when the text is exactly that phrase, else None. `extra` is the text found
    after a vocabulary phrase (longest phrase first), or None: "SOUND with a gap" gives
    (None, "with a gap"), because it is not the verdict SOUND.
    """
    upper = re.sub(r"[\s_]+", " ", clean_value(raw).upper())
    if upper in VERDICTS:
        return upper, None
    for name in sorted(VERDICTS, key=len, reverse=True):
        if upper.startswith(name) and not upper[len(name):len(name) + 1].isalnum():
            return None, clean_value(raw)[len(name):].strip(" :-\u2013\u2014,;(") or clean_value(raw)
    return None, None


def claim_state(label, standing):
    """The state shown for a claim at `label` with these standing verdicts ({verifier: verdict})."""
    if not standing:
        if label.split()[0].upper() == "CITED":
            return "cited (not verified)"
        return "unverified %s" % label
    families = [VERDICTS[v] for v in standing.values()]
    if "escalate" in families:
        return "escalated: PI decides"  # whatever the other verifiers said
    if len({STANCE[f] for f in families if f in STANCE}) > 1:
        return "disputed: PI decides"
    weakest = next(f for f in WEAKNESS if f in families)
    return {
        "escalate": "escalated: PI decides",
        "withdraw": "withdrawn",
        "lower": "below %s: restate" % label,
        "gap": "%s (gap)" % label,
        "accept": label,
        "higher": "%s (may restate higher)" % label,
    }[weakest]


def head_strength(label):
    """Position of the label's first word on the STRENGTH line (0 is the strongest), or None."""
    match = re.match(r"[*`_]*([A-Za-z]+)", label or "")
    word = match.group(1).upper() if match else ""
    return STRENGTH.index(word) if word in STRENGTH else None


def latest(entries, start=0, stop=None):
    """{verifier: verdict} from the entries (index, name, verdict) with start <= index < stop; the latest wins."""
    return {name: verdict for i, name, verdict in entries if i >= start and (stop is None or i < stop)}


def names_claim(line, cid):
    """True when the line holds the claim id as a whole token (`w01-c1` is not in `w01-c10` or `xw01-c1`)."""
    return re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(cid), line) is not None


def check_ref(ref, cid, root):
    """(ok, notes) for a decision's `ref:` line: a wave note, and a line number that names the claim.

    ok is False when the ref cannot be read as `<path>/wave-NN.md[:LINE]`, or (with a root) the file is missing,
    the line is past the end of the file, or the file never names the claim. A line that does not name the claim
    is a note only, because line numbers drift when a wave note is edited.
    """
    match = WAVE_REF_RE.search(ref or "")
    if not match:
        return False, ["`ref:` '%s' is not a wave note path such as __statera__/wave-04.md:223" % clean_value(ref or "")]
    if root is None:
        return True, []
    path = os.path.join(root, match.group(1))
    if not os.path.isfile(path):
        return False, ["`ref:` %s is not a file under the project" % match.group(1)]
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    if not any(names_claim(l, cid) for l in lines):
        return False, ["`ref:` %s never names %s" % (match.group(1), cid)]
    if match.group(2):
        n = int(match.group(2))
        if not 1 <= n <= len(lines):
            return False, ["`ref:` line %d is past the end of %s (%d lines)" % (n, match.group(1), len(lines))]
        if not names_claim(lines[n - 1], cid):
            return True, ["`ref:` %s:%d does not name %s (line numbers drift when a wave note is edited)"
                          % (match.group(1), n, cid)]
    return True, []


def read_decision(dec, label, entries, cid, root):
    """Read one decision section: (decision or None, warnings). A decision that is None is not applied.

    The writer must be `research-pi`; there is one `decision:` line naming an outcome (`stands at <LABEL>`,
    `restated at <LABEL>`, `withdrawn`, `superseded by <id>`) and a `ref:` line pointing into a wave note;
    `restated at` also needs a `statement:` line with the wording decided. The cap: the PI cannot give a claim
    a label that no verifier's evidence carries. Judged on the verdicts standing above the decision:
      - with none of ESCALATE, OVERSTATED, LABEL TOO STRONG above it (no verdict asks for a decision), or with
        UNSUPPORTED or WRONG above it (the evidence carries nothing), only `withdrawn` or `superseded by` is applied;
      - with OVERSTATED or LABEL TOO STRONG, either form must be strictly below the author's label (the
        verifier says that label is too strong, as the state `below <LABEL>: restate` says);
      - with an ESCALATE and no OVERSTATED, LABEL TOO STRONG or UNSUPPORTED, WRONG, either form may be at most the
        author's label.
    A label stronger than the author's is never applied. Nothing is shown as a bare label: the state keeps
    `(PI decided ...)` until a verifier writes a later verdict, which is then read afresh.
    """
    where = "decision section '%s'" % dec["name"]
    if dec["name"].lower() != DECISION_WRITER:
        return None, ["%s is not by %s; not counted (only the PI writes a decision)" % (where, DECISION_WRITER)]
    lines = dec["lines"]
    found = [m.group(1) for m in map(DECISION_RE.match, lines) if m]
    if len(found) != 1:
        return None, ["%s has %d `decision:` lines (one is needed); not counted" % (where, len(found))]
    text = clean_value(found[0])
    kind, arg = None, None
    for name, rx in DECISION_OUTCOMES:
        m = rx.fullmatch(text)
        if m:
            kind = name
            arg = m.group(1).upper() if name in ("stands", "restated") else m.group(1).lower() if m.groups() else None
    if kind is None:
        return None, ["%s: '%s' is not an outcome (stands at <LABEL>, restated at <LABEL>, withdrawn, "
                      "superseded by <id>); not counted" % (where, text)]
    refs = [m.group(1) for m in map(REF_RE.match, lines) if m]
    if not refs:
        return None, ["%s has no `ref:` line (the wave note line that records the decision); not counted" % where]
    ok, notes = check_ref(refs[-1], cid, root)
    ref = WAVE_REF_RE.search(refs[-1])
    warnings = ["%s: %s" % (where, n) for n in notes]
    if not ok:
        return None, warnings + ["%s not counted" % where]
    statements = [clean_value(m.group(1)) for m in map(STATEMENT_RE.match, lines) if m]
    if kind == "superseded":
        if arg == cid:
            return None, warnings + ["%s: `%s` names the claim itself; not counted" % (where, text)]
        if root is not None and not os.path.isfile(os.path.join(root, "__pondus__", arg + ".md")):
            return None, warnings + ["%s: `%s` names no claim file (__pondus__/%s.md); not counted" % (where, text, arg)]
    if kind == "restated" and not any(statements):
        return None, warnings + ["%s: `restated at` needs a `statement:` line with the wording decided; not counted" % where]
    out = {"kind": kind, "label": arg if kind in ("stands", "restated") else None,
           "target": arg if kind == "superseded" else None, "ref": ref.group(0), "after": dec["after"],
           "text": text, "statement": statements[0] if statements else ""}
    if kind in ("stands", "restated"):
        families = {VERDICTS[v] for v in latest(entries, 0, dec["after"]).values()}
        head, said = head_strength(label), STRENGTH.index(arg)
        why = None
        if head is None:
            why = "the author's label '%s' is not on the line %s" % (label, " > ".join(STRENGTH))
        elif "withdraw" in families:
            why = "a verifier's evidence carries nothing (UNSUPPORTED or WRONG stands above it)"
        elif not families & {"escalate", "lower"}:
            why = "no verdict above it asks the PI to decide (ESCALATE, OVERSTATED, LABEL TOO STRONG)"
        elif said < head:
            why = "it raises the label from %s to %s, above what any verifier's evidence carries" % (label.split()[0], arg)
        elif "lower" in families and said == head:
            why = "a verifier says %s is too strong; the decision must name a label below it" % arg
        if why:
            return None, warnings + ["%s: `%s` not applied: %s" % (where, text, why)]
    return out, warnings


def decision_state(decision, label, live):
    """The state shown for a claim with an applied decision and the verdicts written after it ({verifier: verdict})."""
    kind = decision["kind"]
    if live:  # a later verdict counts, read afresh at the label the decision left
        return claim_state(decision["label"] or label, live)
    if kind == "stands":
        return "%s (PI decided)" % decision["label"]
    if kind == "restated":
        return "%s (PI decided: restated, not re-verified)" % decision["label"]
    if kind == "withdrawn":
        return "withdrawn (PI decided)"
    return "superseded by %s (PI decided)" % decision["target"]


def current_label(text, root=None):
    """The state of one claim, from the text of its `__pondus__/<id>.md` file (not counting supersession).

    Returns a dict: id, label (the author's), supersedes, current (one of: `unverified <LABEL>`,
    `<LABEL>`, `<LABEL> (gap)`, `below <LABEL>: restate`, `<LABEL> (may restate higher)`,
    `withdrawn`, `escalated: PI decides`, `disputed: PI decides`, or, after a PI decision section,
    `<LABEL> (PI decided)`, `<LABEL> (PI decided: restated, not re-verified)`, `withdrawn (PI decided)`,
    `superseded by <id> (PI decided)`), verdicts ({verifier: verdict}, each verifier's latest recognised
    one), decision (the decision applied, or None) and warnings (a list of strings). With `root` a
    decision's `ref:` is checked against the wave note under it; without, only its form is.
    """
    claim = parse_claim(text)
    label = claim["label"]
    warnings = []
    if not label:
        warnings.append("no `label:` line in the claim head")
        label = "(no label)"
    elif label.split()[0].upper().strip("*`") not in LABELS:
        warnings.append("label '%s' is not one of %s" % (label, ", ".join(LABELS)))
    standing, entries = {}, []
    for index, (name, lines) in enumerate(claim["sections"]):
        hits = [(i, m.group(1)) for i, m in enumerate(map(VERDICT_RE.match, lines)) if m]
        if not hits:
            warnings.append("verdict section '%s' has no `verdict:` line" % name)
            continue
        value = hits[-1][1]  # a verifier that revises in place has the last `verdict:` line stand
        if len(hits) > 1 and not any(CHANGED_BY_RE.match(l) for l in lines[hits[-2][0] + 1:]):
            warnings.append("verdict section '%s' has %d `verdict:` lines and no `changed_by:` line below the earlier one; "
                            "the last counts" % (name, len(hits)))
        verdict, extra = normalise_verdict(value)
        if verdict is None and extra is not None:
            warnings.append("verdict section '%s': '%s' has text after the verdict phrase, so it is not counted; "
                            "write only the verdict on the `verdict:` line and the explanation on `reason:`"
                            % (name, clean_value(value)))
            continue
        if verdict is None:
            warnings.append("verdict section '%s': '%s' is not a recognised verdict" % (name, clean_value(value)))
            continue
        for role, allowed in ROLE_VERDICTS.items():
            if role in name.lower() and verdict not in allowed:
                warnings.append("verdict section '%s': %s is not in the %s's vocabulary (%s); counted anyway"
                                % (name, verdict, role, ", ".join(allowed)))
        standing[name] = verdict  # a later section by the same verifier replaces an earlier one
        entries.append((index, name, verdict))
    state, applied = claim_state(label, standing), None
    cid = claim["id"]
    for dec in claim["decisions"]:  # the last decision that can be applied stands
        decision, notes = read_decision(dec, label, entries, cid, root)
        warnings += notes
        if decision:
            applied = decision
    if applied:
        live = latest(entries, applied["after"])
        state = decision_state(applied, label, live)
        if live and applied["kind"] in ("withdrawn", "superseded"):
            warnings.append("a verdict was written after the PI's `%s` decision; it is read afresh, so a later "
                            "decision is needed to close the claim again" % applied["text"])
    return {"id": claim["id"], "statement": claim["statement"], "label": label,
            "supersedes": claim["supersedes"], "verdicts": standing, "warnings": warnings,
            "decision": applied, "current": state}


def read_claims(root):
    claims = []
    for path in sorted(glob.glob(os.path.join(root, "__pondus__", "*.md")), key=natural):
        info = current_label(read(path), root)
        info["file"] = shown_path(path, root)
        info["id"] = info["id"] or os.path.splitext(os.path.basename(path))[0]
        claims.append(info)
    by_id = {c["id"]: c for c in claims}
    for c in claims:
        c["superseded_by"] = sorted(o["id"] for o in claims if o["supersedes"] == c["id"])
        if c["superseded_by"]:
            c["current"] = "superseded by %s" % ", ".join(c["superseded_by"])
        if c["supersedes"] and c["supersedes"] not in by_id:
            c["warnings"].append("supersedes %s, which is not a claim file" % c["supersedes"])
    return claims


def report_claims(root):
    claims = read_claims(root)
    disputed = [c for c in claims if c["current"].startswith("disputed")]
    warned = sum(len(c["warnings"]) for c in claims)
    out = ["## Claims (%d, %d disputed, %d warnings)" % (len(claims), len(disputed), warned)]
    if not claims:
        out.append("none: `__pondus__/` holds no claim files")
    for c in claims:
        line = "- %s  %s" % (c["id"], c["current"])
        if c["verdicts"] and not c["superseded_by"]:
            line += "  <- " + "; ".join("%s: %s" % kv for kv in sorted(c["verdicts"].items()))
        if c["decision"]:
            line += "  [PI decision: %s]" % c["decision"]["ref"]
        out.append(line)
        out += ["    ! " + w for w in c["warnings"]]
    return out


# ---------------------------------------------------------------- spend

def git_worktrees(root):
    """Paths of the git worktrees of root's repository, the main checkout first (needs git; else empty)."""
    try:
        out = subprocess.run(["git", "-C", root, "worktree", "list", "--porcelain"], capture_output=True,
                             text=True, timeout=10, encoding="utf-8").stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line[9:] for line in out.splitlines() if line.startswith("worktree ")]


def lab_roots(root, trees=None):
    """The lab's directory, its real path, and every git worktree of its repository (and their real paths); `trees` is `git_worktrees(root)` when the caller has it."""
    roots = [os.path.abspath(root), os.path.realpath(root)]
    for path in git_worktrees(root) if trees is None else trees:
        roots += [path, os.path.realpath(path)]
    return list(dict.fromkeys(roots))


def table(rows):
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = []
    for n, r in enumerate(rows):
        lines.append("  ".join(c.ljust(widths[i]) if i < 2 or not c[:1].isdigit() else c.rjust(widths[i])
                               for i, c in enumerate(r)).rstrip())
        if n == 0:
            lines.append("  ".join("-" * w for w in widths))
    return lines


def usd_text(usd, priced):
    """A cost as shown: `usd` is None where it is not wholly known, and `priced` is then the part that is. Unknown is never shown as 0."""
    if usd is not None:
        return "%.2f" % usd
    return "%.2f incomplete" % priced if priced else "unknown"


def sum_text(rows):
    """The cost of several rows of the answer together, marked when one of them has an unknown part."""
    priced = sum(r["usd_priced"] for r in rows)
    return usd_text(None if any(r["usd"] is None for r in rows) else priced, priced)


def report_spend(root):
    """The spend section: the sessions of the lab and its agents, as `murmuration usage` answers for them."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ledger   # here and not at the top: the resume brief imports this module and needs no spend
    trees = git_worktrees(root)   # one call: git is a slow start here
    lab = os.path.abspath(root)
    answer = ledger.query_usage(os.path.join(lab, "__statera__"), folders=lab_roots(root, trees))
    out = ["## Spend (USD: Claude Code's own figure for a session's final total, else the transcripts priced)"]
    if "unavailable" in answer:
        return out + ["unavailable, so nothing is counted: the program that counts usage is missing, older than these scripts or does not run on this "
                      "machine. Update the plugin; in a checkout of Murmuration, build it and set MURMURATION_EXE.", "! %s" % answer["unavailable"]]
    if not trees:
        out.append("! git is not available, or this folder is not in a git repository: only sessions started in this "
                   "folder or below it were counted")
    out += ["! " + p for p in answer["price_problems"]]
    if answer["skipped_files"]:
        out.append("! %d record file(s) of the store could not be read" % answer["skipped_files"])
    sessions, totals = answer["sessions"], answer["totals"]
    if not sessions:
        out.append("no transcripts found for %s (looked for sessions whose cwd is the lab or one of its git worktrees, "
                   "under %s)" % (lab, answer["projects_dir"]))
        return out

    here = os.path.realpath(root)
    main_checkout = os.path.realpath(trees[0]) if trees else None
    groups = {}
    tab = [("session", "start", "where", "basis", "agents", "input", "output", "cache read", "cache write", "USD", "USD from")]
    for s in sessions:
        base = os.path.realpath(s["folder"])
        where = "this checkout" if base == here else "main checkout" if base == main_checkout else "worktree " + os.path.basename(base)
        if os.path.normcase(s["cwd"]) != os.path.normcase(s["folder"]):
            where += ", sessions started below it"
        groups.setdefault(where, []).append(s)
        agents = "%d (%d unread)" % (s["agents"], s["agents_missing"]) if s["agents_missing"] else str(s["agents"])
        source = {"claude_code": "Claude Code", "prices": "prices"}.get(s["usd_source"], "-")
        tab.append((s["id"][:8], (s["start"] or "?")[:16].replace("T", " "), where, s["basis"], agents)
                   + tuple("{:,}".format(s["tokens"][k]) for k in ("input", "output", "cache_read", "cache_write"))
                   + (usd_text(s["usd"], s["usd_priced"]), source))

    count = lambda rows, key, value: sum(r[key] == value for r in rows)
    total = "TOTAL  USD %s" % usd_text(totals["usd"], totals["usd_priced"])
    total += "   (%d session%s: %d final, %d live)" % (len(sessions), "" if len(sessions) == 1 else "s",
                                                     count(sessions, "basis", "final"), count(sessions, "basis", "live"))
    out.append(total)
    out.append("tokens: " + ", ".join("{} {:,}".format(k.replace("_", " "), totals["tokens"][k]) for k in ("input", "output", "cache_read", "cache_write")))
    if totals["sessions_with_unknown_cost"]:
        out.append("The cost of %d session(s) is not wholly known: no price applies to some of their requests, or some cannot be read. "
                   "A session with no final total and no endpoint on record (one from before this version, for example) is priced only by a row "
                   "with `\"endpoint\": \"*\"` in `.murmuration/prices.json` or `~/.config/murmuration/prices.json`." % totals["sessions_with_unknown_cost"])
    if totals["unpriced_requests"]:
        out.append("Without a price: {:,} requests, {:,} tokens.".format(totals["unpriced_requests"], totals["unpriced_tokens"]))
    unread = sum(1 for s in sessions if s["agents_missing"])
    if unread:
        out.append("! %d session(s) have agents whose requests could not be read: a live count of theirs is incomplete" % unread)
    out.append("")
    where_tab = [("where", "sessions", "agents", "USD", "basis")]
    for where, rows in groups.items():
        where_tab.append((where, str(len(rows)), str(sum(r["agents"] for r in rows)), sum_text(rows),
                          "%d final, %d live" % (count(rows, "basis", "final"), count(rows, "basis", "live"))))
    out += table(where_tab)
    out.append("")
    out += table(tab)
    out.append("`final`: Claude Code's own record of the session's tokens. It can hold calls that no transcript has, which a live count does not cover, "
               "and a compaction after that record may be missing from it. It stands only while it covers the session's transcripts. `live`: counted from the transcripts; some output counts are estimates, "
               "so it can be above or below the real figure.")
    used = sorted({(p["source"], p["date"]) for s in sessions for p in s["prices"]})
    if used:
        out.append("Prices used: " + "; ".join("%s (%s)" % p for p in used))
    out.append("")

    ranked = sorted(answer["by_agent"], key=lambda a: (-a["usd_priced"], -a["tokens"]["output"]))
    out.append("By agent: a live count, also for final sessions, so it need not add up to the totals above.")
    tab = [("agent", "model", "requests", "USD", "output tokens")]
    for a in ranked[:12]:
        tab.append((a["agent"], re.sub(r"^claude-", "", a["model"]), str(a["requests"]), usd_text(a["usd"], a["usd_priced"]),
                    "{:,}".format(a["tokens"]["output"])))
    if len(ranked) > 12:
        rest = ranked[12:]
        tab.append(("(%d more)" % len(rest), "", str(sum(a["requests"] for a in rest)), sum_text(rest), ""))
    out += table(tab)
    if answer["copied_requests"]:
        out.append("{:,} copied request(s) (forked sessions, copied agent files) were counted once.".format(answer["copied_requests"]))
    out.append("Not counted: %s." % "; ".join(answer["not_counted"]))
    return out


# ---------------------------------------------------------------- report and selftest

def report(root):
    if not os.path.isdir(os.path.join(root, "__statera__")):
        return "No lab in %s: `__statera__/` is missing. Run `/lab <question>` to start one." % os.path.abspath(root)
    parts = [report_puzzles(root), report_claims(root), report_spend(root)]
    wave = current_wave(root)
    head = "# Lab status\n\nCurrent wave note: %s" % (shown_path(wave[1], root) if wave else "none")
    return head + "\n\n" + "\n\n".join("\n".join(p) for p in parts)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def selftest():
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "my.project_x")
        cfg = os.path.join(tmp, "config")
        os.environ["CLAUDE_CONFIG_DIR"] = cfg
        os.environ["HOME"] = os.environ["USERPROFILE"] = os.path.join(tmp, "home")   # no price file of the developer's
        os.environ.pop("CLAUDE_PROJECT_DIR", None)

        # Without a lab: say so.
        os.makedirs(root)
        assert "No lab" in report(root)

        # ---- Puzzles
        scrupuli = os.path.join(root, "__scrupuli__")
        _write(os.path.join(scrupuli, "wave-01-explorer-w01-a.md"),
               "## S-w01-explorer-w01-a-1\nthe 3-bit rows vanish\nrefs: data/a.csv:12\n\n"
               "## S-w01-explorer-w01-a-2\nfigure 2 has a kink\nrefs: figs/2.png\n\n"
               "## S-w01-explorer-w01-a-3\nrunning time drops at n=9\n\n"
               "## S-w01-explorer-w01-a-4\nfour\n\n"
               "## S-w01-explorer-w01-a-5\nfive\n")
        # A second explorer of the same wave has its own file and ids: both are listed.
        _write(os.path.join(scrupuli, "wave-01-explorer-w01-b.md"),
               "## S-w01-explorer-w01-b-1\nthe other explorer's puzzle\n\n"
               "## S-w01-explorer-w01-b-1\nsame id again, same file\n\n"
               "## Puzzle 1\nnot an id\n\n## S-w01-Explorer-1\nbad case\n\n## S-w01-author.v2-1\nbad character\n\n"
               "## S-w01-explorer-w01-a-3\nan id another file already raised\n")
        _write(os.path.join(scrupuli, "wave-02-author-w02-1.md"),
               "## S-w02-author-w02-1-1\nfactor of two between the tables\nrefs: t.md\n\n"
               "### S-w02-author-w02-1-2\na level-3 heading is body text, not a puzzle\n")
        _write(os.path.join(root, "__statera__", "wave-01.md"),
               "# Wave 01\n\nopened: 2026-01-02\n\n## Notes\n\nWe looked at S-w01-explorer-w01-a-3 again, not followed up.\n\n"
               "## Puzzle dispositions (at close)\n\n| Puzzle | Disposition |\n|:--|:--|\n"
               "| S-w01-explorer-w01-a-1 | followed: w02-c1 |\n"
               "| S-w01-explorer-w01-a-2 | parked: cosmetic |\n"
               "| S-w01-explorer-w01-a-3 | not followed |\n"
               "| S-w01-explorer-w01-a-4, S-w01-explorer-w01-a-5 | parked: duplicates of S-w01-explorer-w01-b-1 |\n"
               "| S-w09-nobody-1 | parked: typo |\n"
               "| S-wNN-<agent>-<n> | followed: <brief or claim id> |\n\nclosed: 2026-01-09\n")
        _write(os.path.join(root, "__statera__", "wave-02.md"),
               "# Wave 02\n\nopened: 2026-01-10\n\n## Puzzle dispositions (at close)\n\n"
               "| S-w02-author-w02-1-1 | followed: w03-c1 |\n")  # open note: does not count
        # The report names lab paths with `/` whatever the OS separator (Windows' relpath gives `__scrupuli__\...`).
        text = report(root)
        listed = [l for l in text.splitlines() if l.startswith("- S-")]
        assert len(listed) == 5 and all("(__scrupuli__/wave-0" in l and "\\" not in l for l in listed), listed
        assert "Current wave note: __statera__/wave-02.md\n" in text, text
        found = [(p["file"].split("/")[-1], p["id"]) for p in open_puzzles(root)]
        assert found == [
            ("wave-01-explorer-w01-a.md", "S-w01-explorer-w01-a-3"),
            ("wave-01-explorer-w01-b.md", "S-w01-explorer-w01-b-1"),
            ("wave-01-explorer-w01-b.md", "S-w01-explorer-w01-b-1"),
            ("wave-01-explorer-w01-b.md", "S-w01-explorer-w01-a-3"),
            ("wave-02-author-w02-1.md", "S-w02-author-w02-1-1"),
        ], found
        warnings = puzzle_warnings(root)
        joined = "\n".join(warnings)
        assert "duplicate puzzle id S-w01-explorer-w01-b-1 in the same file" in joined, joined
        assert "S-w01-explorer-w01-a-3 is also raised in __scrupuli__/wave-01-explorer-w01-a.md" in joined, joined
        for bad in ("## Puzzle 1", "## S-w01-Explorer-1", "## S-w01-author.v2-1"):
            assert "heading '%s' is not a puzzle id" % bad in joined, (bad, joined)
        assert "disposes of S-w09-nobody-1, which no file" in joined, joined
        assert "wave-02-author-w02-1.md: '### S-w02-author-w02-1-2' is a level-3 heading" in joined, joined
        assert len(warnings) == 7, warnings
        assert current_wave(root)[0] == 2
        _write(os.path.join(root, "__statera__", "wave-02.md"),
               "# Wave 02\n\nopened: 2026-01-10\n\n## Puzzle dispositions (at close)\n\n"
               "| S-w02-author-w02-1-1 | followed: w03-c1 |\n\nclosed: 2026-01-20\n")
        assert ("wave-02-author-w02-1.md", "S-w02-author-w02-1-1") not in \
            [(p["file"].split("/")[-1], p["id"]) for p in open_puzzles(root)]
        assert current_wave(root)[0] == 2  # all closed: the latest
        text = report(root)
        assert "## Open puzzles (4)" in text and "! " in text and "other explorer's puzzle" in text, text

        # HTML comments are not content: example rows in a comment dispose of nothing, and ids,
        # headings and closing dates inside one do not count.
        _write(os.path.join(scrupuli, "wave-03-explorer-w03-b.md"),
               "<!-- ## S-w03-explorer-w03-z-1\nnot a puzzle -->\n## S-w03-explorer-w03-b-1\nreal one\n")
        _write(os.path.join(scrupuli, "wave-03-only-a-comment.md"), "<!-- nothing here yet -->\n")
        _write(os.path.join(root, "__statera__", "wave-03.md"),
               "# Wave 03\n\nopened: 2026-02-01\n\n## Puzzle dispositions (at close)\n\n"
               "<!-- One row per puzzle, for example:\n| S-w03-explorer-w03-b-1 | followed: w04-c1 |\n"
               "closed: 2026-02-02\n-->\n\n| Puzzle | Disposition |\n|:--|:--|\n\nclosed: YYYY-MM-DD\n")
        ids = [p["id"] for p in open_puzzles(root)]
        assert "S-w03-explorer-w03-b-1" in ids and "S-w03-explorer-w03-z-1" not in ids, ids
        assert current_wave(root)[0] == 3, "a closing date inside a comment must not close the note"
        assert not any("wave-03" in w for w in puzzle_warnings(root)), puzzle_warnings(root)
        os.remove(os.path.join(root, "__statera__", "wave-03.md"))
        os.remove(os.path.join(scrupuli, "wave-03-explorer-w03-b.md"))
        os.remove(os.path.join(scrupuli, "wave-03-only-a-comment.md"))
        assert current_wave(root)[0] == 2

        # A puzzle file with no puzzle heading warns, and the report never claims "none" then.
        lonely = os.path.join(tmp, "lonely")
        os.makedirs(os.path.join(lonely, "__statera__"))
        assert "none raised" in report_puzzles(lonely)[1]
        _write(os.path.join(lonely, "__scrupuli__", "wave-01-explorer-w01-a.md"),
               "1. the rows vanish\n2. figure two has a kink\n\n### S-w01-explorer-w01-a-1\nnot level two\n"
               "# S-w01-explorer-w01-a-2\nnor level one\n")
        lines = report_puzzles(lonely)
        joined = "\n".join(lines)
        assert "none:" not in joined and "none among the puzzles that could be read" in joined, joined
        assert "'### S-w01-explorer-w01-a-1' is a level-3 heading" in joined, joined
        assert "'# S-w01-explorer-w01-a-2' is a level-1 heading" in joined, joined
        _write(os.path.join(lonely, "__scrupuli__", "wave-02-explorer-w02-a.md"), "just prose, no headings\n")
        assert "wave-02-explorer-w02-a.md: has text but no `## S-wNN" in "\n".join(report_puzzles(lonely))
        # A fully disposed lab with no warnings says so.
        _write(os.path.join(lonely, "__scrupuli__", "wave-01-explorer-w01-a.md"), "## S-w01-explorer-w01-a-1\nx\n")
        os.remove(os.path.join(lonely, "__scrupuli__", "wave-02-explorer-w02-a.md"))
        _write(os.path.join(lonely, "__statera__", "wave-01.md"),
               "## Puzzle dispositions\n| S-w01-explorer-w01-a-1 | parked: r |\n\nclosed: 2026-01-01\n")
        assert "none: every raised puzzle has a disposition" in report_puzzles(lonely)[1]

        # ---- Claims
        def claim(cid, label, *verdicts, extra="", head=""):
            body = "# %s: some statement\n\nlabel: %s\nscope: s\nevidence: e\nmethod: m\nauthor: a\n%s\n" % (
                cid, label, head)
            for who, verdict in verdicts:
                body += ("\n## verdict: %s\n\n### independent result\nfound this first\n\n### exchange\n"
                         "- Q: why? - A: because\n\n%s: %s\nreason: because\n" % (
                             who, "verdict", verdict))
            return body + extra

        cases = [
            ("unverified", claim("w01-c1", "MEASURED"), "unverified MEASURED"),
            ("cited", claim("w01-c40", "CITED"), "cited (not verified)"),
            ("supported", claim("w01-c2", "MEASURED", ("reproducer-w01-1", "SUPPORTED")), "MEASURED"),
            ("sound", claim("w01-c3", "THEOREM", ("proof-adversary-w01-1", "SOUND")), "THEOREM"),
            ("gap", claim("w01-c4", "THEOREM", ("v", "SOUND WITH GAP")), "THEOREM (gap)"),
            ("overstated", claim("w01-c5", "MEASURED", ("v", "OVERSTATED")), "below MEASURED: restate"),
            ("too strong", claim("w01-c6", "THEOREM", ("v", "LABEL TOO STRONG")), "below THEOREM: restate"),
            ("too weak", claim("w01-c7", "CONJECTURE", ("v", "LABEL TOO WEAK")), "CONJECTURE (may restate higher)"),
            ("unsupported", claim("w01-c8", "MEASURED", ("v", "UNSUPPORTED")), "withdrawn"),
            ("wrong", claim("w01-c9", "THEOREM", ("v", "WRONG")), "withdrawn"),
            ("escalate", claim("w01-c10", "MEASURED", ("v", "ESCALATE")), "escalated: PI decides"),
            ("latest of one verifier", claim("w01-c11", "MEASURED", ("v", "UNSUPPORTED"), ("v", "SUPPORTED")),
             "MEASURED"),
            ("weakest of two", claim("w01-c12", "THEOREM", ("v1", "SOUND"), ("v2", "SOUND WITH GAP")),
             "THEOREM (gap)"),
            ("dispute 1", claim("w01-c13", "MEASURED", ("v1", "SUPPORTED"), ("v2", "UNSUPPORTED")),
             "disputed: PI decides"),
            ("dispute 2", claim("w01-c14", "MEASURED", ("v1", "SUPPORTED"), ("v2", "OVERSTATED")),
             "disputed: PI decides"),
            ("too weak is not a dispute", claim("w01-c15", "THEOREM", ("v1", "SOUND"), ("v2", "LABEL TOO WEAK")),
             "THEOREM"),
            ("escalate beats reject", claim("w01-c16", "MEASURED", ("v1", "ESCALATE"), ("v2", "OVERSTATED")),
             "escalated: PI decides"),
            ("escalate beats a dispute", claim("w01-c17", "MEASURED", ("v1", "ESCALATE"), ("v2", "SUPPORTED"),
                                               ("v3", "OVERSTATED")), "escalated: PI decides"),
        ]
        for name, text, state in cases:
            got = current_label(text)
            assert got["current"] == state and got["warnings"] == [], (name, got)
        # Tolerated spellings and layouts of the verdict line.
        for line in ("**verdict:** SUPPORTED", "**verdict**: **SUPPORTED**", "Verdict: supported.", "VERDICT:SUPPORTED",
                     "verdict:  `Supported`", "> verdict: SUPPORTED"):
            text = ("# w01-c20: s\n\nlabel: MEASURED\n\n## verdict: verifier-w01-1\n\n### independent result\nx\n\n"
                    "%s\nreason: r\n" % line)
            got = current_label(text)
            assert got["current"] == "MEASURED" and not got["warnings"], (line, got)
        # Extra text after a verdict phrase is a warning and the verdict is not read: "SOUND with a gap"
        # is not SOUND, and a longer phrase beats its shorter prefix.
        for value in ("SOUND with a gap in step 3", "SOUND - LABEL TOO WEAK", "SUPPORTED but OVERSTATED",
                      "OVERSTATED (true but stronger than the evidence)", "SOUND WITH GAP, see below"):
            got = current_label("# w01-c40: s\n\nlabel: THEOREM\n\n## verdict: v1\n\nverdict: %s\n" % value)
            assert got["current"] == "unverified THEOREM", (value, got)
            assert "has text after the verdict phrase" in got["warnings"][0], (value, got)
        assert normalise_verdict("sound with gap.") == ("SOUND WITH GAP", None)
        assert normalise_verdict("Label  too   weak") == ("LABEL TOO WEAK", None)
        assert normalise_verdict("SOUNDLY") == (None, None) and normalise_verdict("maybe") == (None, None)
        # A label outside the table, and a verdict outside its verifier's own vocabulary, warn (and still count).
        got = current_label("# w01-c41: s\n\nlabel: FOO\n")
        assert got["current"] == "unverified FOO" and "label 'FOO' is not one of THEOREM" in got["warnings"][0], got
        assert current_label("# w01-c42: s\n\nlabel: cited UNVERIFIED\n")["warnings"] == []
        got = current_label("# w01-c43: s\n\nlabel: MEASURED\n\n## verdict: reproducer-w01-1\n\nverdict: SOUND\n")
        assert got["current"] == "MEASURED" and "not in the reproducer's vocabulary" in got["warnings"][0], got
        got = current_label("# w01-c44: s\n\nlabel: THEOREM\n\n## verdict: proof-adversary-w01-1\n\nverdict: SUPPORTED\n")
        assert "not in the proof-adversary's vocabulary" in got["warnings"][0], got
        # The verdict may follow other level-2 headings inside the section. One `verdict:` line counts.
        # Two lines: the last stands; with a `changed_by:` below the earlier one that is a revision, else a warning.
        head = "# w01-c21: s\n\nlabel: CHECKED\n\n## verdict: v1\n\n"
        got = current_label(head + "verdict: OVERSTATED\nreason: r\n")
        assert got["current"] == "below CHECKED: restate" and got["warnings"] == [], got
        got = current_label(head + "verdict: SUPPORTED\n\n### after the exchange\nverdict: OVERSTATED\nreason: r\nchanged_by: new/file.md\n")
        assert got["current"] == "below CHECKED: restate" and got["warnings"] == [] and got["verdicts"] == {"v1": "OVERSTATED"}, got
        got = current_label(head + "verdict: SUPPORTED\nchanged_by: a.md\nverdict: OVERSTATED\nverdict: SUPPORTED\nchanged_by: b.md\n")
        assert got["current"] == "CHECKED" and got["warnings"] == [], got  # three lines: the last stands
        got = current_label(head + "verdict: SUPPORTED\n\nverdict: OVERSTATED\nreason: r\n")
        assert got["current"] == "below CHECKED: restate" and "2 `verdict:` lines and no `changed_by:`" in got["warnings"][0] \
            and len(got["warnings"]) == 1, got
        got = current_label(head + "verdict: OVERSTATED\n\nverdict: SUPPORTED\nchanged_by: x\n")
        assert got["current"] == "CHECKED" and got["warnings"] == [], got  # the last stands in either direction
        # An earlier changed_by does not excuse a later revision.
        got = current_label(head + "changed_by: z\nverdict: SUPPORTED\nverdict: OVERSTATED\n")
        assert got["current"] == "below CHECKED: restate" and len(got["warnings"]) == 1, got
        text = ("# w01-c21: s\n\nlabel: CHECKED\n\n## verdict: v1\n\nverdict: OVERSTATED\n\n## notes\n\nplain notes\n")
        assert current_label(text)["current"] == "below CHECKED: restate"
        text = "# w01-c22: s\n\nlabel: CHECKED\n\n## verdict: v1\n\n## notes\n\nverdict: SUPPORTED\n"
        assert current_label(text)["current"] == "CHECKED"  # level-2 headings do not end the section
        # Bad sections warn and do not count.
        got = current_label("# w01-c23: s\n\nlabel: CHECKED\n\n## verdict: v1\n\nreason: I forgot the verdict\n")
        assert got["current"] == "unverified CHECKED" and "no `verdict:` line" in got["warnings"][0], got
        got = current_label("# w01-c24: s\n\nlabel: CHECKED\n\n## verdict: v1\n\nverdict: MAYBE\n")
        assert got["current"] == "unverified CHECKED" and "'MAYBE' is not a recognised verdict" in got["warnings"][0], got
        got = current_label("# w01-c25: s\n\nscope: no label here\n")
        assert "no `label:` line" in got["warnings"][0], got
        # Verifier part is not read as the head: a `label:` line inside it does not replace the author's.
        text = claim("w01-c26", "MEASURED", ("v", "SUPPORTED"), extra="\nlabel: THEOREM\n")
        assert current_label(text)["label"] == "MEASURED"

        pondus = os.path.join(root, "__pondus__")
        for name, text, _ in cases:
            _write(os.path.join(pondus, "%s.md" % parse_claim(text)["id"]), text)
        # Supersession: c5 (OVERSTATED) is restated by c30; c31 points at nothing.
        _write(os.path.join(pondus, "w01-c30.md"), claim("w01-c30", "CHECKED", head="supersedes: w01-c5\n"))
        _write(os.path.join(pondus, "w01-c31.md"), claim("w01-c31", "CHECKED", head="supersedes: w09-c1\n"))
        _write(os.path.join(pondus, "w01-c32.md"), "# w01-c32: s\n\nlabel: MEASURED\n\n## verdict: v1\n\nverdict: ???\n")
        by_id = {c["id"]: c for c in read_claims(root)}
        assert by_id["w01-c5"]["current"] == "superseded by w01-c30", by_id["w01-c5"]
        assert by_id["w01-c30"]["current"] == "unverified CHECKED"
        assert any("w09-c1, which is not a claim file" in w for w in by_id["w01-c31"]["warnings"])
        text = report(root)
        assert "- w01-c5  superseded by w01-c30\n" in text, text
        assert "- w01-c13  disputed: PI decides  <- v1: SUPPORTED; v2: UNSUPPORTED" in text, text
        assert "- w01-c1  unverified MEASURED\n" in text
        assert "## Claims (%d, 2 disputed, 2 warnings)" % len(by_id) in text, text
        assert "    ! verdict section 'v1': '???' is not a recognised verdict" in text, text

        # ---- PI decisions: a `## decision: research-pi` section after the verdicts
        droot = os.path.join(tmp, "decided")
        _write(os.path.join(droot, "__statera__", "wave-01.md"),
               "# wave 1\n- PI decision on the ESCALATE of w01-c1\n- note without an id\n- w01-c3 and w01-c5 are also named\n")

        _write(os.path.join(droot, "__pondus__", "w01-c30.md"), claim("w01-c30", "CHECKED"))

        def decided(label, verdicts, *tail, cid="w01-c1"):
            """A claim: head, verdict sections, then the given tail sections (text blocks) in order."""
            body = claim(cid, label, *verdicts)
            return body + "".join(tail)

        def dsec(outcome, ref="__statera__/wave-01.md:2", who="research-pi", statement=None, extra=""):
            out = "\n## decision: %s\n\ndecision: %s\n" % (who, outcome)
            if ref:
                out += "ref: %s\n" % ref
            if statement:
                out += "statement: %s\n" % statement
            return out + extra

        def vsec(who, verdict):
            return "\n## verdict: %s\n\n### independent result\nx\n\nverdict: %s\nreason: r\n" % (who, verdict)

        esc = [("reproducer-w01-1", "ESCALATE")]
        # Absent: no decision section leaves every state, verdict list and warning as it was.
        for name, text, state in cases:
            got = current_label(text, droot)
            assert got["current"] == state and got["decision"] is None and got["warnings"] == [], (name, got)
            assert current_label(text)["current"] == state
        # Present: the state shows the decision; the verdicts stay listed.
        got = current_label(decided("MEASURED", esc, dsec("stands at MEASURED")), droot)
        assert got["current"] == "MEASURED (PI decided)" and got["warnings"] == [], got
        assert got["verdicts"] == {"reproducer-w01-1": "ESCALATE"} and got["decision"]["ref"] == "__statera__/wave-01.md:2", got
        got = current_label(decided("MEASURED", esc, dsec("Restated at measured.", statement="the verifier's figures")), droot)
        assert got["current"] == "MEASURED (PI decided: restated, not re-verified)" and got["warnings"] == [], got
        got = current_label(decided("MEASURED", esc, dsec("stands at CONJECTURE")), droot)
        assert got["current"] == "CONJECTURE (PI decided)", got  # a decision may lower
        got = current_label(decided("MEASURED", esc, dsec("withdrawn")), droot)
        assert got["current"] == "withdrawn (PI decided)", got
        got = current_label(decided("MEASURED", esc, dsec("superseded by w01-c30")), droot)
        assert got["current"] == "superseded by w01-c30 (PI decided)", got
        got = current_label(decided("MEASURED (c1-c3, haiku); c4 is an ESTIMATE", esc, dsec("stands at MEASURED")), droot)
        assert got["current"] == "MEASURED (PI decided)" and got["warnings"] == [], got
        # The section name and the field spellings are read like the verdict section's.
        got = current_label(decided("MEASURED", esc, dsec("stands at MEASURED").replace("## decision: research-pi",
                                                                                          "## **Decision**: Research-PI")), droot)
        assert got["current"] == "MEASURED (PI decided)", got
        # Decision lines are not verdict lines, and text after a decision is not read as a verdict.
        got = current_label(decided("MEASURED", esc, dsec("stands at MEASURED", extra="verdict: UNSUPPORTED\n")), droot)
        assert got["current"] == "MEASURED (PI decided)" and got["verdicts"] == {"reproducer-w01-1": "ESCALATE"}, got
        got = current_label(decided("MEASURED", esc, dsec("stands at MEASURED"), "\n## notes\n\nverdict: UNSUPPORTED\n"), droot)
        assert got["current"] == "MEASURED (PI decided)" and got["warnings"] == [], got
        # Malformed: the decision is not applied, the state is today's, and the warning says why.
        bad = [
            (dsec("stands at MEASURED", ref=None), "has no `ref:` line"),
            (dsec("stands at MEASURED", ref="notes.md"), "is not a wave note path"),
            (dsec("stands at MEASURED", ref="__statera__/wave-07.md:2"), "is not a file under the project"),
            (dsec("stands at MEASURED", ref="__statera__/wave-01.md:99"), "is past the end of"),
            (dsec("stands at MEASURED", ref="__statera__/wave-01.md").replace("w01-c1", "w01-c1"), None),
            (dsec("stands at MEASURED", who="author-w01-1"), "is not by research-pi"),
            (dsec("stands at MEASURED", who="reproducer-w01-1"), "is not by research-pi"),
            (dsec("stands at MEASURE"), "is not an outcome"),
            (dsec("stands at CITED"), "is not an outcome"),
            (dsec("it stands"), "is not an outcome"),
            (dsec("stands at MEASURED, mostly"), "is not an outcome"),
            (dsec("restated at MEASURED"), "needs a `statement:` line"),
            ("\n## decision: research-pi\n\nref: __statera__/wave-01.md:2\n", "has 0 `decision:` lines"),
            (dsec("stands at MEASURED", extra="decision: withdrawn\n"), "has 2 `decision:` lines"),
        ]
        for tail, why in bad:
            got = current_label(decided("MEASURED", esc, tail), droot)
            if why is None:  # a ref without a line number is fine when the file names the claim
                assert got["current"] == "MEASURED (PI decided)" and got["warnings"] == [], got
                continue
            assert got["current"] == "escalated: PI decides" and got["decision"] is None, (tail, got)
            assert any(why in w for w in got["warnings"]), (why, got["warnings"])
        got = current_label(decided("MEASURED", esc, dsec("stands at MEASURED", ref="__statera__/wave-01.md:2"),
                                    cid="w01-c9"), droot)
        assert got["current"] == "escalated: PI decides" and any("never names w01-c9" in w for w in got["warnings"]), got
        # A ref line that does not name the claim only warns (line numbers drift); the file does name it.
        got = current_label(decided("MEASURED", esc, dsec("stands at MEASURED", ref="__statera__/wave-01.md:3")), droot)
        assert got["current"] == "MEASURED (PI decided)" and "does not name w01-c1" in got["warnings"][0], got
        # The id is matched as a whole token: a note naming only w01-c10 does not name w01-c1.
        _write(os.path.join(droot, "__statera__", "wave-02.md"), "w01-c10 and xw01-c1 and w01-c1x and w01-c1-b\n")
        got = current_label(decided("MEASURED", esc, dsec("stands at MEASURED", ref="__statera__/wave-02.md:1")), droot)
        assert got["current"] == "escalated: PI decides" and "never names w01-c1" in got["warnings"][0], got
        _write(os.path.join(droot, "__statera__", "wave-02.md"), "w01-c10 and xw01-c1\nw01-c1.\n")
        got = current_label(decided("MEASURED", esc, dsec("stands at MEASURED", ref="__statera__/wave-02.md:2")), droot)
        assert got["current"] == "MEASURED (PI decided)" and got["warnings"] == [], got  # a full stop after the id is fine
        got = current_label(decided("MEASURED", esc, dsec("stands at MEASURED", ref="__statera__/wave-02.md:1")), droot)
        assert got["current"] == "MEASURED (PI decided)" and "does not name w01-c1" in got["warnings"][0], got  # line 1 is a neighbour
        os.remove(os.path.join(droot, "__statera__", "wave-02.md"))
        # Without a root only the form of the ref is checked.
        assert current_label(decided("MEASURED", esc, dsec("stands at MEASURED", ref="__statera__/wave-77.md:5")))["current"] \
            == "MEASURED (PI decided)"
        # The cap: a decision cannot give a label that no verifier's evidence carries.
        def attempt(label, verdicts, outcome, statement=None):
            return current_label(decided(label, verdicts, dsec(outcome, statement=statement)), droot)
        got = attempt("MEASURED", esc, "stands at CHECKED")
        assert got["current"] == "escalated: PI decides" and "raises the label from MEASURED to CHECKED" in got["warnings"][0], got
        got = attempt("MEASURED", esc, "restated at THEOREM", "s")
        assert got["current"] == "escalated: PI decides" and "raises the label" in got["warnings"][0], got
        got = attempt("MEASURED", [], "stands at MEASURED")  # unverified: nothing to decide on
        assert got["current"] == "unverified MEASURED" and "no verdict above it asks the PI" in got["warnings"][0], got
        got = attempt("CITED", [], "stands at MEASURED")
        assert got["current"] == "cited (not verified)" and "is not on the line" in got["warnings"][0], got
        got = attempt("MEASURED", [("v", "SUPPORTED")], "stands at MEASURED")  # verified: nothing to decide
        assert got["current"] == "MEASURED" and "no verdict above it asks the PI" in got["warnings"][0], got
        got = attempt("MEASURED", [("v", "SUPPORTED")], "restated at MEASURED", "s")
        assert got["current"] == "MEASURED" and "no verdict above it asks the PI" in got["warnings"][0], got
        got = attempt("CONJECTURE", [("v", "LABEL TOO WEAK")], "stands at MEASURED")  # the author raises, not the PI
        assert got["current"] == "CONJECTURE (may restate higher)" and "no verdict above it asks the PI" in got["warnings"][0], got
        got = attempt("MEASURED", [("v", "OVERSTATED")], "stands at MEASURED")  # the verifier says it is too strong
        assert got["current"] == "below MEASURED: restate" and "too strong" in got["warnings"][0], got
        got = attempt("MEASURED", [("v", "OVERSTATED")], "stands at ESTIMATE")
        assert got["current"] == "ESTIMATE (PI decided)", got
        got = attempt("MEASURED", [("v", "OVERSTATED")], "restated at MEASURED", "the verifier's wording")
        assert got["current"] == "below MEASURED: restate" and "too strong" in got["warnings"][0], got  # same label: refused
        got = attempt("MEASURED", [("v", "OVERSTATED")], "restated at ESTIMATE", "the verifier's wording")
        assert got["current"] == "ESTIMATE (PI decided: restated, not re-verified)" and got["warnings"] == [], got
        got = attempt("THEOREM", [("v", "LABEL TOO STRONG")], "restated at THEOREM", "s")
        assert got["current"] == "below THEOREM: restate" and "too strong" in got["warnings"][0], got
        got = attempt("MEASURED", [("v1", "ESCALATE"), ("v2", "OVERSTATED")], "stands at MEASURED")
        assert got["current"] == "escalated: PI decides" and "too strong" in got["warnings"][0], got
        got = attempt("MEASURED", [("v", "UNSUPPORTED")], "stands at MEASURED")
        assert got["current"] == "withdrawn" and "carries nothing" in got["warnings"][0], got
        got = attempt("MEASURED", [("v1", "SUPPORTED"), ("v2", "UNSUPPORTED")], "restated at MEASURED", "s")
        assert got["current"] == "disputed: PI decides" and "carries nothing" in got["warnings"][0], got
        got = attempt("MEASURED", [("v1", "SUPPORTED"), ("v2", "OVERSTATED")], "restated at MEASURED", "s")
        assert got["current"] == "disputed: PI decides" and "too strong" in got["warnings"][0], got
        got = attempt("MEASURED", [("v1", "SUPPORTED"), ("v2", "OVERSTATED")], "restated at CONJECTURE", "s")
        assert got["current"] == "CONJECTURE (PI decided: restated, not re-verified)", got
        got = attempt("MEASURED", [("v", "UNSUPPORTED")], "withdrawn")
        assert got["current"] == "withdrawn (PI decided)", got
        got = attempt("MEASURED", [("v", "SUPPORTED")], "withdrawn")  # the PI may withdraw what stood
        assert got["current"] == "withdrawn (PI decided)", got
        # A verdict after a decision still counts: it is read afresh, at the label the decision left.
        base = decided("MEASURED", esc, dsec("restated at MEASURED", statement="s"))
        for later, state in (("SUPPORTED", "MEASURED"), ("OVERSTATED", "below MEASURED: restate"),
                             ("ESCALATE", "escalated: PI decides"), ("UNSUPPORTED", "withdrawn")):
            for who in ("reproducer-w01-2", "reproducer-w01-1"):  # a new verifier, and the escalating one revising
                got = current_label(base + vsec(who, later), droot)
                assert got["current"] == state and got["warnings"] == [], (who, later, got)
                assert got["verdicts"][who] == later
        got = current_label(base + vsec("proof-adversary-w01-1", "LABEL TOO WEAK"), droot)
        assert got["current"] == "MEASURED (may restate higher)" and got["warnings"] == [], got
        got = current_label(decided("MEASURED", esc, dsec("stands at CONJECTURE"), vsec("reproducer-w01-2", "SUPPORTED")), droot)
        assert got["current"] == "CONJECTURE", got  # read at the label the decision left
        got = current_label(decided("MEASURED", esc, dsec("withdrawn"), vsec("reproducer-w01-2", "SUPPORTED")), droot)
        assert got["current"] == "MEASURED" and "written after the PI's `withdrawn` decision" in got["warnings"][0], got
        # A verdict that stands above the decision is decided by it; a second decision after a new verdict replaces it.
        twice = base + vsec("reproducer-w01-2", "OVERSTATED") + dsec("restated at ESTIMATE", statement="t")
        got = current_label(twice, droot)
        assert got["current"] == "ESTIMATE (PI decided: restated, not re-verified)", got
        got = current_label(base + dsec("stands at THEOREM"), droot)  # a later decision that cannot apply leaves the earlier
        assert got["current"] == "MEASURED (PI decided: restated, not re-verified)" and "raises the label" in got["warnings"][0], got
        # Reports: the decision shows with its ref; supersession by a claim file still wins; every other line is as it was.
        pondus_d = os.path.join(droot, "__pondus__")
        _write(os.path.join(pondus_d, "w01-c1.md"), decided("MEASURED", esc, dsec("stands at MEASURED")))
        _write(os.path.join(pondus_d, "w01-c2.md"), decided("MEASURED", esc, cid="w01-c2"))
        _write(os.path.join(pondus_d, "w01-c3.md"), decided("MEASURED", esc, dsec("superseded by w01-c4", ref="__statera__/wave-01.md:4"),
                                                            cid="w01-c3"))
        _write(os.path.join(pondus_d, "w01-c4.md"), claim("w01-c4", "CHECKED", head="supersedes: w01-c3\n"))
        _write(os.path.join(pondus_d, "w01-c5.md"), decided("MEASURED", esc, dsec("superseded by w01-c9", ref="__statera__/wave-01.md:4"),
                                                            cid="w01-c5").replace("w01-c2", "w01-c2"))
        text = report(droot)
        assert "- w01-c1  MEASURED (PI decided)  <- reproducer-w01-1: ESCALATE  [PI decision: __statera__/wave-01.md:2]\n" in text, text
        assert "- w01-c2  escalated: PI decides  <- reproducer-w01-1: ESCALATE\n" in text, text
        assert "- w01-c3  superseded by w01-c4  [PI decision:" in text or "- w01-c3  superseded by w01-c4\n" in text, text
        assert "`superseded by w01-c9` names no claim file" in text and "- w01-c5  escalated: PI decides" in text, text
        # `superseded by` must name another existing claim file; the claim itself and a missing file are refused.
        for target, why in (("w01-c9", "names no claim file"), ("w01-c1", "names the claim itself")):
            got = current_label(decided("MEASURED", esc, dsec("superseded by %s" % target)), droot)
            assert got["current"] == "escalated: PI decides" and why in got["warnings"][0], got
        # A fenced block is text: a decision or verdict heading inside one cuts no section.
        fenced = ("\n## verdict: reproducer-w01-1\n\n### independent result\nthe PI would write:\n\n```markdown\n"
                  "## decision: research-pi\n\ndecision: stands at MEASURED\nref: __statera__/wave-01.md:2\n```\n\n"
                  "~~~\n## verdict: v9\n\nreason: only a heading\n~~~\n\nverdict: ESCALATE\nreason: r\n")
        got = current_label(claim("w01-c1", "MEASURED") + fenced, droot)
        assert got["current"] == "escalated: PI decides" and got["decision"] is None and got["warnings"] == [], got
        assert list(got["verdicts"]) == ["reproducer-w01-1"], got
        # ...and a real decision after the fenced one still counts; an unclosed fence runs to the end of the file.
        got = current_label(claim("w01-c1", "MEASURED") + fenced + dsec("stands at MEASURED"), droot)
        assert got["current"] == "MEASURED (PI decided)", got
        got = current_label(claim("w01-c1", "MEASURED") + fenced + "\n```\n" + dsec("stands at MEASURED"), droot)
        assert got["current"] == "escalated: PI decides", got

        # ---- Spend: what `murmuration usage` answers, laid out. The binary is the one MURMURATION_EXE names, else the shipped one.
        import shutil
        shutil.rmtree(cfg, ignore_errors=True)
        real = os.path.realpath(root)

        def transcript(cwd, sid, *lines):
            _write(os.path.join(cfg, "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd), sid + ".jsonl"), "".join(json.dumps(l) + "\n" for l in lines))

        def request(cwd, sid, rid, model, tokens):
            return {"type": "assistant", "sessionId": sid, "cwd": cwd, "timestamp": "2026-12-01T10:00:00.000+00:00", "requestId": rid,
                    "message": {"id": rid, "model": model, "usage": {"input_tokens": tokens, "output_tokens": 0}, "stop_reason": "end_turn", "content": []}}

        def cost_state(sid, usd, tokens):
            return {"type": "cost-state", "sessionId": sid, "totalCostUSD": usd, "modelUsage": {"m-priced": {"inputTokens": tokens}}}

        # one dollar per input token, at any endpoint
        _write(os.path.join(root, ".murmuration", "prices.json"), json.dumps({"prices": [
            {"endpoint": "*", "model": "m-priced", "input": 1e6, "output": 0, "cache_read": 0, "cache_write_5m": 0, "cache_write_1h": 0, "source": "test prices", "date": "2026-12-01"}]}))
        below = os.path.join(real, "sub")
        transcript(real, "ended000", request(real, "ended000", "a", "m-priced", 7), cost_state("ended000", 7.5, 12))
        agent = os.path.join(cfg, "projects", re.sub(r"[^A-Za-z0-9]", "-", real), "ended000", "subagents", "agent-x1")
        _write(agent + ".jsonl", json.dumps(request(real, "ended000", "x", "m-priced", 5)) + "\n")
        _write(agent + ".meta.json", json.dumps({"name": "explorer-w02-a"}))
        transcript(real, "partly00", request(real, "partly00", "b", "m-priced", 2), request(real, "partly00", "c", "m-unpriced", 3))
        transcript(below, "nothing0", request(below, "nothing0", "d", "m-unpriced", 4))
        elsewhere = os.path.join(tmp, "elsewhere")
        transcript(os.path.realpath(elsewhere), "outside0", request(os.path.realpath(elsewhere), "outside0", "e", "m-priced", 1000))

        def line(text, start):
            found = [l for l in text.splitlines() if l.startswith(start + " ")]
            assert len(found) == 1, (start, text)
            return " ".join(found[0].split())

        text = "\n".join(report_spend(root))
        assert line(text, "TOTAL") == "TOTAL USD 9.50 incomplete (3 sessions: 1 final, 2 live)", text
        assert " final " in line(text, "ended000") and line(text, "ended000").endswith(" 12 0 0 0 7.50 Claude Code"), text
        assert " live " in line(text, "partly00") and line(text, "partly00").endswith(" 5 0 0 0 2.00 incomplete -"), text
        assert line(text, "nothing0").endswith(" unknown -") and "sessions started below it" in line(text, "nothing0"), text
        assert line(text, "explorer-w02-a") == "explorer-w02-a m-priced 1 5.00 0", text
        assert "live count, also for final sessions" in text and "cost of 2 session(s) is not wholly known" in text and "Not counted: " in text, text
        assert "test prices (2026-12-01)" in text and "0.00" not in text and "outside0" not in text, text
        assert os.path.exists(os.path.join(root, "__statera__", ".harness", ".gitignore")), "a lab keeps what was read"
        _write(os.path.join(root, ".murmuration", "prices.json"), "{broken")
        assert "! " in "\n".join(report_spend(root)) and "prices.json" in "\n".join(report_spend(root))

        # A session in another git worktree of the same repository belongs to the lab (needs git).
        repo, wt = os.path.join(tmp, "repo"), os.path.join(tmp, "repo-wt")
        try:
            os.makedirs(repo)
            for cmd in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                        ["worktree", "add", "-q", wt]):
                subprocess.run(["git", "-C", repo] + cmd, check=True, capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            print("skipped: git worktree check (git is not usable here)")
        else:
            for sid, where, usd in (("rrrrrrrr", os.path.realpath(repo), 4.0), ("wwwwwwww", os.path.realpath(wt), 3.0)):
                transcript(where, sid, request(where, sid, sid, "m-priced", 1), cost_state(sid, usd, 1))
            out = "\n".join(report_spend(repo))
            assert line(out, "TOTAL").startswith("TOTAL USD 7.00 ") and line(out, "this checkout").endswith(" 4.00 1 final, 0 live"), out
            assert line(out, "worktree repo-wt").endswith(" 3.00 1 final, 0 live"), out
            assert "main checkout" in "\n".join(report_spend(wt)), "from the worktree the repository's main checkout is named"
        # git missing: the section says that only this folder's sessions were counted (a PATH with no git).
        notice = "only sessions started in this folder or below it were counted"
        saved_path = os.environ.get("PATH", "")
        os.environ["PATH"] = os.path.join(tmp, "no-such-dir")
        try:
            assert notice in "\n".join(report_spend(repo)), "git missing: notice"
        finally:
            os.environ["PATH"] = saved_path

        # The reports together, and the spend section alone for a folder that is no lab: nothing is written there.
        text = report(root)
        assert "## Spend" in text and "explorer-w02-a" in text and "Current wave note: __statera__/wave-02.md" in text, text
        os.makedirs(elsewhere)
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            assert main(["--spend", "--project", elsewhere]) == 0
        assert "TOTAL  USD" in printed.getvalue() and "outside0" in printed.getvalue() and os.listdir(elsewhere) == [], printed.getvalue()

        # A program that is missing gives the reason, no figure and no traceback.
        saved_exe = os.environ.get("MURMURATION_EXE")
        os.environ["MURMURATION_EXE"] = os.path.join(tmp, "no-such-binary")
        try:
            text = report(root)
            assert "unavailable, so nothing is counted" in text and "no-such-binary" in text and "TOTAL" not in text, text
        finally:
            os.environ.pop("MURMURATION_EXE")
            if saved_exe is not None:
                os.environ["MURMURATION_EXE"] = saved_exe

        # No transcripts: say so.
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(tmp, "empty")
        assert "no transcripts found" in report(root)
    print("PASS lab_status")


def _utf8_stdio():
    """Hook JSON and reports are UTF-8 on every OS, whatever the locale: `python -I` ignores PYTHONUTF8 and PYTHONIOENCODING, and a Windows pipe is otherwise read and written in the ANSI code page."""
    for stream, extra in ((sys.stdin, {}), (sys.stdout, {"newline": "\n"}), (sys.stderr, {"newline": "\n"})):
        try:
            stream.reconfigure(encoding="utf-8", **extra)
        except (AttributeError, ValueError, OSError):
            pass


def main(argv):
    _utf8_stdio()
    if "--selftest" in argv:
        selftest()
        return 0
    root = project_root()
    if "--project" in argv:
        i = argv.index("--project")
        if i + 1 >= len(argv):
            print("lab_status.py: --project needs a directory", file=sys.stderr)
            return 2
        root = argv[i + 1]
    print("\n".join(report_spend(root)) if "--spend" in argv else report(root))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
