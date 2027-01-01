#!/usr/bin/env python3
"""Two gates on the shared code (repository tool, not shipped): nothing under core/ names the research plugin, and nothing outside the metering module reads usage or holds a price.

The first fails on a `murmuration:` or `murmuration-research:` literal, a research role name written as a string literal, and a research folder (`__statera__`, `__reports__`, `__scrupuli__`, `__instrumenta__`,
`__pondus__`, `__design__`) anywhere in core/python, core/rust, core/skills and core/*.json, except in
  - tests: the selftests (functions named `selftest*`, `hook_selftest`, `compare_research`, `research_profile_matches_fallback`) and Rust `#[cfg(test)]` modules;
  - the declared fallback constants: Python `RESEARCH_FALLBACK`, Rust `const RESEARCH_*` (what the hooks do when a plugin has no readable profile.json);
  - the named research behaviours, each in its own functions: the `report` hand-back check (`report_path`, `has_report`) and the `research` resume-brief provider (`research_brief`).
  - citations of the cost model's sources in the agent-cost-theory lab, written `agent-cost-theory/<folder>/...`.
core/README.md (the map of the extraction), core/tests (goldens) and every `fixtures/` folder (recorded data and the
script that records it from the lab) are not scanned.

The second, the metering boundary, fails on the compaction log, `cost-state`, the host's usage field names and a table of prices in any Python or Rust file of core/ and of the plugins' own (not vendored)
scripts and hooks, except in core/rust/src/metering/, in tests (the selftests and `#[cfg(test)]` modules) and in the functions of EXEMPT. An entry there names a file and a function, and fails once that
function holds nothing forbidden.

    python3 -I scripts/check_core_generic.py             run both, exit 1 on any finding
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
TEST_FUNCTIONS = ("hook_selftest", "compare_research", "research_profile_matches_fallback")
BEHAVIOURS = {"report": ("report_path", "has_report"), "research": ("research_brief",), "software": ("software_brief",)}
RESEARCH_PREFIX = "murmuration-research:"
FALLBACK_PY, FALLBACK_RS = "RESEARCH_FALLBACK", "RESEARCH_"
SKIP_DIRS = ("tests", "fixtures", "target", "__pycache__")
PROVENANCE = "agent-cost-theory"   # a folder right after "agent-cost-theory/" or "agent-cost-theory " cites the lab's repository, not this plugin
SKIP_FILES = ("README.md",)
TEXT_SUFFIXES = (".py", ".rs", ".md", ".json", ".toml")
METERING = "core/rust/src/metering/"   # the one place that reads what a session used and what it costs
EXEMPT = {}   # {("path from the repository root", "function"): why it may}
MODEL = r"""["'](?:claude-)?(?:opus|sonnet|haiku|fable)[a-z0-9.-]*["']"""
BOUNDARY = [("compaction log", re.compile(r"model[-_]calls?\b")),
            ("cost-state", re.compile(r"cost[-_]state|\btotalCostUSD\b|\bmodelUsage\b|\bhasUnknownModelCost\b")),
            ("usage field of the host", re.compile(r"\b(?:input_tokens|output_tokens|cache_read_input_tokens|cache_creation_input_tokens|cache_creation|ephemeral_(?:5m|1h)_input_tokens"
                                                   r"|inputTokens|outputTokens|cacheReadInputTokens|cacheCreationInputTokens|webSearchRequests|web_search_requests|server_tool_use)\b")),
            ("table of prices", re.compile(MODEL + r"\s*[:,]\s*[\[\(]\s*[0-9]"))]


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


def python_functions(text, wanted):
    """The (first, last) lines of the functions whose name `wanted` accepts."""
    return [(n.lineno, n.end_lineno) for n in ast.walk(ast.parse(text)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and wanted(n.name)]


def is_test(name):
    return name.startswith("selftest") or name in TEST_FUNCTIONS


def allowed_python(text):
    """The (first, last) lines of the functions and assignments that may name the research plugin."""
    behaviours = {f for fs in BEHAVIOURS.values() for f in fs}
    out = python_functions(text, lambda n: is_test(n) or n in behaviours)
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == FALLBACK_PY for t in node.targets):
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


def rust_tests(lines):
    """The (first, last) lines of what is under `#[cfg(test)]`: a module, which ends its file, or the one item that follows."""
    return [(i + 1, len(lines) if re.match(r"\s*mod\b", lines[i + 1]) else block_end(lines, i + 1) + 1) for i, line in enumerate(lines) if re.match(r"\s*#\[cfg\(test\)\]", line)]


def allowed_rust(text):
    lines = text.split("\n")
    out = rust_tests(lines)
    names = "|".join(re.escape(n) for n in {f for fs in BEHAVIOURS.values() for f in fs})
    for i, line in enumerate(lines):
        if re.match(r"\s*(?:pub(?:\([a-z]+\))? )?(?:const|static) %s\w*\b" % FALLBACK_RS, line) or re.match(r"\s*(?:pub(?:\([a-z]+\))? )?fn (?:%s)\b" % names, line):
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


def boundary_regions(name, text):
    """The (first, last) lines of the tests of a file, which may read usage and hold prices."""
    if name.endswith(".py"):
        return python_functions(text, is_test)
    return rust_tests(text.split("\n"))


def function_regions(name, text, function):
    if name.endswith(".py"):
        return python_functions(text, lambda n: n == function)
    lines = text.split("\n")
    return [(i + 1, block_end(lines, i) + 1) for i, line in enumerate(lines) if re.match(r"\s*(?:pub(?:\([a-z]+\))? )?fn %s\b" % re.escape(function), line)]


def boundary(sources, exempt):
    """[(name, line number, kind, line)] for what the metering boundary forbids in `sources`, {path: text}; an entry of `exempt` that hides nothing is a finding at line 0."""
    found, used = [], set()
    for name, text in sorted(sources.items()):
        if name.startswith(METERING):
            continue
        tests = boundary_regions(name, text)
        regions = [(key, a, b) for key in exempt if key[0] == name for a, b in function_regions(name, text, key[1])]
        for number, line in enumerate(text.split("\n"), 1):
            kinds = [kind for kind, pattern in BOUNDARY if pattern.search(line)]
            if not kinds or any(a <= number <= b for a, b in tests):
                continue
            hides = {key for key, a, b in regions if a <= number <= b}
            used |= hides
            if not hides:
                found += [(name, number, kind, line.strip()[:120]) for kind in kinds]
    return found + [(name, 0, "stale exemption", "%s holds nothing forbidden: remove its entry of EXEMPT" % function) for name, function in sorted(set(exempt) - used)]


def boundary_sources():
    """{path from the repository root: text} of the Python and Rust of core/ and of what the plugins hold of their own."""
    roots = [(CORE, set())]
    plugins = os.path.join(REPO, "plugins")
    for entry in sorted(os.listdir(plugins)):
        plugin = os.path.join(plugins, entry)
        with open(os.path.join(plugin, ".core-manifest.json"), encoding="utf-8") as fh:
            vendored = {os.path.join(plugin, *rel.split("/")) for rel in json.load(fh)["files"]}
        roots += [(os.path.join(plugin, "scripts"), vendored), (os.path.join(plugin, "hooks"), vendored)]
    out = {}
    for root, vendored in roots:
        for folder, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for n in sorted(names):
                path = os.path.join(folder, n)
                if n.endswith((".py", ".rs")) and path not in vendored:
                    with open(path, encoding="utf-8") as fh:
                        out[os.path.relpath(path, REPO).replace(os.sep, "/")] = fh.read()
    return out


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
    sources = boundary_sources()
    outside = boundary(sources, EXEMPT)
    for name, number, kind, line in found + outside:
        print("FAIL %s:%d: %s: %s" % (name, number, kind, line))
    print("FAIL" if found else "PASS", "check_core_generic", len(found), "findings in", count, "files")
    print("FAIL" if outside else "PASS", "metering boundary", len(outside), "findings in", len(sources), "files")
    return 1 if found or outside else 0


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
    # the metering boundary: a violation in Rust and one in Python, tests and the module left alone, an exemption by function that may not go stale
    rs = ('#[cfg(test)]\nuse std::path::Path;\nfn read(v: &Value) -> u64 {\n    v.get("input_tokens")\n}\n#[cfg(test)]\nmod tests {\n    const S: &str = "cost-state";\n}\n')
    py = ('PRICES = {"claude-sonnet-5-5": (2.0, 10.0)}\ndef selftest():\n    a = "cost-state"\ndef named():\n    return "model-calls"\n')
    sources = {"core/rust/src/a.rs": rs, "core/rust/src/metering/a.rs": rs, "core/python/a.py": py}
    got = [(n, line, k) for n, line, k, _ in boundary(sources, {})]
    assert got == [("core/python/a.py", 1, "table of prices"), ("core/python/a.py", 5, "compaction log"), ("core/rust/src/a.rs", 4, "usage field of the host")], got
    got = [(n, line, k) for n, line, k, _ in boundary(sources, {("core/python/a.py", "named"): "", ("core/rust/src/a.rs", "read"): ""})]
    assert got == [("core/python/a.py", 1, "table of prices")], got
    got = [(n, line, k) for n, line, k, _ in boundary({"core/python/a.py": "def named():\n    return 1\n"}, {("core/python/a.py", "named"): "", ("core/python/gone.py", "f"): ""})]
    assert got == [("core/python/a.py", 0, "stale exemption"), ("core/python/gone.py", 0, "stale exemption")], got
    print("PASS check_core_generic selftest")
    return 0


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv[1:] else check())
