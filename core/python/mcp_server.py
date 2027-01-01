#!/usr/bin/env python3
"""A Model Context Protocol server over stdio for a Murmuration-family plugin (Python standard library only).

    python3 -I mcp_server.py             serve: one JSON-RPC 2.0 message per line on stdin, one per line on stdout, logs on stderr
    python3 -I mcp_server.py --selftest  drive a real stdio session against a temporary plugin and project; exit 1 on a failure

Protocol (MCP 2025-11-25, which also answers 2025-06-18, 2025-03-26 and 2024-11-05): `initialize` (the client's version when we support it, else our newest),
`notifications/initialized`, `ping`, `tools/list`, `tools/call`. The `tools` capability is declared, without `listChanged`; the list is read once at start.
Errors: -32700 text that is not JSON, -32600 not a valid request (a batch too: no batching), -32601 unknown method, -32602 bad params or an unknown tool,
-32603 a defect of ours. A tool that fails, and arguments that do not fit its schema, come back as a result with `isError: true` (the model can read those).
A notification is never answered. A request before `initialize` gets -32600, except `ping`.

The server is read-only except for the two ledger tools, `ledger_predict` and `ledger_close`, each of which appends records to the lab's ledger (and, for a drift notice, files it where the profile says): every other tool opens no file for writing and creates no folder. It never exits on bad input: a line it cannot use gets an error and the next line is read.
Bounds: a line over MAX_MESSAGE bytes is skipped to its newline and answered with -32600; a tool result over MAX_RESULT bytes is a tool error; a file a tool reads has its own cap.
stdout carries protocol messages only: at start fd 1 is moved to stderr for everything else (a stray print, a child process), and the protocol keeps a private copy.

Tools are the modules of `mcp_tools/` beside this file (one file, one tool): each exports TOOL = {name, description, inputSchema[, title, annotations]} and `call(args, ctx)`
returning a dict. See mcp_tools/__init__.py. `ctx` is a Context: plugin_root, data_dir, project_root, profile (the plugin's), merged() and lab_root().
The plugin root is $CLAUDE_PLUGIN_ROOT, else $PLUGIN_ROOT, else the folder above this script; the server's name is the profile's `name`.
The project root is the first file:// root of the client's `roots/list` (asked after `initialized` when the client declares the `roots` capability; the answer is handled when it comes),
else $CLAUDE_PROJECT_DIR (a value that still contains "${" is unset), else the working directory. Every file is read through profile.read_capped: regular files only, capped.
"""
import sys

sys.dont_write_bytecode = True   # leave no __pycache__ in a plugin tree
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)   # `python3 -I` does not put the script's folder on the path
import profile as profile_mod  # noqa: E402
import handback  # noqa: E402  (the hooks' lab_root: one place that finds the lab)

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")   # newest first
MAX_MESSAGE = 1 << 20      # bytes of one input line
MAX_RESULT = 1 << 18       # bytes of one tool result, as text
MAX_FILE = 1 << 20         # bytes of a JSON file the context reads
TOOL_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TOOL_KEYS = ("name", "title", "description", "inputSchema", "annotations")
SCHEMA_KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "enum", "minimum", "maximum", "minLength", "maxLength",
                   "minItems", "maxItems", "pattern", "description", "title", "default"}
INSTRUCTIONS = "Tools of this plugin: spend per agent and the last cost prediction against its actuals, the merged policy with the source and the file of each value, the cost model's prediction for a topology, and the prediction ledger (`ledger_predict` before a level, `ledger_close` after it: the only tools that write, one appended line each)."

PARSE, INVALID, NOT_FOUND, PARAMS, INTERNAL = -32700, -32600, -32601, -32602, -32603


def log(text):
    try:
        sys.stderr.write("mcp_server: %s\n" % str(text)[:2000])
        sys.stderr.flush()
    except (OSError, ValueError):
        pass


# ---- context ----

class Context:
    """What a tool is given: plugin_root, data_dir (None when the host gives none; the server writes nowhere), project_root, profile (the plugin's own, read once)."""

    def __init__(self, plugin_root, data_dir, project_root):
        self.plugin_root = os.path.abspath(plugin_root)
        self.data_dir = os.path.abspath(data_dir) if data_dir else None
        self.project_root = os.path.abspath(project_root)
        path = os.path.join(self.plugin_root, "profile.json")
        self.profile = profile_mod.validate_profile(profile_mod.read_json(path, MAX_FILE), path)

    def set_project_root(self, path):
        self.project_root = os.path.abspath(path)

    def inside(self, root, path):
        """Whether `path`, symlinks resolved, is `root` or below it (resolved too): a file that is not is not read."""
        rr, rp = os.path.realpath(root), os.path.realpath(path)
        return rp == rr or rp.startswith(rr.rstrip(os.sep) + os.sep)

    def merged(self, files=None):
        """(profile, overridden) of profile.load_profile, which fills `files`: the policy files are read afresh (they change while the server runs).
        A project override that resolves outside the project root is not read."""
        opath = os.path.join(self.project_root, profile_mod.OVERRIDE_PATH)
        if os.path.lexists(opath) and not self.inside(self.project_root, opath):
            raise profile_mod.ProfileError("%s resolves outside the project; not read" % opath)
        return profile_mod.load_profile(self.plugin_root, self.project_root, files)

    def lab_root(self):
        """The folder the hooks would call the lab for this project (handback.lab_root, so the two cannot differ), or None. handback writes a note into a lab when its own profile
        reader cannot read the profile, so that is refused here first: this server writes nothing."""
        hp = handback.hook_profile()
        if hp["problem"] or os.path.abspath(os.environ.get("CLAUDE_PLUGIN_ROOT", "")) != self.plugin_root:
            raise profile_mod.ProfileError("the hooks' profile reader does not read %s (%s): the lab is not looked up" % (self.plugin_root, hp["cause"] or "CLAUDE_PLUGIN_ROOT differs"))
        return handback.lab_root({"cwd": self.project_root})

    def version(self):
        for rel in (os.path.join(".claude-plugin", "plugin.json"), "plugin.json"):
            try:
                v = profile_mod.read_json(os.path.join(self.plugin_root, rel), MAX_FILE).get("version")
            except (profile_mod.ProfileError, AttributeError):
                continue
            if isinstance(v, str) and v:
                return v
        return "0.0.0"


def context_from_env():
    root = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.environ.get("PLUGIN_ROOT") or os.path.dirname(HERE)
    os.environ["CLAUDE_PLUGIN_ROOT"] = os.path.abspath(root)   # the hooks' profile reader (handback) looks only here
    data = os.environ.get("CLAUDE_PLUGIN_DATA") or os.environ.get("PLUGIN_DATA") or None
    project = os.environ.get("CLAUDE_PROJECT_DIR") or ""
    return Context(root, data, project if project and "${" not in project else os.getcwd())   # an unexpanded placeholder is not a folder


def file_uri_path(uri):
    """The absolute local folder a file:// URI names, or None (another scheme, a remote host, a relative or empty path)."""
    from urllib.parse import unquote, urlsplit
    if not isinstance(uri, str) or not uri.startswith("file://"):
        return None
    parts = urlsplit(uri)
    path = unquote(parts.path)
    if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
        path = path[1:]
    if parts.netloc not in ("", "localhost") or "\0" in path or not os.path.isabs(path):
        return None
    return path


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
        except BaseException as e:   # a module may fail in any way, SystemExit included; none may stop the server
            if isinstance(e, KeyboardInterrupt):
                raise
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
    except BaseException as e:   # a defect in the tool (SystemExit too): the detail goes to the log, not to the model
        if isinstance(e, KeyboardInterrupt):
            raise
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
        self.roots_capable, self.roots_pending, self.roots_asked = False, None, 0
        self.outgoing = []   # messages for the client that the handling of an input line produced (a roots/list request); the loop sends them

    def initialize(self, params):
        for key, kind in (("protocolVersion", str), ("capabilities", dict), ("clientInfo", dict)):
            if not isinstance(params.get(key), kind):
                raise Rpc(PARAMS, "initialize needs %s as %s" % (key, "a string" if kind is str else "an object"))
        if self.phase != "new":
            raise Rpc(INVALID, "already initialized")
        self.phase = "initializing"
        self.roots_capable = isinstance(params["capabilities"].get("roots"), dict)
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

    def ask_roots(self):
        if self.roots_capable:
            self.roots_asked += 1
            self.roots_pending = "roots-%d" % self.roots_asked   # a newer question replaces an unanswered one
            self.outgoing.append({"jsonrpc": "2.0", "id": self.roots_pending, "method": "roots/list"})

    def on_response(self, rid, msg):
        """The client's answer to our roots/list: the first file:// root that is a folder becomes the project root. An error, or anything else, leaves the root as it was."""
        if rid is None or rid != self.roots_pending:
            return
        self.roots_pending = None
        result = msg.get("result")
        for root in (result.get("roots") if isinstance(result, dict) and isinstance(result.get("roots"), list) else [])[:50]:
            path = file_uri_path(root.get("uri")) if isinstance(root, dict) else None
            if path and os.path.isdir(path):
                self.ctx.set_project_root(path)
                return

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
                self.on_response(rid, msg)
                return None
            return error_reply(rid if id_ok else None, INVALID, "a request needs a method")
        method, notification = msg["method"], "id" not in msg
        if not isinstance(method, str):
            return error_reply(rid if id_ok else None, INVALID, "method must be a string")
        if notification:
            if method == "notifications/initialized" and self.phase == "initializing":
                self.phase = "ready"
                self.ask_roots()
            elif method == "notifications/roots/list_changed" and self.phase == "ready":
                self.ask_roots()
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
            while session.outgoing:
                send(wfile, session.outgoing.pop(0))
        except (BrokenPipeError, ValueError) as e:   # the host closed our stdout (or the stream is closed)
            if isinstance(e, BrokenPipeError) or "closed" in str(e):
                return
            log("dropped a message: %s" % e)
        except Exception as e:   # last resort: nothing a client sends ends the loop
            log("message handling raised %s: %s" % (type(e).__name__, e))


# ---- selftest ----

def selftest():
    import build_manifest
    import copy
    import io
    import shutil
    import subprocess
    import tempfile
    import time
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
                "policy": {"lambda": src(value=9), "cost_model": src(value="cache_rule_v0"), "compaction_floor": src(value={"main": 120000, "subagent": 77000}),
                           "restart_overhead_K": src(low=3, high=20),
                           "calibrated_as": src(value={"implementer": src(value="general-purpose", basis="measured"), "scout": src(value="Plan", basis="unmeasured")})}}

        home = os.path.join(tmp, "home")   # empty: the developer's own policy file changes no result, in this process or a child
        os.makedirs(home)
        os.environ.update(HOME=home, USERPROFILE=home)

        def put(path, text):
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        put(os.path.join(plug, "profile.json"), json.dumps(prof))
        put(os.path.join(proj, ".murmuration", "policy.json"), json.dumps({"policy": {"lambda": src(value=5)}}))
        harness = os.path.join(proj, "__demo__", ".harness")
        keys = ("role", "B", "T", "base", "base_recorded", "acc", "run_start", "run_open", "last_seen", "k", "raises_done", "stops", "ceil_req", "brief_read", "warned")   # a whole state of 0.5.0, in its order
        put(os.path.join(harness, "a1.json"), json.dumps(dict(dict.fromkeys(keys, 0), role="worker", B=2.0, T=15.0, acc=61.5, run_start=0.0, last_seen=0.0, run_open=False, brief_read=True, warned=False)))
        put(os.path.join(harness, "a2.json"), "{broken")
        put(os.path.join(harness, "a1.scan.json"), json.dumps({"off": 7, "pad": "x" * (1 << 17)}))   # the budget hook's scan file beside the state: over the state cap, and no agent of its own
        put(os.path.join(harness, "a1.lock"), "")
        put(os.path.join(proj, "__demo__", "harness.jsonl"), "\n".join([
            "not json", json.dumps({"event": "start", "agent_id": "a1", "name": "worker-1", "type": "demo:implementer", "t": "2026-12-17T10:00:00+09:00"}),
            json.dumps({"event": "note", "agent_id": "a1", "name": "worker-1", "type": "demo:implementer", "used": 0.5, "frac": 0.25, "active_s": 61.5, "t": "2026-12-17T10:01:00+09:00"}), ""]))

        put(os.path.join(proj, "__demo__", "agents.jsonl"), "\n".join([
            json.dumps({"id": "a1", "name": "worker-1", "role": "worker", "leaf": "work/c/x.md", "ts": "2026-12-17T10:00:00+09:00"}), "{half a line",
            json.dumps({"id": "a2", "name": "scout-2", "role": "scout", "leaf": None, "ts": "2026-12-17T10:02:00+09:00"}),
            json.dumps({"id": "a3", "name": "worker-3", "role": "worker", "leaf": None, "ts": "2026-12-17T10:03:00+09:00"}),
            json.dumps({"id": "a2", "name": "scout-two", "role": "scout", "leaf": "work/c/y.md", "ts": "2026-12-17T10:02:00+09:00"}), ""]))   # a2 again: the registry's completing line

        def tree():
            return sorted((os.path.join(d, n), os.path.getsize(os.path.join(d, n)), os.stat(os.path.join(d, n)).st_mtime_ns) for d, _, ns in os.walk(tmp) for n in ns) + \
                sorted(os.path.join(d, n) for d, ns, _ in os.walk(tmp) for n in ns)
        proj2, bare = os.path.join(tmp, "proj2"), os.path.join(tmp, "bare")   # a project with a malformed override; a project with nothing
        os.makedirs(os.path.join(proj2, ".murmuration"))
        os.makedirs(bare)
        put(os.path.join(proj2, ".murmuration", "policy.json"), "{not json")
        # unusual files, made before the snapshot so that "nothing was written" covers every session below
        outside = os.path.join(tmp, "outside.json")   # valid content, but outside every project
        put(outside, json.dumps({"role": "worker", "B": 1, "T": 1}))
        put(os.path.join(tmp, "outside.jsonl"), json.dumps({"agent_id": "evil", "used": 9.0}) + "\n")
        big = os.path.join(tmp, "big.json")
        put(big, "{" + ",".join('"k%d":1' % i for i in range(70000)) + "}")
        special = {}
        if os.name == "posix":
            def lab_in(name):
                d = os.path.join(tmp, name)
                os.makedirs(os.path.join(d, "__demo__", ".harness"))
                return d

            def override_in(name):
                d = os.path.join(tmp, name)
                os.makedirs(os.path.join(d, ".murmuration"))
                return d, os.path.join(d, ".murmuration", "policy.json")
            d, f = override_in("ov_fifo")
            os.mkfifo(f)
            special["a FIFO"] = d
            d, f = override_in("ov_dir")
            os.makedirs(f)
            special["a directory"] = d
            d, f = override_in("ov_zero")
            os.symlink("/dev/zero", f)
            special["a symlink to /dev/zero"] = d
            d, f = override_in("ov_out")
            os.symlink(outside, f)
            special["a symlink out of the project"] = d
            lab_fifo, lab_dir, lab_esc = lab_in("lab_fifo"), lab_in("lab_dir"), lab_in("lab_esc")
            os.mkfifo(os.path.join(lab_fifo, "__demo__", "harness.jsonl"))
            os.makedirs(os.path.join(lab_dir, "__demo__", ".harness", "x.json"))
            os.symlink(outside, os.path.join(lab_dir, "__demo__", ".harness", "evil.json"))
            os.symlink(os.path.join(tmp, "outside.jsonl"), os.path.join(lab_esc, "__demo__", "harness.jsonl"))
        before = tree()
        env = {"PATH": os.environ.get("PATH", ""), "CLAUDE_PLUGIN_ROOT": plug, "CLAUDE_PROJECT_DIR": proj, "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
               "MURMURATION_EXE": build_manifest.host_binary(build_manifest.PLUGIN_ROOT), "HOME": home, "USERPROFILE": home}

        def session(lines, env=env, script=None):
            """Run the server as a child over pipes: every line in, EOF, then every line out. Returns (replies, returncode, stderr)."""
            p = subprocess.run([sys.executable, "-I", script or os.path.abspath(__file__)], input=b"".join(lines), capture_output=True, env=env, cwd=tmp, timeout=60)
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
            call(30, "registry_list"), call(31, "registry_list", limit=1, role="worker"), call(32, "registry_list", limit=0), call(33, "registry_list", role="none"),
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
        ok(names == ["cost_predict", "ledger_close", "ledger_predict", "policy_show", "registry_list", "status"], "tools/list names %s" % names)
        ok(all(t["inputSchema"]["type"] == "object" and t["description"] for t in by[2]["result"]["tools"]), "each listed tool has a description and an object schema")
        st = by[3]["result"]["structuredContent"]
        ok(by[3]["result"]["content"][0]["type"] == "text" and not by[3]["result"].get("isError"), "tools/call status answers")
        a1 = st["agents"][0]
        ok(len(st["agents"]) == 1 and (a1["agent_id"], a1["role"], a1["usd"], a1["limit_usd"], a1["fraction"], a1["tokens"], a1["cost_from"]) == ("a1", "worker", 0.5, 2.0, 0.25, None, "harness.jsonl")
           and st["totals"]["usd"] == 0.5 and st["totals"]["agents_without_tokens"] == 1 and st["overridden"] == {"lambda": "selftest 2026-12-17"}, "status: each agent as the query answers it, and the overridden keys")
        gone, _, _ = session([hello, up, call(2, "status")], env=dict(env, MURMURATION_EXE=os.path.join(tmp, "none")))
        none = gone[1]["result"]["structuredContent"]
        ok(none["agents"] is None and "totals" not in none and none["unavailable"], "status without the binary says it has no figures: nothing reads as nothing spent")
        po = by[4]["result"]["structuredContent"]
        ok(po["policy"]["lambda"]["value"] == 5 and po["policy"]["cost_model"]["value"] == "cache_rule_v0" and po["overridden"] == {"lambda": "selftest 2026-12-17"}, "policy_show: the merged policy with sources")
        rl = by[30]["result"]["structuredContent"]
        ok([a["id"] for a in rl["agents"]] == ["a1", "a2", "a3"] and rl["agents"][0]["leaf"] == "work/c/x.md" and rl["agents"][1]["leaf"] == "work/c/y.md" and rl["agents"][1]["name"] == "scout-two" and rl["count"] == 3 and not rl["truncated"],
           "registry_list: the agents in the order of their first line, a half line left out, the last line of an id counting")
        r1 = by[31]["result"]["structuredContent"]
        ok([a["id"] for a in r1["agents"]] == ["a3"] and r1["count"] == 2 and r1["truncated"] and by[33]["result"]["structuredContent"]["agents"] == [] and by[32]["result"]["isError"],
           "registry_list: limit keeps the newest, role filters, limit 0 is refused")
        cp = by[5]["result"]["structuredContent"]
        from cost_model import predict as predict_mod
        want = predict_mod.predict(topo, profile_mod.load_profile(plug, proj)[0]["policy"], prices)
        ok(cp["model"] == "cache_rule_v0" and abs(cp["total"]["usd"] - want.total["usd"]) < 1e-9 and cp["per_session"][0]["n_calls"] == 20 and cp["interval"] is not None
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
        # catches: policy_show naming another file than the one that set a value (a role's too), or a broken global file passed over in silence
        own = os.path.join(tmp, "own")
        mine = os.path.join(own, ".config", "murmuration", "policy.json")
        os.makedirs(os.path.dirname(mine))
        put(mine, json.dumps({"policy": {"lambda": src(value=2), "restart_overhead_K": src(low=1, high=2), "calibrated_as": src(value={"cook": src(value="Plan", basis="unmeasured")})}}))
        shown = lambda: session([hello, up, call(2, "policy_show")], env=dict(env, HOME=own, USERPROFILE=own))[0][1]["result"]
        got = shown()["structuredContent"]
        theirs, shipped = os.path.join(proj, ".murmuration", "policy.json"), os.path.join(plug, "profile.json")
        ok(got["files"] == {"lambda": theirs, "restart_overhead_K": mine, "calibrated_as": {"cook": mine, "implementer": shipped, "scout": shipped}, "cost_model": shipped, "compaction_floor": shipped}
           and got["policy"]["lambda"]["value"] == 5 and got["policy"]["restart_overhead_K"]["low"] == 1, "policy_show names the file behind each value, the global one below the project's (%s)" % got["files"])
        put(mine, "{not json")
        got = shown()
        ok(got["isError"] and mine in got["content"][0]["text"] and "not valid JSON" in got["content"][0]["text"], "a malformed global file is a tool error naming it")
        # the ledger: predict a level, let the spend state show agents, close it inside and outside the interval; a second close is refused; status shows the last pair
        proj3 = os.path.join(tmp, "proj3")
        os.makedirs(os.path.join(proj3, "__demo__"))
        env3 = dict(env, CLAUDE_PROJECT_DIR=proj3)
        topo3 = {"sessions": [{"role": "implementer", "n": 40, "label": "w-1"}]}
        lp = lambda level: [hello, up, call(2, "ledger_predict", level=level, topology=topo3, prices=prices)]   # noqa: E731
        r6, _, _ = session(lp("A") + [call(3, "ledger_predict", level="A", topology=topo3, prices=prices), call(4, "ledger_close", level="nope")], env=env3)
        rp = r6[1]["result"]["structuredContent"]
        ok(rp["recorded"] and rp["model"].startswith("cache_rule_v0+sha256:") and rp["interval"][0] < rp["interval"][1] and r6[2]["result"]["isError"] and "already predicted" in r6[2]["result"]["content"][0]["text"]
           and r6[3]["result"]["isError"], "ledger_predict records the model's prediction once per level; a second predict and a close with no prediction are tool errors")
        lo3, hi3 = rp["compared"]["interval"]
        r7, _, _ = session([hello, up, call(2, "status")], env=env3)
        st3 = r7[1]["result"]["structuredContent"]["ledger"]["last"]
        ok(st3["level"] == "A" and st3["closed"] is False and st3["predicted_usd"] == rp["predicted_usd"], "status shows the open prediction")
        put(os.path.join(proj3, "__demo__", "harness.jsonl"), "\n".join([json.dumps({"event": "start", "agent_id": "w1", "name": "w-1", "type": "demo:implementer", "t": "2099-01-01T00:00:00+00:00"}),
                                                                      json.dumps({"event": "end", "agent_id": "w1", "name": "w-1", "type": "demo:implementer", "used": hi3 * 3, "t": "2099-01-01T00:01:00+00:00"}), ""]))
        r8, _, _ = session([hello, up, call(2, "ledger_close", level="A"), call(3, "ledger_close", level="A"), call(4, "status")], env=env3)
        rc = r8[1]["result"]["structuredContent"]
        ok(rc["closed"] and rc["inside"] is False and rc["drift"]["side"] == "above" and rc["drift"]["channel"] in ("ledger", "puzzle") and rc["per_agent"][0]["agent_id"] == "w1" and not rc["missing_agents"] and rc["errors"] == [],
           "ledger_close takes the actual from the spend state and raises a drift notice above the interval")
        ok(r8[2]["result"]["isError"] and "already closed" in r8[2]["result"]["content"][0]["text"], "a level closes once")
        last3 = r8[3]["result"]["structuredContent"]["ledger"]["last"]
        ok(last3["closed"] and last3["inside"] is False and last3["actual_usd"] == round(hi3 * 3, 6) and last3["drift"], "status shows the last prediction against its actuals and the drift")
        ok(len(open(os.path.join(proj3, "__demo__", "ledger.jsonl"), encoding="utf-8").read().splitlines()) == 2, "the ledger holds one predict and one close line")

        # plugin role names: predicted through the policy's `calibrated_as`, unmapped roles name the key, a project override remaps without a rebuild, predict -> close -> drift end to end
        rI, _, _ = session([hello, up, call(2, "cost_predict", topology={"sessions": [{"role": "implementer", "n": 40}]}, prices=prices), call(3, "cost_predict", topology={"sessions": [{"role": "general-purpose", "n": 40}]}, prices=prices),
                            call(4, "cost_predict", topology={"sessions": [{"role": "cook", "n": 4}]}, prices=prices), call(5, "policy_show", key="calibrated_as")], env=env)
        pi, pg = rI[1]["result"]["structuredContent"], rI[2]["result"]["structuredContent"]
        ok(pi["total"] == pg["total"] and pi["per_session"][0]["role"] == "implementer" and (pi["per_session"][0]["calibrated_as"], pi["per_session"][0]["basis"]) == ("general-purpose", "measured"),
           "cost_predict predicts an implementer as the calibration role the policy maps it to, and says so")
        ok(rI[3]["result"]["isError"] and "calibrated_as" in rI[3]["result"]["content"][0]["text"] and "'cook'" in rI[3]["result"]["content"][0]["text"], "an unmapped role is an error that names the policy key")
        pk = rI[4]["result"]["structuredContent"]
        ok(set(pk["policy"]["calibrated_as"]["value"]) == {"implementer", "scout"} and pk["policy"]["calibrated_as"]["source"] == "selftest 2026-12-17", "policy_show shows the role mapping with its source")
        proj6 = os.path.join(tmp, "proj6")
        os.makedirs(os.path.join(proj6, "__demo__"))
        os.makedirs(os.path.join(proj6, ".murmuration"))
        put(os.path.join(proj6, ".murmuration", "policy.json"), json.dumps({"policy": {"calibrated_as": src(value={"cook": src(value="Plan", basis="unmeasured")})}}))
        env6 = dict(env, CLAUDE_PROJECT_DIR=proj6)
        rO, _, _ = session([hello, up, call(2, "cost_predict", topology={"sessions": [{"role": "cook", "n": 4}, {"role": "implementer", "n": 4}]}, prices=prices), call(3, "policy_show", key="calibrated_as")], env=env6)
        po = rO[1]["result"]["structuredContent"]["per_session"]
        ok([x["calibrated_as"] for x in po] == ["Plan", "general-purpose"], "a project override adds a role to the mapping and keeps the profile's other roles, with no rebuild")
        ok(set(rO[2]["result"]["structuredContent"]["policy"]["calibrated_as"]["value"]) == {"cook", "implementer", "scout"}, "policy_show shows the merged mapping")
        topo6 = {"sessions": [{"role": "implementer", "n": 40, "label": "w-1"}, {"role": "scout", "n": 10, "label": "scout", "tracked": False}]}
        r11, _, _ = session([hello, up, call(2, "ledger_predict", level="A", topology=topo6, prices=prices)], env=env6)
        rq = r11[1]["result"]["structuredContent"]
        ok(rq["recorded"] and rq["calibration"]["implementer"]["basis"] == "measured" and rq["calibration"]["scout"] == {"value": "Plan", "basis": "unmeasured", "source": "selftest 2026-12-17"}, "ledger_predict records the resolved mapping and each label")
        put(os.path.join(proj6, "__demo__", "harness.jsonl"), "\n".join([json.dumps({"event": "start", "agent_id": "w1", "name": "w-1", "type": "demo:implementer", "t": "2099-01-01T00:00:00+00:00"}),
                                                                      json.dumps({"event": "end", "agent_id": "w1", "name": "w-1", "type": "demo:implementer", "used": rq["compared"]["interval"][1] * 3, "t": "2099-01-01T00:01:00+00:00"}), ""]))
        r12, _, _ = session([hello, up, call(2, "ledger_close", level="A")], env=env6)
        rc6 = r12[1]["result"]["structuredContent"]
        ok(rc6["closed"] and rc6["inside"] is False and rc6["drift"]["side"] == "above", "predict -> close -> drift runs end to end with plugin role names")
        mp = rq["model"]
        pp2 = os.path.join(tmp, "proj6b")
        os.makedirs(os.path.join(pp2, "__demo__"))
        r13, _, _ = session([hello, up, call(2, "ledger_predict", level="A", topology=topo6, prices=prices)], env=dict(env, CLAUDE_PROJECT_DIR=pp2))
        ok(r13[1]["result"]["structuredContent"]["model"] == mp, "the model version does not depend on the role mapping (it is policy)")

        # a ledger every line of which is bad is reported with its count; a symlinked ledger is refused by status and by the writers
        proj4 = os.path.join(tmp, "proj4")
        os.makedirs(os.path.join(proj4, "__demo__"))
        env4 = dict(env, CLAUDE_PROJECT_DIR=proj4)
        put(os.path.join(proj4, "__demo__", "ledger.jsonl"), "garbage\n{\"kind\":\n[1]\n")
        r9, _, _ = session([hello, up, call(2, "status")], env=env4)
        l4 = r9[1]["result"]["structuredContent"]["ledger"]
        ok(l4["bad_lines"] == 3 and l4["last"] is None and "All 3 lines" in l4["notice"], "status counts the bad lines and says so when every line is bad")
        if hasattr(os, "symlink"):
            proj5 = os.path.join(tmp, "proj5")
            os.makedirs(os.path.join(proj5, "__demo__"))
            put(os.path.join(tmp, "aside.jsonl"), "")
            os.symlink(os.path.join(tmp, "aside.jsonl"), os.path.join(proj5, "__demo__", "ledger.jsonl"))
            r10, _, _ = session([hello, up, call(2, "status"), call(3, "ledger_predict", level="A", topology=topo3, prices=prices)], env=dict(env, CLAUDE_PROJECT_DIR=proj5))
            sc10 = r10[1]["result"]["structuredContent"]
            ok("outside the lab" in sc10["ledger"]["error"] and r10[2]["result"]["isError"] and "symlink" in r10[2]["result"]["content"][0]["text"] and os.path.getsize(os.path.join(tmp, "aside.jsonl")) == 0,
               "a symlinked ledger is refused by status and by ledger_predict, and nothing is written through it")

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
        ok(sorted(found) == ["boom", "cost_predict", "echo", "ledger_close", "ledger_predict", "policy_show", "registry_list", "status"], "a module dropped in a temp copy adds a tool; broken, unsupported-schema and duplicate-name modules are skipped (%s)" % sorted(found))
        ok(sorted(discover_tools()) == names, "the shipped folder is unchanged by that")
        rin = io.BytesIO(hello + up + call(2, "echo", text="hi") + call(3, "echo", text="x" * 30) + call(4, "boom") + req(5, "tools/list"))
        rout = io.BytesIO()
        serve(rin, rout, Context(plug, None, proj), found)
        got = [json.loads(x) for x in rout.getvalue().split(b"\n") if x]
        ok(got[1]["result"]["structuredContent"] == {"text": "hi", "server": "demo"} and got[2]["result"]["isError"] and got[3]["result"]["isError"] and "secret" not in json.dumps(got[3])
           and len(got[4]["result"]["tools"]) == 8, "the dropped-in tool answers, validates its input, and a tool that raises is an isError result that leaks no detail")
        # reads are bounded: one helper, regular files only, linear duplicate-key check
        t0 = time.time()
        ok(len(profile_mod.read_json(big)) == 70000 and time.time() - t0 < 1.0, "a 70,000-key file under the cap is read and checked for duplicates within a second (%.2f s)" % (time.time() - t0))
        for text, want in (('{"a":1,"b":2,"a":3}', "duplicate key 'a'"), ('{"a":NaN}', "not allowed")):
            put(os.path.join(tmp, "dup.json"), text)
            try:
                profile_mod.read_json(os.path.join(tmp, "dup.json"))
            except profile_mod.ProfileError as e:
                ok(want in str(e), "read_json still refuses " + want)
            else:
                raise AssertionError("accepted " + text)
            os.remove(os.path.join(tmp, "dup.json"))
        put(os.path.join(tmp, "cap.bin"), "x" * 11)
        try:
            profile_mod.read_capped(os.path.join(tmp, "cap.bin"), 10)
        except profile_mod.ProfileError as e:
            ok("cap" in str(e), "a file over the cap is refused")
        os.remove(os.path.join(tmp, "cap.bin"))
        for what, pj in special.items():
            r, code, _ = session([hello, up, call(2, "policy_show"), req(3, "ping")], env=dict(env, CLAUDE_PROJECT_DIR=pj))
            ok(code == 0 and r[1]["result"]["isError"] and r[2]["result"] == {}, "an override that is %s is a tool error, not a hang or a crash" % what)
        if special:
            r, code, _ = session([hello, up, call(2, "status"), req(3, "ping")], env=dict(env, CLAUDE_PROJECT_DIR=lab_fifo))
            st = r[1]["result"]["structuredContent"]
            ok(code == 0 and st["agents"] is None and "regular file" in st["unavailable"] and r[2]["result"] == {}, "status with a FIFO as the log says it has no figures")
            r, code, _ = session([hello, up, call(2, "status")], env=dict(env, CLAUDE_PROJECT_DIR=lab_dir))
            ok(code == 0 and r[1]["result"]["structuredContent"]["skipped_files"] == 2, "a directory and a symlink out of the lab as state files are left out and counted")
            r, code, _ = session([hello, up, call(2, "status")], env=dict(env, CLAUDE_PROJECT_DIR=lab_esc))
            st = r[1]["result"]["structuredContent"]
            ok(st["agents"] is None and "outside the lab" in st["unavailable"], "a log whose realpath leaves the lab is not read, and status says it has no figures")

        # the project root from the client's roots
        import pathlib
        proj_uri = pathlib.Path(proj).as_uri()   # as a client writes it: file:///C:/... on Windows

        def answer(rid, **body):
            return line(dict({"jsonrpc": "2.0", "id": rid}, **body))
        hello_r = req(1, "initialize", protocolVersion="2025-06-18", capabilities={"roots": {"listChanged": True}}, clientInfo={"name": "fake", "version": "0"})
        lit = dict(env, CLAUDE_PROJECT_DIR="${CLAUDE_PROJECT_DIR}")   # an unexpanded placeholder counts as unset: the working directory (tmp) has no lab
        good_root = answer("roots-1", result={"roots": [{"uri": "https://example.com/x"}, {"uri": proj_uri, "name": "p"}]})
        r6, code6, _ = session([hello_r, up, call(2, "status"), good_root, call(3, "status"), req(4, "ping")], env=lit)
        asked = [m for m in r6 if m.get("method") == "roots/list"]
        rb = {m["id"]: m for m in r6 if "method" not in m}
        ok(code6 == 0 and len(asked) == 1 and asked[0]["id"] == "roots-1" and asked[0].get("params", {}) == {}, "after initialized the server asks the client for its roots, once")
        ok(rb[2]["result"]["structuredContent"]["lab_root"] is None and rb[3]["result"]["structuredContent"]["lab_root"] == proj and rb[4]["result"] == {},
           "a request sent before the answer is served without waiting; after it the first file:// root is the project (lab found)")
        for what, reply in (("an error answer", answer("roots-1", error={"code": -32601, "message": "no"})), ("a remote file URI", answer("roots-1", result={"roots": [{"uri": proj_uri.replace("file://", "file://other-host")}]})),
                            ("a relative path", answer("roots-1", result={"roots": [{"uri": "file://x/y"}]})), ("a folder that does not exist", answer("roots-1", result={"roots": [{"uri": "file:///no/such/folder"}]})),
                            ("an answer to another id", answer("roots-9", result={"roots": [{"uri": proj_uri}]})), ("a malformed result", answer("roots-1", result={"roots": 5}))):
            r, code, _ = session([hello_r, up, reply, call(2, "status")], env=lit)
            ok(code == 0 and r[-1]["result"]["structuredContent"]["lab_root"] is None, "roots: %s leaves the root as it was" % what)
        r, _, _ = session([hello, up, call(2, "status")], env=lit)
        ok(not [m for m in r if m.get("method")] and r[-1]["result"]["structuredContent"]["lab_root"] is None, "a client without the roots capability is not asked")

        # a tool may print, exit or be imported with an exit: the stream and the server survive; a module named _x is not a tool
        srv = os.path.join(tmp, "srv")
        os.makedirs(srv)
        for n in ("mcp_server.py", "profile.py", "handback.py"):
            shutil.copy(os.path.join(HERE, n), srv)
        shutil.copy(profile_mod.schema_path(), os.path.join(srv, "profile.schema.json"))
        shutil.copytree(copy_dir, os.path.join(srv, "mcp_tools"))
        tdir = os.path.join(srv, "mcp_tools")
        stub = 'TOOL = {"name": "%s", "description": "A test tool.", "inputSchema": {"type": "object"}}\n'
        put(os.path.join(tdir, "chatty.py"), "import os\nimport sys\n" + stub % "chatty" + 'def call(args, ctx):\n    print("stray print")\n    sys.stdout.write("stray write\\n")\n    sys.stdout.flush()\n    os.write(1, b"stray fd write\\n")\n    return {"ok": True}\n')
        put(os.path.join(tdir, "exiter.py"), "import sys\n" + stub % "exiter" + "def call(args, ctx):\n    sys.exit(3)\n")
        put(os.path.join(tdir, "exitimport.py"), "import sys\n" + stub % "exitimport" + "sys.exit(4)\ndef call(args, ctx):\n    return {}\n")
        put(os.path.join(tdir, "_hidden.py"), stub % "hidden" + "def call(args, ctx):\n    return {}\n")
        got_names = sorted(discover_tools(tdir))
        ok("hidden" not in got_names and "exitimport" not in got_names and "chatty" in got_names, "a module whose name starts with _ is not loaded, and one that exits at import is skipped, in process (%s)" % got_names)
        r7, code7, err7 = session([hello, up, call(2, "chatty"), call(3, "exiter"), req(4, "tools/list"), call(5, "hidden"), req(6, "ping")], script=os.path.join(srv, "mcp_server.py"))
        rb = {m["id"]: m for m in r7}
        ok(code7 == 0 and rb[2]["result"]["structuredContent"] == {"ok": True} and "stray print" in err7 and "stray fd write" in err7, "a tool that prints (print, sys.stdout, fd 1) leaves stdout clean: every stdout line is a protocol message and the text went to stderr")
        ok(rb[3]["result"]["isError"] and rb[6]["result"] == {} and "hidden" not in [t["name"] for t in rb[4]["result"]["tools"]] and rb[5]["error"]["code"] == PARAMS,
           "a tool that calls sys.exit is an isError result and the server answers on; an _-prefixed module is not listed or callable")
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
