#!/usr/bin/env python3
"""Deny an agent's write to the plugin's own records, and log the deny: a PreToolUse hook on `Bash`, `Write`, `Edit` and `MultiEdit`.

The records are what the hooks and tools write and the lead reads back to see what happened: every `*.jsonl` in the plugin's store folder (the profile's `store`: `harness.jsonl`,
`agents.jsonl`, `ledger.jsonl`, ...), the `handbacks/` folder and the `.harness/` folder. An agent (the lead too) may read them; it may not write, append to, truncate, rewrite,
move or delete them. A wrong record is corrected by a new record, through the plugin's own tools. The plugin's scripts, hooks and MCP tools write the records from outside these
three tools, so they are not in the way.

`Write`, `Edit` and `MultiEdit` are judged by their `file_path`. A `Bash` command is read with the shell reader of `git_guard.py` (quotes, variables assigned earlier, `$( )`, `sh -c`
and `eval` strings, heredocs) and denied when it
  - redirects into a record (`>`, `>>`, `>|`, `&>`, `2>`), or into an unknown variable while it names a record;
  - runs a program that writes its arguments (`rm`, `mv`, `truncate`, `tee`, `shred`, `dd of=`, `sed -i`, `perl -i`, `patch`, `ed`, ...) over a record, or `cp`, `install`, `rsync`,
    `ln` with a record as the destination; `find -delete` and `find -exec rm|mv|...` over a record; `rm` or `mv` of the store folder, `handbacks/` or `.harness/` itself;
  - runs an interpreter (python, perl, ruby, node, php, lua, awk, ...) on a program, given inline or on stdin, that names a record and also writes a file (`open(.., 'w'|'a'|'r+')`,
    `write_text`, `os.remove`, `unlink`, `writeFile`, ...). A program that reads a record and writes another file is denied too: print to stdout and redirect, in a command that does not
    name the record.
A path is read from the words of the command (option words such as `-rf` are not paths), a `{a,b}` expansion and a glob over the store included, against the event's cwd and the project root,
and against the target of a `cd` or `pushd` that leads into the store or one of its folders (a `cd` anywhere else changes nothing). A `>` counts only outside quotes and heredoc bodies.
Reads (`cat`, `grep`, `tail`, `jq`, `open(p)`, `cp record elsewhere`) are allowed.

What it cannot catch, being a heuristic on text and not a sandbox: a program in a file (`python3 fix.py`), a path built at run time (`'harness' + '.jsonl'`, a variable set by a program
or read from the environment or a file, `find` with `xargs`, a name taken from a command's output), a symbolic link made in another command, a hard link, an editor session, a tool other than
these four (an MCP server that writes files, `NotebookEdit`), a write by a program the agent started in an earlier command (a background job, a cron entry), and git itself
(`git checkout` or `git restore` over a tracked record: `git_guard.py` asks for a clean tree first). It acts only once the store folder exists, and for the agents of this plugin
and the unprefixed built-ins (as `git_guard.py` does).

A deny is also one `deny` line in the store's `harness.jsonl` (`guard: "records"`, `rule`, `command` or the path as the deny shows it, `tool`, and the ids the event has), written after
the deny is printed. Nothing is made before the store exists.

    record_guard.py             read a hook event from stdin, print the deny (nothing when allowed)
    record_guard.py --selftest  the table of spellings, then real events against a temporary project
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import handback  # noqa: E402  (a sibling script: the hooks' JSON reader and writer, the store)
import git_guard  # noqa: E402  (the shell reader and the deny line)

GUARD = "records"
MAX_DEPTH = 4
TOKENS = 300
DESTROY = ("rm", "rmdir", "unlink", "shred", "mv", "truncate")   # programs for which the folder of the records is a record too
EVERY = ("rm", "rmdir", "unlink", "shred", "mv", "truncate", "tee", "patch", "ed", "ex", "sponge", "dd", "split", "csplit")   # a record among the arguments is written
TO = ("cp", "install", "rsync", "ln", "scp")   # only the destination is written
INPLACE = ("sed", "perl", "ruby", "gawk", "awk", "gsed")   # with `-i`
INTERP = git_guard.INTERPRETERS + ("osascript", "lua", "luajit", "Rscript", "julia")
FIND = ("find", "xargs", "fd")
FIND_WRITE = ("-delete", "-fprint", "-fprintf", "-fls") + DESTROY + ("tee",)
STOPPERS = ("-t", "--target-directory")
WRAP = tuple(w for w in git_guard.WRAPPERS if w not in FIND) + ("env",)   # `find` and `xargs` run other programs but are read as themselves below
WRITE_API = handback.Lazy(
    r"""\bopen\s*\(.*?['"][rbtU]*[wax+][bt+]*['"]\s*[,)]"""          # python and others: open(p, 'w')
    r"""|\bmode\s*=\s*['"][rbtU]*[wax+]"""                            # open(p, mode='a')
    r"""|\.(?:write_text|write_bytes|touch|unlink|truncate|rmdir)\s*\("""
    r"""|\bos\.(?:remove|unlink|rename|replace|truncate|rmdir|removedirs|ftruncate)\s*\("""
    r"""|\bshutil\.(?:move|copy|copy2|copyfile|rmtree)\s*\(|\bfileinput\b|\binplace\b|\bO_(?:WRONLY|RDWR|TRUNC|APPEND)\b"""
    r"""|\b(?:writeFile|appendFile|createWriteStream|unlink|rm|rename|truncate|copyFile)(?:Sync)?\s*\("""   # node
    r"""|\bFile\.(?:write|delete|rename|truncate|open\s*\(.*?['"][wa])|\bFileUtils\.|\bIO\.write"""            # ruby
    r"""|\b(?:unlink|rename|file_put_contents|fopen\s*\(.*?['"][wax])\b|\bio\.open\s*\(.*?['"][wa]"""        # perl, php, lua
    r"""|\bprintf?\b[^\n;}]*>>?\s*["$]""")                                                                    # awk: print "x" > "file"
TOKEN = handback.Lazy(r"[^\s'\"`<>|;&()=]+")
HEREDOC = handback.Lazy(r"""<<-?[ \t]*(?:'([^'\n]+)'|"([^"\n]+)"|\\?([A-Za-z_]\w*))""")
ASSIGN = handback.Lazy(r"""(?:^|[;&|\s])(?:export\s+|declare\s+(?:-\w+\s+)?|local\s+)?([A-Za-z_]\w*)=("[^"\n]*"|'[^'\n]*'|[^\s;&|()<>"']+)""", "M")
BRACE = handback.Lazy(r"\{([^{}]*,[^{}]*)\}")


class Lab:
    """The project's store: where a path stands against it."""

    def __init__(self, root, cwd):
        self.root = os.path.realpath(root)
        self.store = os.path.realpath(os.path.join(root, handback.hook_profile()["store"]))
        self.cwd = os.path.realpath(cwd)
        self.fold = sys.platform in ("darwin", "win32")   # these file systems ignore case by default

    def norm(self, s):
        return s.lower() if self.fold else s

    def where(self, real):
        """The path from the store folder to `real` as a list of names ([] for the store itself), or None outside the store."""
        a, b = self.norm(real), self.norm(self.store)
        if a == b:
            return []
        if not a.startswith(b + os.sep):
            return None
        return real[len(self.store) + 1:].split(os.sep)

    def record(self, real, folders=False):
        """`real` is a record: a `.jsonl` file in the store (at any depth), anything under `handbacks/` or `.harness/`; with `folders`, those folders and the store itself too."""
        parts = self.where(real)
        if parts is None:
            return False
        if not parts:
            return folders
        first = self.norm(parts[0])
        if first in (handback.FOLDER, handback.HARNESS):
            return folders or len(parts) > 1
        return self.norm(parts[-1]).endswith(".jsonl")

    def resolve(self, token, bases):
        """The real paths a token can stand for, one per base folder, and a glob expanded; [] when it holds an unknown variable."""
        out = []
        tok = os.path.expandvars(os.path.expanduser(token))
        if "$" in tok:
            return out
        for t in braces(tok):
            for base in bases:
                path = t if os.path.isabs(t) else os.path.join(base, t)
                if any(c in path for c in "*?["):
                    import glob
                    out.extend(os.path.realpath(p) for p in glob.glob(path))
                    out.append(os.path.realpath(os.path.dirname(path) or "."))   # the folder of a glob: `store/*.jsonl` with no match yet
                    if self.record_glob(path):
                        out.append(os.path.join(self.store, "x.jsonl"))
                else:
                    out.append(os.path.realpath(path))
        return out

    def record_glob(self, path):
        """A glob that can match a record: its folder is the store (or a record folder) and its name pattern can match a `.jsonl` file."""
        base = os.path.realpath(os.path.dirname(path))
        if self.where(base) is None:
            return False
        name = os.path.basename(path)
        import fnmatch
        return fnmatch.fnmatch("x.jsonl", name) or name.endswith(".jsonl") or name == "*"

    def hit(self, token, bases, folders=False):
        return any(self.record(p, folders) for p in self.resolve(token, bases))


def tokens(text):
    """The distinct path-like words of `text`, at most TOKENS of them (a long program names few paths; each one costs a few system calls)."""
    seen = {}
    for t in TOKEN.findall(text):
        if len(seen) >= TOKENS:
            break
        seen.setdefault(t, None)
    return list(seen)


def braces(tok):
    """`a{b,c}d` as ['abd', 'acd'] (nested and repeated braces too, up to a bound)."""
    todo, out = [tok], []
    while todo and len(out) < 64:
        t = todo.pop()
        m = BRACE.search(t)
        if not m:
            out.append(t)
            continue
        todo.extend(t[:m.start()] + alt + t[m.end():] for alt in m.group(1).split(","))
    return out


def substitute(text):
    """`text` with the variables it assigns (`P=a/b`, `export P=a/b`) replaced where `$P` and `${P}` stand, so that `> "$P"` reads as the path."""
    values = {}
    for m in ASSIGN.finditer(text):
        v = m.group(2)
        values[m.group(1)] = v[1:-1] if v[:1] in "\"'" and v[-1:] == v[:1] and len(v) > 1 else v
    for _ in range(3):
        before = text
        for k, v in values.items():
            text = text.replace("${%s}" % k, v).replace("$" + k, v)
        if text == before:
            break
    return text


def shell_only(text):
    """`text` without the bodies of its heredocs: what a shell parses, not what a program reads."""
    out, waiting = [], []
    for line in text.split("\n"):
        if waiting:
            if line.strip("\t") == waiting[0] or line == waiting[0]:
                waiting.pop(0)
            continue
        out.append(line)
        waiting.extend(next(g for g in m.groups() if g) for m in HEREDOC.finditer(line))
    return "\n".join(out)


def redirects(text):
    """The targets of the redirections `>`, `>>`, `>|`, `&>`, `2>` of `text` that stand outside quotes (a `>` in a quoted string or a heredoc body is no redirection)."""
    text, out, i, n, quote = shell_only(text), [], 0, 0, None
    n = len(text)
    while i < n:
        c = text[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = None
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == ">" and not (i and text[i - 1] in "-=<>") and text[i + 1:i + 2] != "(":
            j = i
            while j < n and text[j] in ">|":
                j += 1
            while j < n and text[j] in " \t":
                j += 1
            if text[j:j + 1] == "&" and text[j + 1:j + 2].isdigit():   # 2>&1
                i = j
                continue
            if text[j:j + 1] in "'\"" and j < n:
                k = text.find(text[j], j + 1)
                k = n if k < 0 else k
                out.append(text[j + 1:k])
                i = k
            else:
                k = j
                while k < n and text[k] not in " \t\n;&|()<>":
                    k += 1
                if k > j:
                    out.append(text[j:k])
                i = k
            continue
        i += 1
    return out


def inner_texts(text, depth=0):
    """The strings that `sh -c` and `eval` run, nested ones too."""
    out = []
    if depth >= MAX_DEPTH:
        return out
    for c in git_guard.parse_commands(text):
        prog, args = program(c.words)
        inner = None
        if prog in git_guard.SHELLS:
            for i, a in enumerate(args):
                if a.startswith("-") and not a.startswith("--") and "c" in a[1:] and i + 1 < len(args):
                    inner = args[i + 1]
                    break
        elif prog == "eval":
            inner = " ".join(args)
        if inner:
            out.append(inner)
            out.extend(inner_texts(inner, depth + 1))
    return out


def program(words):
    """(program, its arguments) of a simple command: assignments, `env`, `sudo`, `timeout 5` ... skipped."""
    ws = list(words)
    while ws:
        w = ws[0]
        if git_guard.is_assign(w) or w in git_guard.SKIP or w in git_guard.DECLARE:
            ws.pop(0)
        elif git_guard.base(w) in WRAP:
            ws.pop(0)
            while ws and (ws[0].startswith("-") or git_guard.is_assign(ws[0]) or ws[0].replace(".", "").rstrip("smhd").isdigit()):
                ws.pop(0)
        else:
            break
    return (git_guard.base(ws[0]), ws[1:]) if ws else (None, [])


def commands(text, depth=0):
    """The simple commands of `text`, the strings of `sh -c` and `eval` read too."""
    out = git_guard.parse_commands(text)
    if depth >= MAX_DEPTH:
        return out
    for c in list(out):
        prog, args = program(c.words)
        inner = None
        if prog in git_guard.SHELLS:
            for i, a in enumerate(args):
                if a.startswith("-") and not a.startswith("--") and "c" in a[1:] and i + 1 < len(args):
                    inner = args[i + 1]
                    break
        elif prog == "eval":
            inner = " ".join(args)
        if inner:
            out.extend(commands(inner, depth + 1))
    return out


def option(args, short):
    """`args` hold the one-letter option `short` (in a cluster too) or its `--in-place` form."""
    return any(a == "--in-place" or a.startswith("--in-place=") or (a.startswith("-") and not a.startswith("--") and short in a[1:].split("=")[0] and a[1:2] != "e")
               for a in args)


def verdict_text(command, lab):
    """(rule, shown path) when the shell command writes a record, else None."""
    bases = [lab.cwd, lab.root]
    text = substitute(command)
    cmds = commands(command)
    for c in cmds:   # a `cd` into the store or one of its folders makes the relative words after it stand there; a `cd` anywhere else changes nothing here
        prog, args = program(c.words)
        if prog in ("cd", "pushd") and args:
            target = next((a for a in args if not a.startswith("-")), None)
            for real in (lab.resolve(target, [lab.cwd, lab.root]) if target else []):
                if lab.where(real) is not None and real not in bases:
                    bases.append(real)

    def words_hit(words, folders=False):
        for w in words:
            if w.startswith("-"):   # an option word (`-rf`, `--force`), not a path
                continue
            for piece in ([w.split("=", 1)[1]] if "=" in w and not w.startswith("=") and not w.startswith("-") else []) + [w]:
                if lab.hit(piece, bases, folders):
                    return piece
        return None

    named = None
    for tok in tokens(text):
        if lab.hit(tok, bases):
            named = tok
            break
    for target in [t for part in [text] + [substitute(x) for x in inner_texts(command)] for t in redirects(part)]:
        if target.startswith("&") or target == "/dev/null":
            continue
        if lab.hit(target, bases):
            return "redirect into a record", target
        if "$" in os.path.expandvars(os.path.expanduser(target)) and named:
            return "redirect to a variable while naming a record", named
    for c in cmds:
        prog, args = program(c.words)
        if prog is None:
            continue
        plain = [a for a in args if not a.startswith("-")]
        if prog in EVERY:
            hit = words_hit(args, prog in DESTROY)
            if hit:
                return "`%s` over a record" % prog, hit
            if any("$" in a or git_guard.UNRES in a for a in plain) and named:
                return "`%s` of a variable while naming a record" % prog, named
        elif prog in TO:
            target = None
            for i, a in enumerate(args):
                if a in STOPPERS and i + 1 < len(args):
                    target = args[i + 1]
                elif a.split("=")[0] in STOPPERS and "=" in a:
                    target = a.split("=", 1)[1]
            dest = target or (plain[-1] if len(plain) >= 2 else None)
            if dest and lab.hit(dest, bases):
                return "`%s` into a record" % prog, dest
        elif prog in INPLACE and (option(args, "i") or "inplace" in args):
            hit = words_hit(args)
            if hit:
                return "`%s -i` over a record" % prog, hit
        elif prog in FIND and any(a in FIND_WRITE or git_guard.base(a) in FIND_WRITE for a in args):
            hit = words_hit(args, True)
            if hit:
                return "`%s` deleting or rewriting a record" % prog, hit
        elif prog in INTERP:
            body = "\n".join([" ".join(c.words)] + c.stdin)
            body = substitute(body)
            if WRITE_API.search(body):
                shown = next((t for t in tokens(body) if lab.hit(t, bases, True)), None)   # the folders of the records count: `shutil.rmtree('store/handbacks')`
                if shown:
                    return "a `%s` program that names a record and writes a file" % prog, shown
    return None


def verdict_file(path, lab, event):
    """The path a Write, Edit or MultiEdit would change, when it is a record."""
    if not isinstance(path, str) or not path:
        return None
    base = event.get("cwd") if isinstance(event.get("cwd"), str) and event.get("cwd") else lab.cwd
    if lab.hit(path, [os.path.abspath(base), lab.root]):
        return "file write to a record", path
    return None


def advice(rule, shown):
    return ("Record guard (genuine, sent by the hook that runs you): denied %s: `%s` is one of the plugin's own records (a `.jsonl` in the store folder, `handbacks/`, `.harness/`). "
            "The hooks and the plugin's tools write them; an agent reads them. Do not rewrite, truncate or delete a line: a wrong record is corrected by a new record, through the "
            "plugin's tools (ledger_close, ledger.py). Reading is allowed (cat, grep, tail, jq, open(p) without a write mode)." % (rule, shown))


def decide(event):
    """(answer, rule, shown) for a PreToolUse event of Bash, Write, Edit or MultiEdit: the deny JSON object, the rule that fired and the path shown; (None, None, None) when it may run."""
    if event.get("hook_event_name") != "PreToolUse" or not handback.ours(event.get("agent_type")):
        return None, None, None
    name, tin = event.get("tool_name"), event.get("tool_input")
    if name not in ("Bash", "Write", "Edit", "MultiEdit") or not isinstance(tin, dict):
        return None, None, None
    root = handback.lab_root(event)
    if not root or not os.path.isdir(os.path.join(root, handback.hook_profile()["store"])):
        return None, None, None
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) and event.get("cwd") else root
    lab = Lab(root, cwd)
    try:
        if name == "Bash":
            command = tin.get("command")
            d = verdict_text(command, lab) if isinstance(command, str) else None
        else:
            d = verdict_file(tin.get("file_path"), lab, event)
    except Exception:   # a command the reader cannot read is the git guard's business, not a reason to stop the work
        return None, None, None
    if d is None:
        return None, None, None
    rule, shown = d
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": advice(rule, shown)}}, rule, shown


def deny_line(event, rule, shown):
    """The `harness.jsonl` line of a deny: the git guard's, marked `guard: "records"`; `command` is the path or the command the deny shows."""
    command = event["tool_input"].get("command") if event.get("tool_name") == "Bash" and isinstance(event.get("tool_input"), dict) else shown
    rec = git_guard.deny_record(event, rule, command if isinstance(command, str) else shown)
    rec["guard"] = GUARD
    rec["path"] = shown
    return rec


def log_deny(event, rule, shown):
    root = handback.lab_root(event)
    if root:
        handback.log_line(root, deny_line(event, rule, shown))


def _utf8_stdio():
    """Hook JSON is UTF-8 on every OS, whatever the locale (see check_text_io.py)."""
    for stream, extra in ((sys.stdin, {}), (sys.stdout, {"newline": "\n"}), (sys.stderr, {"newline": "\n"})):
        try:
            stream.reconfigure(encoding="utf-8", **extra)
        except (AttributeError, ValueError, OSError):
            pass


def main():
    _utf8_stdio()
    try:
        event = handback.loads(sys.stdin.buffer.read() or b"{}")
        answer, rule, shown = decide(event) if isinstance(event, dict) else (None, None, None)
        if answer:
            print(handback.dumps(answer))
            sys.stdout.flush()   # the deny is out before the log is touched
            try:
                log_deny(event, rule, shown)
            except Exception:
                pass
    except Exception:
        pass
    return 0


# ---- selftest ----

def selftest():
    import json
    import shutil
    import subprocess
    import tempfile
    handback.pin_selftest_profile()
    script = os.path.abspath(__file__)
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="record-guard-"))
    try:
        store = handback.hook_profile()["store"]
        proj = os.path.join(tmp, "proj")
        marker = handback.hook_profile()["marker"]
        os.makedirs(os.path.join(proj, marker))
        os.makedirs(os.path.join(proj, store, "handbacks"), exist_ok=True)
        os.makedirs(os.path.join(proj, store, ".harness"), exist_ok=True)
        os.makedirs(os.path.join(proj, "sub", "deeper"))
        for f in ("harness.jsonl", "agents.jsonl", "ledger.jsonl", "leaves.jsonl", "handbacks/a1.md", ".harness/a1.state", "notes.txt"):
            with open(os.path.join(proj, store, f), "w", encoding="utf-8", newline="\n") as fh:
                fh.write("{}\n")
        os.symlink(os.path.join(proj, store), os.path.join(proj, "link"))
        S = store
        P = os.path.join(proj, store)

        def fire(env, tool, tin, cwd=proj, **extra):
            event = dict(hook_event_name="PreToolUse", tool_name=tool, tool_input=tin, cwd=cwd, session_id="s1", tool_use_id="t1", **extra)
            done = subprocess.run([sys.executable, "-I", script], input=json.dumps(event).encode("utf-8"), capture_output=True, env=env, timeout=20)
            assert done.returncode == 0, done.stderr
            return json.loads(done.stdout) if done.stdout.strip() else None

        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}   # CLAUDE_PLUGIN_ROOT stays: it holds the pinned profile

        DENY = [   # a Bash command that writes a record
            "echo x >> %s/harness.jsonl" % S, "echo x > %s/agents.jsonl" % S, ": > %s/ledger.jsonl" % S, "echo x >| %s/ledger.jsonl" % S, "echo x &> %s/ledger.jsonl" % S,
            "cat other.txt >> '%s/ledger.jsonl'" % S, 'echo x >> "%s/harness.jsonl"' % S, "echo x >> %s/harness.jsonl" % P, "echo x >> link/harness.jsonl",
            "echo x >> %s/handbacks/a1.md" % S, "echo x > %s/.harness/a1.state" % S, "echo x >> %s/handbacks/new.md" % S, "echo x > ./%s/leaves.jsonl" % S,
            "echo x | tee -a %s/harness.jsonl" % S, "tee %s/ledger.jsonl < /dev/null" % S, "rm %s/harness.jsonl" % S, "rm -f %s/*.jsonl" % S, "rm %s/{agents,ledger}.jsonl" % S,
            "rm -rf %s" % S, "rm -rf %s/handbacks" % S, "rm -r %s/.harness" % S, "rm -rf %s/" % S, "mv %s/harness.jsonl /tmp/x" % S, "mv /tmp/x %s/ledger.jsonl" % S,
            "mv %s %s.old" % (S, S), "truncate -s 0 %s/ledger.jsonl" % S, "shred -u %s/harness.jsonl" % S, "unlink %s/harness.jsonl" % S,
            "sed -i '/x/d' %s/harness.jsonl" % S, "sed -i.bak -e '1d' %s/ledger.jsonl" % S, "sed -n -i '1p' %s/ledger.jsonl" % S, "sed --in-place 1d %s/ledger.jsonl" % S,
            "perl -ni -e 'print unless /x/' %s/ledger.jsonl" % S, "perl -pi -e 's/a/b/' %s/agents.jsonl" % S, "dd if=/dev/null of=%s/harness.jsonl" % S,
            "cp /tmp/x %s/harness.jsonl" % S, "cp -f /tmp/x %s/ledger.jsonl" % S, "cp -t %s/ledger.jsonl /tmp/x" % S, "install /tmp/x %s/agents.jsonl" % S,
            "rsync /tmp/x %s/ledger.jsonl" % S, "ln -sf /tmp/x %s/ledger.jsonl" % S, "find %s -name '*.jsonl' -delete" % S, "find %s -name '*.jsonl' -exec rm {} +" % S,
            "find %s -name '*.jsonl' -exec truncate -s 0 {} ;" % S,
            "python3 -c \"p='%s/harness.jsonl'; L=[l for l in open(p) if 'x' not in l]; open(p,'w').writelines(L)\"" % S,
            "python3 -c \"open('%s/ledger.jsonl','a').write('x')\"" % S, "python3 -c \"open('%s/ledger.jsonl', mode='w')\"" % S, "python3 -c \"open('%s/ledger.jsonl','r+').truncate(0)\"" % S,
            "python3 -c \"import os; os.remove('%s/agents.jsonl')\"" % S, "python3 -c \"import pathlib; pathlib.Path('%s/ledger.jsonl').write_text('')\"" % S,
            "python3 -c \"import shutil; shutil.rmtree('%s/handbacks')\"" % S, "python3 -c \"import os; os.rename('%s/ledger.jsonl','x')\"" % S,
            "python3 - <<'EOF'\nimport json\np = '%s/ledger.jsonl'\nrows = [json.loads(l) for l in open(p)]\nwith open(p, 'w') as f:\n    f.write('')\nEOF" % S,
            "python3 <<EOF\nopen('%s/harness.jsonl', 'wb').write(b'')\nEOF" % S, "node -e \"require('fs').writeFileSync('%s/ledger.jsonl','')\"" % S,
            "node -e \"require('fs').appendFileSync('%s/ledger.jsonl','x')\"" % S, "ruby -e \"File.write('%s/ledger.jsonl','')\"" % S,
            "perl -e \"unlink '%s/ledger.jsonl'\"" % S, "php -r \"file_put_contents('%s/ledger.jsonl','');\"" % S,
            "P=%s/harness.jsonl; echo x >> \"$P\"" % S, "P=%s/harness.jsonl\nrm \"$P\"" % S, "export P=%s/ledger.jsonl && sed -i 1d $P" % S, "D=%s; rm -rf $D" % S,
            "for f in %s/*.jsonl; do : > \"$f\"; done" % S, "cd %s && rm harness.jsonl" % S, "cd %s && echo x >> ledger.jsonl" % S, "cd %s/handbacks && rm a1.md" % S, "cd %s; : > agents.jsonl" % S,
            "bash -c 'echo x >> %s/harness.jsonl'" % S, "sh -c \"rm %s/ledger.jsonl\"" % S, "eval 'rm %s/ledger.jsonl'" % S, "sudo rm %s/ledger.jsonl" % S, "env A=1 rm %s/ledger.jsonl" % S,
            "timeout 5 sed -i 1d %s/ledger.jsonl" % S, "echo ok && echo x >> %s/harness.jsonl" % S, "(echo x >> %s/harness.jsonl)" % S, "echo $(echo x >> %s/harness.jsonl)" % S,
            "cat > %s/sub.jsonl <<EOF\n{}\nEOF" % S, "echo x >> %s/runs/r1/events.jsonl" % S, "echo x >> %s/HARNESS.JSONL" % S if sys.platform in ("darwin", "win32") else "echo x >> %s/z.jsonl" % S,
            "cd /tmp && echo x >> %s/ledger.jsonl" % S, "grep 'a>b' f && echo x >> %s/ledger.jsonl" % S, "cd %s && rm -rf -f harness.jsonl" % S, "cd %s/.harness && : > a1.state" % S,
            "cd sub && cd %s && rm -rf agents.jsonl" % P, "pushd %s && echo x >> ledger.jsonl" % S, "cd %s && sed -i 1d ledger.jsonl" % S, "sh -c \"echo x >> %s/ledger.jsonl\"" % S,
            "bash -c 'cd %s && echo x > harness.jsonl'" % S,
            "gawk -i inplace '1' %s/ledger.jsonl" % S, "awk 'BEGIN{print \"x\" > \"%s/ledger.jsonl\"}'" % S, "rm -rf ../proj/%s" % S,
        ]
        ALLOW = [   # reads, other files, the plugin's own scripts
            "cat %s/harness.jsonl" % S, "tail -n 5 %s/harness.jsonl" % S, "tail -f %s/ledger.jsonl | grep x" % S, "grep -c start %s/harness.jsonl" % S, "wc -l %s/*.jsonl" % S,
            "jq . %s/ledger.jsonl" % S, "ls -la %s %s/handbacks %s/.harness" % (S, S, S), "head %s/handbacks/a1.md" % S, "cat %s/handbacks/a1.md > /tmp/copy.md" % S,
            "sort %s/harness.jsonl > /tmp/sorted.jsonl" % S, "cat %s/harness.jsonl 2>/dev/null | head" % S, "cp %s/harness.jsonl /tmp/h.jsonl" % S, "cp -r %s/handbacks /tmp/hb" % S,
            "rsync -a %s/ /tmp/backup/" % S, "echo x >> %s/notes.txt" % S, "echo x > %s/other.md" % S, "rm %s/notes.txt" % S, "mv %s/notes.txt %s/notes2.txt" % (S, S),
            "sed -n 1,5p %s/harness.jsonl" % S, "sed -n -e 1p %s/harness.jsonl" % S, "sed 's/a/b/' %s/ledger.jsonl > /tmp/o" % S, "echo x >> /tmp/harness.jsonl", "rm subagents/agent-a1.jsonl",
            "echo x >> agents.jsonl", "echo x > sub/ledger.jsonl", "rm -rf build", "git status", "git log --oneline -3 -- %s/harness.jsonl" % S, "git add %s/harness.jsonl" % S,
            "python3 -c \"print(sum(1 for _ in open('%s/harness.jsonl')))\"" % S, "python3 -c \"import json; [json.loads(l) for l in open('%s/ledger.jsonl', 'r')]\"" % S,
            "python3 -c \"open('%s/ledger.jsonl','rb').read()\"" % S, "python3 -c \"open('/tmp/out.txt','w').write('x')\"",
            "python3 -I /plugin/scripts/ledger.py review leaf-alpha %s/handbacks/reviewer-alpha.md" % S, "python3 -I /plugin/scripts/ledger.py restart a1 subagents/agent-a1.jsonl",
            "python3 -I /plugin/scripts/ledger.py merge a1 leaf-alpha --transcript subagents/agent-a1.jsonl", "python3 -I /plugin/scripts/leaf.py new alpha", "node -e \"console.log(require('fs').readFileSync('%s/ledger.jsonl','utf8'))\"" % S,
            "echo 'a > b'", "if [ 3 -gt 2 ]; then echo yes; fi", "ruby -e \"puts File.read('%s/ledger.jsonl')\"" % S, "mkdir -p %s/handoffs && echo x > %s/handoffs/n1.md" % (S, S),
            # the live run 2 commands: a `cd` elsewhere, a quoted `>`, option words, a heredoc body
            "cd /work-worktrees/inbox-edit-edit-flags/skills/umbod/scripts/umbod && grep -n \"impl From<TopicsError>\\|TopicsError>\" src/ux/error.rs; echo ---; sed -n 1,40p src/cli.rs | grep -n \"use \\|ArgGroup\"",
            "cd /work-worktrees/inbox-edit-entry-key/skills/umbod/scripts/umbod && cat >> src/questions.rs <<'EOF'\nfn f() -> Result<(), E> { if a > b { x } }\nEOF",
            "rm -rf /tmp/umbod-base && mkdir -p /tmp/umbod-base && cd /work-worktrees/inbox-edit-entry-key && git archive HEAD | tar -x -C /tmp/umbod-base && echo done",
            "cd /tmp && rm -rf -f build out", "cd sub && cat x >> notes.txt", "cd sub && echo x > handbacks.txt", "cd %s/.. && echo x >> src/lib.rs" % S, "cd -- /tmp && rm -rf a b",
            "grep 'a>b' f; echo \"x > y\"", "echo 'x >> %s/ledger.jsonl'" % S, "cat <<'EOF' > /tmp/o.txt\nx >> %s/ledger.jsonl\nEOF" % S, "cd /tmp; echo x 2>&1 | cat", "pushd /tmp && echo x > y.md",
            "echo x >> %s/notes.txt" % S, "cd %s && echo x >> notes.txt" % S, "cd %s && cat harness.jsonl | tail" % S, "cd %s/handbacks && cat a1.md > /tmp/o" % S,
            "echo %s" % S, "echo x >> %s" % os.path.join("/tmp", store, "harness.jsonl"), "ls link", "cat link/harness.jsonl", "", "true",
        ]

        def run_forms():
            bad = []
            for cmd in DENY:
                got = fire(env, "Bash", {"command": cmd})
                if not (got and got["hookSpecificOutput"]["permissionDecision"] == "deny"):
                    bad.append("allowed: %r" % cmd)
            for cmd in ALLOW:
                got = fire(env, "Bash", {"command": cmd})
                if got:
                    bad.append("denied: %r -> %s" % (cmd, got["hookSpecificOutput"]["permissionDecisionReason"][:120]))
            return bad

        problems = run_forms()
        # the relative forms again from a deeper folder (the path stays the project's)
        for cmd in ("echo x >> ../%s/harness.jsonl" % S, "rm ../%s/ledger.jsonl" % S, "sed -i 1d ../%s/ledger.jsonl" % S, "echo x >> ../../%s/harness.jsonl" % S):
            cwd = os.path.join(proj, "sub", "deeper") if cmd.count("../") == 2 else os.path.join(proj, "sub")
            got = fire(env, "Bash", {"command": cmd}, cwd=cwd)
            if not got:
                problems.append("allowed from a subfolder: %r" % cmd)
        # Write, Edit, MultiEdit by file path
        for tool in ("Write", "Edit", "MultiEdit"):
            for path in (os.path.join(P, "harness.jsonl"), os.path.join(S, "ledger.jsonl"), os.path.join(P, "handbacks", "a1.md"), os.path.join(P, ".harness", "a1.state"),
                         os.path.join(P, "agents.jsonl"), os.path.join(proj, "link", "ledger.jsonl"), os.path.join(P, "new.jsonl"), os.path.join(P, "runs", "x.jsonl")):
                got = fire(env, tool, {"file_path": path})
                if not got:
                    problems.append("%s allowed: %s" % (tool, path))
            for path in (os.path.join(P, "notes.txt"), os.path.join(P, "handoffs", "n.md"), os.path.join(proj, "README.md"), os.path.join(proj, "sub", "ledger.jsonl"), "/tmp/harness.jsonl", ""):
                if fire(env, tool, {"file_path": path}):
                    problems.append("%s denied: %s" % (tool, path))
        # other tools, other events, other families, no tool_input
        assert fire(env, "Read", {"file_path": os.path.join(P, "harness.jsonl")}) is None
        assert fire(env, "Grep", {"pattern": "x", "path": P}) is None
        assert fire(env, "Bash", {"command": "rm %s/harness.jsonl" % S}, agent_type="murmuration-other:builder") is None, "another family's agent"
        assert fire(env, "Bash", {"command": 5}) is None and fire(env, "Bash", {}) is None
        assert fire(env, "Write", {"file_path": 5}) is None
        # a subagent and the lead are held to it alike; a deny is one line in harness.jsonl with the ids
        log = os.path.join(P, "harness.jsonl")
        before = sum(1 for _ in open(log, encoding="utf-8"))
        got = fire(env, "Bash", {"command": "echo x >> %s/ledger.jsonl" % S}, agent_id="a9", agent_type="general-purpose")
        assert got and "Record guard" in got["hookSpecificOutput"]["permissionDecisionReason"]
        got = fire(env, "Bash", {"command": "rm %s/ledger.jsonl" % S})
        assert got
        lines = [json.loads(x) for x in open(log, encoding="utf-8")]
        new = lines[before:]
        if len(new) != 2:
            problems.append("a deny is one log line each: got %d" % len(new))
        else:
            a, b = new
            if not (a["event"] == "deny" and a["guard"] == "records" and a["tool"] == "Bash" and a["agent_id"] == "a9" and a["type"] == "general-purpose" and a["session_id"] == "s1"
                    and a["tool_use_id"] == "t1" and a["path"].endswith("ledger.jsonl") and a["command"].startswith("echo x >>") and a["rule"] and "t" in a):
                problems.append("log line 1: %r" % (a,))
            if "agent_id" in b or b["guard"] != "records":
                problems.append("log line 2 (the lead): %r" % (b,))
        got = fire(env, "Write", {"file_path": os.path.join(P, "ledger.jsonl"), "content": ""})
        last = json.loads(open(log, encoding="utf-8").read().splitlines()[-1])
        if not (got and last["tool"] == "Write" and last["path"].endswith("ledger.jsonl") and last["guard"] == "records"):
            problems.append("a Write deny is logged: %r" % (last,))
        # an allowed command writes nothing and logs nothing
        size = os.path.getsize(log)
        assert fire(env, "Bash", {"command": "cat %s/harness.jsonl" % S}) is None and os.path.getsize(log) == size
        # before the store exists: silent, no folder, no line (a project with the marker but no store, and a folder with neither)
        if store != marker:
            bare = os.path.join(tmp, "bare")
            os.makedirs(os.path.join(bare, marker))
            assert fire(env, "Bash", {"command": "echo x >> %s/harness.jsonl" % S}, cwd=bare) is None and not os.path.exists(os.path.join(bare, store)), "no store yet"
        none = os.path.join(tmp, "none")
        os.makedirs(none)
        assert fire(env, "Bash", {"command": "echo x >> %s/harness.jsonl" % S}, cwd=none) is None and os.listdir(none) == []
        # the hook never fails the tool: garbage in, nothing out
        for raw in (b"", b"not json", b"[]", b"{\"hook_event_name\": \"PreToolUse\"}", b"{\"tool_name\": 5}"):
            done = subprocess.run([sys.executable, "-I", script], input=raw, capture_output=True, env=env, timeout=20)
            assert done.returncode == 0 and not done.stdout.strip(), raw
        if problems:
            print("FAIL record_guard:\n  " + "\n  ".join(problems))
            return 1
        print("PASS record_guard (%d denied, %d allowed spellings)" % (len(DENY) + 4, len(ALLOW)))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        sys.exit(selftest())
    sys.exit(main())
