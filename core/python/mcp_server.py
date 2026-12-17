#!/usr/bin/env python3
"""A Model Context Protocol server over stdio for a Murmuration-family plugin (Python standard library only).

    python3 -I mcp_server.py             serve: one JSON-RPC 2.0 message per line on stdin, one per line on stdout, logs on stderr
    python3 -I mcp_server.py --selftest  drive a real stdio session against a temporary plugin and project; exit 1 on a failure

Protocol (MCP 2025-11-25, which also answers 2025-06-18, 2025-03-26 and 2024-11-05): `initialize` (the client's version when we support it, else our newest),
`notifications/initialized`, `ping`, `tools/list`, `tools/call`. The `tools` capability is declared, without `listChanged`; the list is read once at start.
Errors: -32700 text that is not JSON, -32600 not a valid request (a batch too: no batching), -32601 unknown method, -32602 bad params or an unknown tool,
-32603 a defect of ours. A tool that fails, and arguments that do not fit its schema, come back as a result with `isError: true` (the model can read those).
A notification is never answered. A request before `initialize` gets -32600, except `ping`.

The server is read-only: it opens no file for writing and creates no folder. It never exits on bad input: a line it cannot use gets an error and the next line is read.
Bounds: a line over MAX_MESSAGE bytes is skipped to its newline and answered with -32600; a tool result over MAX_RESULT bytes is a tool error; a file a tool reads has its own cap.
stdout carries protocol messages only: at start fd 1 is moved to stderr for everything else (a stray print, a child process), and the protocol keeps a private copy.

Tools are the modules of `mcp_tools/` beside this file (one file, one tool): each exports TOOL = {name, description, inputSchema[, title, annotations]} and `call(args, ctx)`
returning a dict. See mcp_tools/__init__.py. `ctx` is a Context: plugin_root, data_dir, project_root, profile (the plugin's), merged() and lab_root().
The plugin root is $CLAUDE_PLUGIN_ROOT, else $PLUGIN_ROOT, else the folder above this script; the server's name is the profile's `name`.
"""
import sys

sys.dont_write_bytecode = True   # leave no __pycache__ in a plugin tree
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)   # `python3 -I` does not put the script's folder on the path
import profile as profile_mod  # noqa: E402

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")   # newest first
MAX_MESSAGE = 1 << 20      # bytes of one input line
MAX_RESULT = 1 << 18       # bytes of one tool result, as text
MAX_FILE = 1 << 20         # bytes of a JSON file the context reads
TOOL_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TOOL_KEYS = ("name", "title", "description", "inputSchema", "annotations")
SCHEMA_KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "enum", "minimum", "maximum", "minLength", "maxLength",
                   "minItems", "maxItems", "pattern", "description", "title", "default"}
INSTRUCTIONS = "Read-only tools of this plugin: spend per agent, the merged policy with the sources of the project's overrides, and the cost model's prediction for a topology."

PARSE, INVALID, NOT_FOUND, PARAMS, INTERNAL = -32700, -32600, -32601, -32602, -32603


def log(text):
    try:
        sys.stderr.write("mcp_server: %s\n" % str(text)[:2000])
        sys.stderr.flush()
    except (OSError, ValueError):
        pass


# ---- context ----

def read_small_json(path):
    """A JSON file of at most MAX_FILE bytes (profile.read_json reads without a cap)."""
    try:
        size = os.path.getsize(path)
    except OSError as e:
        raise profile_mod.ProfileError("cannot read %s: %s" % (path, e.strerror or e))
    if size > MAX_FILE:
        raise profile_mod.ProfileError("%s is %d bytes, over the %d byte cap" % (path, size, MAX_FILE))
    return profile_mod.read_json(path)


class Context:
    """What a tool is given: plugin_root, data_dir (None when the host gives none; the server writes nowhere), project_root, profile (the plugin's own, read once)."""

    def __init__(self, plugin_root, data_dir, project_root):
        self.plugin_root = os.path.abspath(plugin_root)
        self.data_dir = os.path.abspath(data_dir) if data_dir else None
        self.project_root = os.path.abspath(project_root)
        path = os.path.join(self.plugin_root, "profile.json")
        self.profile = profile_mod.validate_profile(read_small_json(path), path)

    def merged(self):
        """(profile, overridden): the profile with the project's override merged over its policy, read afresh (the project changes while the server runs)."""
        opath = os.path.join(self.project_root, profile_mod.OVERRIDE_PATH)
        if os.path.exists(opath):
            read_small_json(opath)   # the size cap; load_profile reads the file again
        return profile_mod.load_profile(self.plugin_root, self.project_root)

    def lab_root(self):
        """The project folder holding the profile's `marker` folder, looked for from the project root up to five levels, as the hooks do; None when there is none."""
        p = self.project_root
        for _ in range(6):
            if os.path.isdir(os.path.join(p, self.profile["marker"])):
                return p
            p = os.path.dirname(p)
        return None

    def version(self):
        for rel in (os.path.join(".claude-plugin", "plugin.json"), "plugin.json"):
            try:
                v = read_small_json(os.path.join(self.plugin_root, rel)).get("version")
            except (profile_mod.ProfileError, AttributeError):
                continue
            if isinstance(v, str) and v:
                return v
        return "0.0.0"


def context_from_env():
    root = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.environ.get("PLUGIN_ROOT") or os.path.dirname(HERE)
    data = os.environ.get("CLAUDE_PLUGIN_DATA") or os.environ.get("PLUGIN_DATA") or None
    return Context(root, data, os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


# ---- tool discovery and input validation ----

def schema_problems(schema, where="inputSchema"):
    """Lines naming what a tool's schema uses that `check_args` does not support."""
    if not isinstance(schema, dict):
        return ["%s is not an object" % where]
    out = ["%s: unsupported keyword %r" % (where, k) for k in schema if k not in SCHEMA_KEYWORDS]
    for k, v in (schema.get("properties") or {}).items():
        out += schema_problems(v, "%s.%s" % (where, k))
    if isinstance(schema.get("items"), dict):
        out += schema_problems(schema["items"], where + "[]")
    if isinstance(schema.get("additionalProperties"), dict):
        out += schema_problems(schema["additionalProperties"], where + ".*")
    return out


def tool_problem(mod):
    tool = getattr(mod, "TOOL", None)
    if not isinstance(tool, dict) or not callable(getattr(mod, "call", None)):
        return "needs TOOL and call(args, ctx)"
    if not isinstance(tool.get("name"), str) or not TOOL_NAME.match(tool["name"]):
        return "TOOL name must match %s" % TOOL_NAME.pattern
    if not isinstance(tool.get("description"), str) or not tool["description"].strip():
        return "TOOL needs a description"
    if (tool.get("inputSchema") or {}).get("type") != "object":
        return "TOOL inputSchema must be an object schema"
    bad = schema_problems(tool["inputSchema"])
    return "; ".join(bad) if bad else None


def discover_tools(folder=None):
    """{name: module} of the tool modules in `folder` (default: mcp_tools beside this file), sorted by file name. A module that cannot be used is logged and left out; the first of two
    modules with one tool name wins."""
    import importlib.util
    folder = folder or os.path.join(HERE, "mcp_tools")
    tools = {}
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".py") and not n.startswith("_"))
    except OSError as e:
        log("no tools folder %s: %s" % (folder, e.strerror or e))
        return tools
    for n in names:
        path = os.path.join(folder, n)
        try:
            spec = importlib.util.spec_from_file_location("_mcp_tool_" + n[:-3].replace("-", "_").replace(".", "_"), path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            problem = tool_problem(mod)
        except Exception as e:   # a module may fail in any way; none may stop the server
            log("tool module %s skipped: %s: %s" % (n, type(e).__name__, e))
            continue
        if problem:
            log("tool module %s skipped: %s" % (n, problem))
        elif mod.TOOL["name"] in tools:
            log("tool module %s skipped: the name %r is taken" % (n, mod.TOOL["name"]))
        else:
            tools[mod.TOOL["name"]] = mod
    return tools


def _is(value, name):
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) != float("inf")
    return isinstance(value, {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}[name]) and not (name != "boolean" and isinstance(value, bool))


def check_args(value, schema, where, errors):
    """Append to `errors` a line per violation of `schema` (the keywords in SCHEMA_KEYWORDS) by `value`."""
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is(value, n) for n in names):
            errors.append("%s: expected %s" % (where, " or ".join(names)))
            return errors
    if "enum" in schema and value not in schema["enum"]:
        errors.append("%s: must be one of %s" % (where, ", ".join(json.dumps(x) for x in schema["enum"])))
    if _is(value, "number") and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append("%s: below the minimum %s" % (where, schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            errors.append("%s: above the maximum %s" % (where, schema["maximum"]))
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append("%s: shorter than %d" % (where, schema["minLength"]))
        if len(value) > schema.get("maxLength", len(value)):
            errors.append("%s: longer than %d" % (where, schema["maxLength"]))
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append("%s: does not match %s" % (where, schema["pattern"]))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append("%s: fewer than %d items" % (where, schema["minItems"]))
        if len(value) > schema.get("maxItems", len(value)):
            errors.append("%s: more than %d items" % (where, schema["maxItems"]))
        if isinstance(schema.get("items"), dict):
            for i, v in enumerate(value):
                check_args(v, schema["items"], "%s[%d]" % (where, i), errors)
    if isinstance(value, dict):
        for k in schema.get("required", []):
            if k not in value:
                errors.append("%s: missing %r" % (where, k))
        props, extra = schema.get("properties", {}), schema.get("additionalProperties", True)
        for k, v in value.items():
            if k in props:
                check_args(v, props[k], "%s.%s" % (where, k), errors)
            elif extra is False:
                errors.append("%s: unknown key %r" % (where, k))
            elif isinstance(extra, dict):
                check_args(v, extra, "%s.%s" % (where, k), errors)
    return errors[:20]


# ---- protocol ----

class Rpc(Exception):
    """A JSON-RPC error to send for the request being handled."""

    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code, self.message = code, message


def error_reply(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def tool_result(text, structured=None, is_error=False):
    out = {"content": [{"type": "text", "text": text}]}
    if structured is not None:
        out["structuredContent"] = structured
    if is_error:
        out["isError"] = True
    return out


def run_tool(mod, args, ctx):
    """The tools/call result of one tool: errors of the tool or of its arguments are results with isError, never protocol errors, never an exception."""
    problems = check_args(args, mod.TOOL["inputSchema"], "arguments", [])
    if problems:
        return tool_result("invalid arguments: " + "; ".join(problems), is_error=True)
    try:
        got = mod.call(args, ctx)
    except (ValueError, profile_mod.ProfileError) as e:   # the tool's own message, meant to be read
        return tool_result(str(e) or type(e).__name__, is_error=True)
    except OSError as e:
        return tool_result("%s: %s" % (type(e).__name__, e.strerror or e), is_error=True)
    except Exception as e:   # a defect in the tool: the detail goes to the log, not to the model
        log("tool %s raised %s: %s" % (mod.TOOL["name"], type(e).__name__, e))
        return tool_result("internal error in tool %s (%s); see the server log" % (mod.TOOL["name"], type(e).__name__), is_error=True)
    try:
        text = got if isinstance(got, str) else json.dumps(got, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, RecursionError) as e:
        return tool_result("the tool's result cannot be sent as JSON: %s" % e, is_error=True)
    if len(text.encode("utf-8", "replace")) > MAX_RESULT:
        return tool_result("the result is over %d bytes; ask for less" % MAX_RESULT, is_error=True)
    return tool_result(text, got if isinstance(got, dict) else None)


class Session:
    """The state of one connection: `phase` is new (no initialize yet), initializing (initialize answered), ready (notifications/initialized seen)."""

    def __init__(self, ctx, tools):
        self.ctx, self.tools, self.phase = ctx, tools, "new"

    def initialize(self, params):
        for key, kind in (("protocolVersion", str), ("capabilities", dict), ("clientInfo", dict)):
            if not isinstance(params.get(key), kind):
                raise Rpc(PARAMS, "initialize needs %s as %s" % (key, "a string" if kind is str else "an object"))
        if self.phase != "new":
            raise Rpc(INVALID, "already initialized")
        self.phase = "initializing"
        want = params["protocolVersion"]
        return {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0], "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.ctx.profile["name"], "version": self.ctx.version()}, "instructions": INSTRUCTIONS}

    def request(self, method, params):
        if method == "ping":
            return {}
        if method == "initialize":
            return self.initialize(params)
        if self.phase == "new":
            raise Rpc(INVALID, "not initialized: send initialize first")
        if method == "tools/list":
            if "cursor" in params:
                raise Rpc(PARAMS, "invalid cursor: the list is not paged")
            return {"tools": [{k: m.TOOL[k] for k in TOOL_KEYS if k in m.TOOL} for m in self.tools.values()]}
        if method == "tools/call":
            name, args = params.get("name"), params.get("arguments", {})
            if not isinstance(name, str):
                raise Rpc(PARAMS, "tools/call needs name as a string")
            if not isinstance(args, dict):
                raise Rpc(PARAMS, "arguments must be an object")
            if name not in self.tools:
                raise Rpc(PARAMS, "unknown tool: %s" % name[:100])
            return run_tool(self.tools[name], args, self.ctx)
        raise Rpc(NOT_FOUND, "method not found: %s" % method[:100])

    def handle(self, msg):
        """The reply to one decoded message, or None (a notification, or a response from the client)."""
        if not isinstance(msg, dict):
            return error_reply(None, INVALID, "a request is a JSON object (batches are not supported)")
        rid = msg.get("id") if "id" in msg else None
        id_ok = isinstance(rid, str) or (isinstance(rid, int) and not isinstance(rid, bool))
        if msg.get("jsonrpc") != "2.0":
            return error_reply(rid if id_ok else None, INVALID, 'jsonrpc must be "2.0"')
        if "method" not in msg:
            if "result" in msg or "error" in msg:
                return None   # a reply to a request we never send
            return error_reply(rid if id_ok else None, INVALID, "a request needs a method")
        method, notification = msg["method"], "id" not in msg
        if not isinstance(method, str):
            return error_reply(rid if id_ok else None, INVALID, "method must be a string")
        if notification:
            if method == "notifications/initialized" and self.phase == "initializing":
                self.phase = "ready"
            return None
        if not id_ok:
            return error_reply(None, INVALID, "id must be a string or an integer")
        params = msg.get("params", {})
        try:
            if not isinstance(params, dict):
                raise Rpc(PARAMS, "params must be an object")
            return {"jsonrpc": "2.0", "id": rid, "result": self.request(method, params)}
        except Rpc as e:
            return error_reply(rid, e.code, e.message)
        except Exception as e:
            log("%s raised %s: %s" % (method, type(e).__name__, e))
            return error_reply(rid, INTERNAL, "internal error")


def decode(line):
    """The message in one input line; raises Rpc(PARSE) for text that is not JSON (invalid UTF-8, NaN and Infinity and too deep a nesting included)."""
    def no_constant(name):
        raise ValueError("%s is not JSON" % name)
    try:
        return json.loads(line.decode("utf-8"), parse_constant=no_constant)
    except (ValueError, RecursionError):   # UnicodeDecodeError and JSONDecodeError are ValueErrors
        raise Rpc(PARSE, "parse error: the line is not JSON")


def read_line(rfile):
    """(kind, bytes): ("eof", b""), ("big", b"") for a line over MAX_MESSAGE (skipped up to its newline), else ("line", the line)."""
    line = rfile.readline(MAX_MESSAGE + 1)
    if not line:
        return "eof", b""
    if len(line) > MAX_MESSAGE and not line.endswith(b"\n"):
        while True:
            chunk = rfile.readline(1 << 16)
            if not chunk or chunk.endswith(b"\n"):
                return "big", b""
    return "line", line


def send(wfile, reply):
    try:
        data = json.dumps(reply, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        data = json.dumps(error_reply(reply.get("id") if isinstance(reply.get("id"), (str, int)) else None, INTERNAL, "internal error: reply is not JSON"))
    wfile.write(data.encode("ascii") + b"\n")
    wfile.flush()


def serve(rfile, wfile, ctx, tools=None):
    """Read messages from the binary stream `rfile` until EOF and answer on `wfile`. Returns when the input ends or the output is closed."""
    session = Session(ctx, discover_tools() if tools is None else tools)
    while True:
        kind, line = read_line(rfile)
        if kind == "eof":
            return
        try:
            if kind == "big":
                reply = error_reply(None, INVALID, "message over %d bytes" % MAX_MESSAGE)
            elif not line.strip():
                continue
            else:
                try:
                    msg = decode(line)
                except Rpc as e:
                    reply = error_reply(None, e.code, e.message)
                else:
                    reply = session.handle(msg)
            if reply is not None:
                send(wfile, reply)
        except (BrokenPipeError, ValueError) as e:   # the host closed our stdout (or the stream is closed)
            if isinstance(e, BrokenPipeError) or "closed" in str(e):
                return
            log("dropped a message: %s" % e)
        except Exception as e:   # last resort: nothing a client sends ends the loop
            log("message handling raised %s: %s" % (type(e).__name__, e))


# ---- selftest ----

def selftest():
    import copy
    import io
    import shutil
    import subprocess
    import tempfile
    steps = []

    def ok(cond, what):
        assert cond, what
        steps.append(what)

    # schema validator: the keywords it supports, and non-finite numbers refused
    sch = {"type": "object", "required": ["a"], "additionalProperties": False, "properties": {
        "a": {"type": "integer", "minimum": 1, "maximum": 3}, "b": {"type": "array", "maxItems": 1, "items": {"type": "string", "enum": ["x"]}},
        "c": {"type": "number"}, "d": {"type": ["string", "null"], "maxLength": 2}}}
    good = {"a": 2, "b": ["x"], "c": 1.5, "d": None}
    ok(check_args(good, sch, "args", []) == [], "validator accepts a fitting value")
    for bad, text in [({}, "missing 'a'"), ({"a": True}, "expected integer"), ({"a": 4}, "above the maximum"), ({"a": 1, "z": 1}, "unknown key"), ({"a": 1, "b": ["x", "x"]}, "more than 1"),
                      ({"a": 1, "b": ["y"]}, "must be one of"), ({"a": 1, "c": float("inf")}, "expected number"), ({"a": 1, "d": "abc"}, "longer than"), ([], "expected object")]:
        got = check_args(bad, sch, "args", [])
        ok(any(text in g for g in got), "validator refuses: " + text)
    ok(schema_problems({"type": "object", "properties": {"x": {"oneOf": []}}}) == ["inputSchema.x: unsupported keyword 'oneOf'"], "a schema keyword the validator lacks is caught")

    with tempfile.TemporaryDirectory() as tmp:
        plug, proj = os.path.join(tmp, "plug"), os.path.join(tmp, "proj")
        for d in (plug, os.path.join(proj, ".murmuration"), os.path.join(proj, "__demo__", ".harness")):
            os.makedirs(d)

        def src(**kw):
            return dict(kw, source="selftest 2026-12-17")
        prof = {"name": "demo", "prefix": "demo:", "marker": "__demo__", "store": "__demo__", "scratch": "__tmp__", "resume_brief": "research",
                "other_role": src(budget_usd=1.0, time_min=5),
                "roles": {"worker": {"budget_usd": 2.0, "time_min": 15, "model": "sonnet", "handback_check": "none"}},
                "policy": {"lambda": src(value=9), "cost_model": src(value="phase_a_v0"), "compaction_floor": src(value={"main": 120000, "subagent": 77000}),
                           "restart_overhead_K": src(low=3, high=20)}}

        def put(path, text):
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        put(os.path.join(plug, "profile.json"), json.dumps(prof))
        put(os.path.join(proj, ".murmuration", "policy.json"), json.dumps({"policy": {"lambda": src(value=5)}}))
        harness = os.path.join(proj, "__demo__", ".harness")
        put(os.path.join(harness, "a1.json"), json.dumps({"role": "worker", "B": 2.0, "T": 15.0, "acc": 61.5, "run_open": False}))
        put(os.path.join(harness, "a2.json"), "{broken")
        put(os.path.join(harness, "a1.lock"), "")
        put(os.path.join(proj, "__demo__", "harness.jsonl"), "\n".join([
            "not json", json.dumps({"event": "start", "agent_id": "a1", "name": "worker-1", "type": "demo:worker", "t": "2026-12-17T10:00:00+09:00"}),
            json.dumps({"event": "note", "agent_id": "a1", "name": "worker-1", "type": "demo:worker", "used": 0.5, "frac": 0.25, "active_s": 61.5, "t": "2026-12-17T10:01:00+09:00"}), ""]))

        def tree():
            return sorted((os.path.join(d, n), os.path.getsize(os.path.join(d, n)), os.stat(os.path.join(d, n)).st_mtime_ns) for d, _, ns in os.walk(tmp) for n in ns) + \
                sorted(os.path.join(d, n) for d, ns, _ in os.walk(tmp) for n in ns)
        proj2, bare = os.path.join(tmp, "proj2"), os.path.join(tmp, "bare")   # a project with a malformed override; a project with nothing
        os.makedirs(os.path.join(proj2, ".murmuration"))
        os.makedirs(bare)
        put(os.path.join(proj2, ".murmuration", "policy.json"), "{not json")
        before = tree()
        env = {"PATH": os.environ.get("PATH", ""), "CLAUDE_PLUGIN_ROOT": plug, "CLAUDE_PROJECT_DIR": proj, "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}

        def session(lines, env=env):
            """Run the server as a child over pipes: every line in, EOF, then every line out. Returns (replies, returncode, stderr)."""
            p = subprocess.run([sys.executable, "-I", os.path.abspath(__file__)], input=b"".join(lines), capture_output=True, env=env, cwd=tmp, timeout=120)
            out = []
            for raw in p.stdout.split(b"\n")[:-1] if p.stdout else []:
                rep = json.loads(raw.decode("utf-8"))   # stdout holds protocol messages only: any other line fails here
                assert rep.get("jsonrpc") == "2.0", rep
                out.append(rep)
            assert p.stdout == b"" or p.stdout.endswith(b"\n")
            return out, p.returncode, p.stderr.decode("utf-8", "replace")

        def line(obj):
            return json.dumps(obj).encode("utf-8") + b"\n"

        def req(i, method, **params):
            return line({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        hello = req(1, "initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "selftest", "version": "0"})
        up = line({"jsonrpc": "2.0", "method": "notifications/initialized"})

        def call(i, name, **args):
            return req(i, "tools/call", name=name, arguments=args)
        topo = {"sessions": [{"role": "general-purpose", "n": 20}], "p_sh": {}}
        prices = {"u": 2.0, "r": 0.2, "w": 2.5, "y": 10.0}
        replies, code, err = session([
            req(90, "tools/list"), line({"jsonrpc": "2.0", "id": 91, "method": "ping"}), hello, up, req(92, "initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={}),
            req(2, "tools/list"), call(3, "status"), call(4, "policy_show"), call(5, "cost_predict", topology=topo, prices=prices),
            call(6, "cost_predict", topology={"sessions": []}, prices=prices), call(7, "status", nope=1), call(8, "policy_show", key="no.such"),
            b"{not json\n", b"[]\n", b"\xff\xfe\n", b"\n", b'{"id": 9, "method": "ping"}\n', line({"jsonrpc": "2.0", "id": None, "method": "ping"}), line({"jsonrpc": "2.0", "id": True, "method": "ping"}),
            req(10, "no/such/method"), req(11, "resources/list"), call(12, "no_such_tool"), line({"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": [1]}),
            line({"jsonrpc": "2.0", "id": 14, "method": "tools/call", "params": {"name": "status", "arguments": []}}), line({"jsonrpc": "2.0", "id": 15, "method": "tools/call", "params": {"name": 5}}),
            line({"jsonrpc": "2.0", "method": "notifications/no_such"}), line({"jsonrpc": "2.0", "id": 16, "result": {}}),
            b'{"jsonrpc":"2.0","id":17,"method":"ping","params":{"x":NaN}}\n', b"[" * 200000 + b"\n", b'{"jsonrpc":"2.0","id":18,"method":"ping","x":"' + b"a" * (MAX_MESSAGE + 50) + b'"}\n',
            req(19, "tools/list", cursor="x"), line({"jsonrpc": "2.0", "id": "last", "method": "ping"})])
        ok(code == 0 and "Traceback" not in err, "the child exits 0 at EOF with no traceback (stderr: %s)" % err.strip()[:100])
        by = {r["id"]: r for r in replies if r.get("id") is not None}
        nulls = [r for r in replies if r.get("id") is None]
        ok(by[90]["error"]["code"] == INVALID and by[91]["result"] == {}, "before initialize: tools/list is -32600, ping answers")
        ok(by[1]["result"]["protocolVersion"] == "2025-06-18" and by[1]["result"]["serverInfo"]["name"] == "demo" and "tools" in by[1]["result"]["capabilities"], "initialize negotiates and names the server by the profile")
        names = sorted(t["name"] for t in by[2]["result"]["tools"])
        ok(names == ["cost_predict", "policy_show", "status"], "tools/list names %s" % names)
        ok(all(t["inputSchema"]["type"] == "object" and t["description"] for t in by[2]["result"]["tools"]), "each listed tool has a description and an object schema")
        st = by[3]["result"]["structuredContent"]
        ok(by[3]["result"]["content"][0]["type"] == "text" and not by[3]["result"].get("isError"), "tools/call status answers")
        ok(st["agents"][0]["agent_id"] == "a1" and st["agents"][0]["spent_usd"] == 0.5 and st["agents"][0]["budget_usd"] == 2.0 and st["agents"][0]["role"] == "worker"
           and st["total_spent_usd"] == 0.5 and st["overridden"] == {"lambda": "selftest 2026-12-17"} and len(st["agents"]) == 1, "status: spend per agent from the hook's state and log, and the overridden keys")
        po = by[4]["result"]["structuredContent"]
        ok(po["policy"]["lambda"]["value"] == 5 and po["policy"]["cost_model"]["value"] == "phase_a_v0" and po["overridden"] == {"lambda": "selftest 2026-12-17"}, "policy_show: the merged policy with sources")
        cp = by[5]["result"]["structuredContent"]
        from cost_model import predict as predict_mod
        want = predict_mod.predict(topo, profile_mod.load_profile(plug, proj)[0]["policy"], prices)
        ok(cp["model"] == "phase_a_v0" and abs(cp["total"]["usd"] - want.total["usd"]) < 1e-9 and cp["per_session"][0]["n_calls"] == 20 and cp["interval"] is not None
           and abs(cp["per_session"][0]["usd"] - want.per_session[0].usd) < 1e-9, "cost_predict equals cost_model.predict for the topology")
        ok(by[6]["result"]["isError"] and by[7]["result"]["isError"] and by[8]["result"]["isError"], "bad tool arguments are tool errors (isError), not protocol errors")
        ok(sorted(r["error"]["code"] for r in nulls) == [PARSE] * 4 + [INVALID] * 4 and by[9]["error"]["code"] == INVALID,
           "unparsable line, bad UTF-8, NaN, deep nesting: -32700; a batch, a null id, a boolean id, an oversize line: -32600 with id null; a request without jsonrpc: -32600 with its id (%s)" % sorted(r["error"]["code"] for r in nulls))
        ok(by[10]["error"]["code"] == NOT_FOUND and by[11]["error"]["code"] == NOT_FOUND, "an unknown method is -32601 with its id")
        ok(by[12]["error"]["code"] == PARAMS and by[13]["error"]["code"] == PARAMS and by[14]["error"]["code"] == PARAMS and by[15]["error"]["code"] == PARAMS and by[19]["error"]["code"] == PARAMS,
           "an unknown tool and bad params are -32602")
        ok(by["last"]["result"] == {} and 16 not in by, "the server still answers after every malformed line; a notification and a client reply get no answer")
        # a second initialize was refused, an unsupported version is answered with ours
        ok(by[92]["error"] == {"code": INVALID, "message": "already initialized"}, "a second initialize is refused")
        r2, code2, _ = session([req(1, "initialize", protocolVersion="1999-01-01", capabilities={}, clientInfo={}), req(2, "initialize", protocolVersion=5, capabilities={}, clientInfo={})])
        ok(code2 == 0 and r2[0]["result"]["protocolVersion"] == PROTOCOLS[0] and r2[1]["error"]["code"] == PARAMS, "an unknown protocol version gets the newest we speak; a bad initialize is -32602")
        # a project whose override is malformed: the tool says so, the server stays up
        r3, code3, _ = session([hello, up, call(2, "policy_show"), call(3, "status"), req(4, "ping")], env=dict(env, CLAUDE_PROJECT_DIR=proj2))
        ok(code3 == 0 and r3[1]["result"]["isError"] and "policy.json" in r3[1]["result"]["content"][0]["text"] and r3[2]["result"]["isError"] and r3[3]["result"] == {}, "a malformed project override is a tool error naming the file")
        # no lab, no state: status reports none and is not an error
        r4, _, _ = session([hello, up, call(2, "status")], env=dict(env, CLAUDE_PROJECT_DIR=bare))
        ok(not r4[1]["result"].get("isError") and r4[1]["result"]["structuredContent"]["agents"] == [] and r4[1]["result"]["structuredContent"]["lab_root"] is None, "status without a lab lists no agents")
        # the server wrote nothing
        ok(tree() == before, "no file or folder was created or changed by any session")
        # a failed start: no profile
        r5 = subprocess.run([sys.executable, "-I", os.path.abspath(__file__)], input=b"", capture_output=True, env=dict(env, CLAUDE_PLUGIN_ROOT=os.path.join(tmp, "nowhere")), timeout=60)
        ok(r5.returncode == 2 and r5.stdout == b"" and b"profile.json" in r5.stderr, "a missing profile stops the server at start with exit 2, a message on stderr and nothing on stdout")

        # a module dropped into a temporary copy of mcp_tools adds a tool; a broken one is skipped
        copy_dir = os.path.join(tmp, "tools_copy")
        shutil.copytree(os.path.join(HERE, "mcp_tools"), copy_dir, ignore=shutil.ignore_patterns("__pycache__"))
        put(os.path.join(copy_dir, "echo.py"), 'TOOL = {"name": "echo", "description": "Echo the text.", "inputSchema": {"type": "object", "required": ["text"], "properties": {"text": {"type": "string", "maxLength": 20}}}}\n'
                                                'def call(args, ctx):\n    return {"text": args["text"], "server": ctx.profile["name"]}\n')
        put(os.path.join(copy_dir, "broken.py"), "def (:\n")
        put(os.path.join(copy_dir, "oneof.py"), 'TOOL = {"name": "oneof", "description": "x", "inputSchema": {"type": "object", "properties": {"a": {"oneOf": []}}}}\ndef call(a, c):\n    return {}\n')
        put(os.path.join(copy_dir, "boom.py"), 'TOOL = {"name": "boom", "description": "Raises.", "inputSchema": {"type": "object"}}\ndef call(a, c):\n    raise KeyError("secret detail")\n')
        put(os.path.join(copy_dir, "zz_dup.py"), 'TOOL = {"name": "echo", "description": "second", "inputSchema": {"type": "object"}}\ndef call(a, c):\n    return {}\n')
        found = discover_tools(copy_dir)
        ok(sorted(found) == ["boom", "cost_predict", "echo", "policy_show", "status"], "a module dropped in a temp copy adds a tool; broken, unsupported-schema and duplicate-name modules are skipped (%s)" % sorted(found))
        ok(sorted(discover_tools()) == names, "the shipped folder is unchanged by that")
        rin = io.BytesIO(hello + up + call(2, "echo", text="hi") + call(3, "echo", text="x" * 30) + call(4, "boom") + req(5, "tools/list"))
        rout = io.BytesIO()
        serve(rin, rout, Context(plug, None, proj), found)
        got = [json.loads(x) for x in rout.getvalue().split(b"\n") if x]
        ok(got[1]["result"]["structuredContent"] == {"text": "hi", "server": "demo"} and got[2]["result"]["isError"] and got[3]["result"]["isError"] and "secret" not in json.dumps(got[3])
           and len(got[4]["result"]["tools"]) == 5, "the dropped-in tool answers, validates its input, and a tool that raises is an isError result that leaks no detail")
    print("PASS mcp_server (%d checks)" % len(steps))
    for s in steps:
        print("  ok  " + s)


def _utf8_stdio():
    """stderr is UTF-8 on every OS, whatever the locale (`python -I` ignores PYTHONIOENCODING); stdin and stdout are used as bytes."""
    try:
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    except (AttributeError, ValueError, OSError):
        pass


def main():
    _utf8_stdio()
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        return 0
    if sys.argv[1:]:
        log("usage: mcp_server.py [--selftest]")
        return 2
    try:
        ctx = context_from_env()
    except (profile_mod.ProfileError, OSError) as e:
        log("cannot start: %s" % e)
        return 2
    out = os.fdopen(os.dup(1), "wb")   # the protocol's own copy of stdout
    os.dup2(2, 1)                      # fd 1 and sys.stdout now lead to stderr
    sys.stdout = sys.stderr
    tools = discover_tools()
    log("serving %s with %d tools: %s" % (ctx.profile["name"], len(tools), ", ".join(sorted(tools))))
    try:
        serve(sys.stdin.buffer, out, ctx, tools)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
