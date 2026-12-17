#!/usr/bin/env python3
"""The generic gate of the core extraction (repository tool, not shipped): nothing under core/ names the research plugin.

It fails on a `murmuration:` or `murmuration-research:` literal, a research role name written as a string literal, and a research folder (`__statera__`, `__reports__`, `__scrupuli__`, `__instrumenta__`,
`__pondus__`, `__design__`) anywhere in core/python, core/rust, core/skills and core/*.json, except in
  - tests: the selftests (functions named `selftest*`, `hook_selftest`, `compare_research`, `budget_explorer`, `research_profile_matches_budget_tables`) and Rust `#[cfg(test)]` modules;
  - the declared fallback constants: Python `RESEARCH_FALLBACK`, Rust `const RESEARCH_*` (what the hooks do when a plugin has no readable profile.json);
  - the named research behaviours, each in its own functions: the `report` hand-back check (`report_path`, `has_report`) and the `research` resume-brief provider (`research_brief`).
  - citations of the cost model's sources in the agent-cost-theory lab, written `agent-cost-theory/<folder>/...`.
core/README.md (the map of the extraction), core/tests (goldens) and every `fixtures/` folder (recorded data and the
script that records it from the lab) are not scanned.

    python3 -I scripts/check_core_generic.py             scan core/, exit 1 on any finding
    python3 -I scripts/check_core_generic.py --selftest  check the checker on strings
"""
import ast
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(REPO, "core")
FOLDERS = ("__statera__", "__reports__", "__scrupuli__", "__instrumenta__", "__pondus__", "__design__")
ROLES = ("explorer", "author", "reproducer", "proof-adversary", "depth-reviewer")
TEST_FUNCTIONS = ("hook_selftest", "compare_research", "budget_explorer", "research_profile_matches_budget_tables")
BEHAVIOURS = {"report": ("report_path", "has_report"), "research": ("research_brief",), "software": ("software_brief",)}
RESEARCH_PREFIX = "murmuration-research:"
FALLBACK_PY, FALLBACK_RS = "RESEARCH_FALLBACK", "RESEARCH_"
SKIP_DIRS = ("tests", "fixtures", "target", "__pycache__")
PROVENANCE = "agent-cost-theory"   # a folder right after "agent-cost-theory/" or "agent-cost-theory " cites the lab's repository, not this plugin
SKIP_FILES = ("README.md",)
TEXT_SUFFIXES = (".py", ".rs", ".md", ".json", ".toml")


def research_roles(plugins=None):
    """The role names to look for: the fixed list and the roles of the research profile (the plugin whose prefix is RESEARCH_PREFIX), not of another plugin's."""
    names = set(ROLES)
    plugins = plugins or os.path.join(REPO, "plugins")
    for entry in sorted(os.listdir(plugins)) if os.path.isdir(plugins) else []:
        try:
            with open(os.path.join(plugins, entry, "profile.json"), encoding="utf-8-sig") as fh:
                profile = json.load(fh)
            if profile.get("prefix") == RESEARCH_PREFIX:
                names |= set(profile.get("roles", {}))
        except (OSError, ValueError, AttributeError):
            pass
    return sorted(names)


def patterns(roles):
    return [("murmuration: literal", re.compile(r"murmuration(?:-research)?:")),
            ("research folder", re.compile(r"(?<!%s/)(?<!%s )(?:%s)" % (re.escape(PROVENANCE), re.escape(PROVENANCE), "|".join(re.escape(f) for f in FOLDERS)))),
            ("role name", re.compile(r"""["'](?:%s)["']""" % "|".join(re.escape(r) for r in roles)))]


def allowed_python(text):
    """The (first, last) lines of the functions and assignments that may name the research plugin."""
    names = set(TEST_FUNCTIONS) | {f for fs in BEHAVIOURS.values() for f in fs}
    out = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (node.name.startswith("selftest") or node.name in names):
            out.append((node.lineno, node.end_lineno))
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == FALLBACK_PY for t in node.targets):
            out.append((node.lineno, node.end_lineno))
    return out


def blank(line):
    """A line of Rust with its string and character literals emptied, for counting braces."""
    return re.sub(r"'(?:\\.|[^'\\])'", "''", re.sub(r'"(?:\\.|[^"\\])*"', '""', line))


def block_end(lines, start):
    """The index of the line that closes the brace block, or ends the statement with `;`, that opens at `start`."""
    depth, seen = 0, False
    for i in range(start, len(lines)):
        code = blank(lines[i]).split("//")[0]
        depth += code.count("{") + code.count("[") + code.count("(") - code.count("}") - code.count("]") - code.count(")")
        seen = seen or any(c in code for c in "{[(")
        if (seen and depth <= 0) or (not seen and code.rstrip().endswith(";")):
            return i
        if depth <= 0 and code.rstrip().endswith(";"):
            return i
    return len(lines) - 1


def allowed_rust(text):
    lines, out = text.split("\n"), []
    names = "|".join(re.escape(n) for n in {f for fs in BEHAVIOURS.values() for f in fs})
    for i, line in enumerate(lines):
        if re.match(r"\s*#\[cfg\(test\)\]", line) or re.match(r"\s*(?:pub(?:\([a-z]+\))? )?(?:const|static) %s\w*\b" % FALLBACK_RS, line) or re.match(r"\s*(?:pub(?:\([a-z]+\))? )?fn (?:%s)\b" % names, line):
            if re.match(r"\s*#\[cfg\(test\)\]", line):
                out.append((i + 1, len(lines)))   # the test module ends the file
            else:
                out.append((i + 1, block_end(lines, i) + 1))
    return out


def scan(name, text, roles):
    """[(name, line number, kind, line)] for each finding in `text`; a file that is neither Python nor Rust has no allowed regions."""
    skip = allowed_python(text) if name.endswith(".py") else allowed_rust(text) if name.endswith(".rs") else []
    found = []
    for number, line in enumerate(text.split("\n"), 1):
        if any(a <= number <= b for a, b in skip):
            continue
        for kind, pattern in patterns(roles):
            if pattern.search(line):
                found.append((name, number, kind, line.strip()[:120]))
    return found


def files():
    for folder, dirs, names in os.walk(CORE):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for n in sorted(names):
            if n.endswith(TEXT_SUFFIXES) and n not in SKIP_FILES and n != "Cargo.lock":
                yield os.path.join(folder, n)


def check():
    roles, found, count = research_roles(), [], 0
    for path in files():
        count += 1
        with open(path, encoding="utf-8") as fh:
            found += scan(os.path.relpath(path, REPO).replace(os.sep, "/"), fh.read(), roles)
    for name, number, kind, line in found:
        print("FAIL %s:%d: %s: %s" % (name, number, kind, line))
    print("FAIL" if found else "PASS", "check_core_generic", len(found), "findings in", count, "files")
    return 1 if found else 0


def selftest():
    roles = list(ROLES)
    py = ('"""doc"""\nX = "murmuration:x"\nY = "murmuration-research:y"\nRESEARCH_FALLBACK = dict(\n    prefix="murmuration:", roles={"explorer": 1})\n'
          'def selftest():\n    a = "__statera__"\ndef f():\n    return "__reports__"\ndef report_path():\n    return "__reports__"\ndef g():\n    return ["author"]\n')
    got = scan("a.py", py, roles)
    assert [(n, k) for _, n, k, _ in got] == [(2, "murmuration: literal"), (3, "murmuration: literal"), (9, "research folder"), (13, "role name")], got
    rs = ('const A: u8 = 1; // __statera__\nconst RESEARCH_ROLES: [(&str, f64); 2] = [\n    ("explorer", 3.0),\n    ("author", 3.0),\n];\n'
          'fn report_path() -> String {\n    format!("__reports__/{}", 1)\n}\nfn other() { let _ = "reproducer"; }\n#[cfg(test)]\nmod tests {\n    fn t() { let _ = "murmuration:"; }\n}\n')
    got = scan("a.rs", rs, roles)
    assert [(n, k) for _, n, k, _ in got] == [(1, "research folder"), (9, "role name")], got
    assert scan("a.md", "the `__statera__` folder", roles) and not scan("a.md", "nothing", roles)
    assert not scan("a.py", 'W = "agent-cost-theory/__reports__/wave-02/"', roles) and scan("a.py", 'W = "__reports__/wave-02/"', roles)
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        for name, prefix, role in (("r", RESEARCH_PREFIX, "explorer2"), ("s", "murmuration-software:", "scout")):
            os.makedirs(os.path.join(tmp, name))
            with open(os.path.join(tmp, name, "profile.json"), "w", encoding="utf-8") as fh:
                json.dump({"prefix": prefix, "roles": {role: {}}}, fh)
        names = research_roles(tmp)
        assert "explorer2" in names and "scout" not in names, names
    print("PASS check_core_generic selftest")
    return 0


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv[1:] else check())
