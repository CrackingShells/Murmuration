#!/usr/bin/env python3
"""Parse the verdict block that ends a software review (reviewer role text, "Verdict").

Python standard library only.

    verdict.py --selftest        check the parser
    verdict.py FILE              print the parsed verdict of FILE as JSON

Format: a final block `verdict: <WORD>` followed by `findings:` and lines `- <area>: <defect>`.
"""
import json
import re
import sys
from dataclasses import dataclass

VERDICTS = ("ACCEPT", "FIX", "DRIFT", "OVER-DEFENCE", "ESCALATE")


class VerdictError(ValueError):
    """The text has no verdict block, or an unknown verdict, or a malformed findings line."""


@dataclass(frozen=True)
class Verdict:
    verdict: str
    findings: tuple  # of (area, defect)


_VERDICT = re.compile(r"^verdict:[ \t]*(\S.*?)[ \t]*$")
_FINDING = re.compile(r"^-[ \t]+([^:]+?):[ \t]*(\S.*)$")


def parse_verdict(text):
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if _VERDICT.match(ln)]
    if not starts:
        raise VerdictError("no 'verdict:' line")
    i = starts[-1]
    word = _VERDICT.match(lines[i]).group(1)
    if word not in VERDICTS:
        raise VerdictError("unknown verdict %r; expected one of %s" % (word, ", ".join(VERDICTS)))
    rest = [ln for ln in lines[i + 1:] if ln.strip()]
    if rest and rest[0].strip() != "findings:":
        raise VerdictError("expected 'findings:' after the verdict, got %r" % rest[0])
    findings = []
    for ln in rest[1:]:
        m = _FINDING.match(ln)
        if not m:
            raise VerdictError("malformed finding line %r; expected '- <area>: <defect>'" % ln)
        findings.append((m.group(1), m.group(2)))
    if word != "ACCEPT" and not findings:
        raise VerdictError("verdict %s needs at least one finding" % word)
    return Verdict(word, tuple(findings))


def selftest():
    for w in VERDICTS:
        body = "verdict: %s\nfindings:\n- core/x.py: a defect\n- area: another: with colon" % w
        v = parse_verdict("review prose\n\n" + body + "\n")
        assert v.verdict == w and len(v.findings) == 2, w
        assert v.findings[1] == ("area", "another: with colon")
    assert parse_verdict("verdict: ACCEPT\n") == Verdict("ACCEPT", ())
    assert parse_verdict("verdict: ACCEPT\nfindings:\n") == Verdict("ACCEPT", ())
    assert parse_verdict("verdict: FIX\nfindings:\n- a: b\nverdict: ACCEPT\n").verdict == "ACCEPT"
    for bad in ("", "no block here", "verdict: MAYBE\nfindings:\n- a: b", "verdict: accept\n",
                "verdict: FIX\n", "verdict: FIX\nfindings:\n", "verdict: FIX\nfindings:\nnot a line",
                "verdict: ACCEPT\nsomething else", "verdict:\n"):
        try:
            parse_verdict(bad)
        except VerdictError:
            continue
        raise AssertionError("accepted %r" % bad)
    print("verdict selftest: ok")


def _utf8_stdio():
    """Verdicts are UTF-8 on every OS, whatever the locale (check_text_io.py requires it of every script that ships)."""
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
    if len(argv) == 1:
        try:
            with open(argv[0], encoding="utf-8") as fh:
                v = parse_verdict(fh.read())
        except (OSError, VerdictError) as e:
            print("verdict.py: %s" % e, file=sys.stderr)
            return 1
        print(json.dumps({"verdict": v.verdict, "findings": [list(f) for f in v.findings]}))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
