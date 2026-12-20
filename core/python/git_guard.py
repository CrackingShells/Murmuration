#!/usr/bin/env python3
"""Deny the git commands that destroy work, whatever their spelling: a PreToolUse hook on `Bash` (and on the git MCP tools).

Denied: `git checkout -- <path>` (and `git checkout .`, `-f`, `-p`, `<tree> <path>`), `git restore` that touches the work tree, and `git stash` (push, pop, apply, branch) over
uncommitted changes (`git status --porcelain` in the target directory is not empty, or cannot be run); `git rebase -x` unless the command runs under
`env -u GIT_DIR -u GIT_WORK_TREE`; `git config` writes (reads are allowed); `git push` from a subagent (an event with an `agent_id`; the main thread may push).
`git switch --discard-changes`, `-f` and `-C`, and `git checkout --pathspec-from-file`, are denied over uncommitted changes too. Every other git command is allowed (`--help` and `-h`
included). A deny names the command and the safe form. The guard acts on the agents of this plugin (the profile's `prefix`) and on unprefixed agent types (the built-ins); an
agent type `x:y` of another family is none of its business, and when the profile cannot be read it acts on every agent.

The tree is asked about by `git status --porcelain`, which is given PROBE_SECONDS; when it fails or takes longer the command is denied, and the reason says so. Untracked paths in the plugin's
own store folder (the profile's `store`: the hooks' log and state, made from the first step on) are not counted: they are not work that these commands can lose. An earlier command of
the same line that may change files (a redirection to a file, a program not known to only read, a git command that rewrites the tree) makes a clean tree mean nothing: the command is denied.

The command is read as a shell would read it: simple commands split at `; & | ( ) newline` (quotes, backslashes, `$'..'`, comments, redirections and heredocs respected),
`$( )`, backticks and `<( )` read as commands too, variables assigned earlier in the command expanded, and the git invocation found after assignments, wrappers (`env`, `sudo`,
`xargs`, `find -exec`, `timeout`, ...), `sh -c`, `eval` and path prefixes; global options (`-C`, `-c`, `--git-dir`, ...) are skipped to reach the subcommand and an alias
(`git -c alias.x=restore x`, or one in the user's config, looked up with `git config`) is resolved to what it runs. What cannot be read, a command name or subcommand built from
an expansion that is not known, is denied. Not read: a script file, or an inline program of another language, beyond the git words it spells.

A deny is also one `deny` line in the lab's `harness.jsonl` (`guard: "git"`, `rule`, `command` as the deny shows it, `tool`, and `session_id`, `agent_id`, `type`, `tool_use_id` when the event has
them), written after the deny is printed and only when the lab's store folder exists already: before it, the hook stays silent and makes no folder.

    git_guard.py             read a hook event from stdin, print the deny (nothing when allowed)
    git_guard.py --selftest  the table of spellings, then real events against temporary repositories
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import handback  # noqa: E402  (a sibling script: the hooks' JSON reader and writer)

UNRES, DEEP = "\ue000", "\ue001"   # a value that is not known; a nesting too deep to read
MAX_DEPTH = 8
PROBE_SECONDS = 4   # the bound on each question put to git (status, alias lookup, ref lookup); a probe that takes longer is a failed probe
PROBE_TOTAL = 6     # and on all of them in one hook run (the hook has 10 s): once spent, every further probe fails at once
SPENT = [0.0]
UNREADABLE = "a command the guard could not read"   # the rule of the deny for a command that cannot be read
SHOWN_MAX = 500   # the longest command a `deny` line of the log carries
SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "ash", "fish", "csh", "tcsh")
WRAPPERS = ("command", "builtin", "exec", "nohup", "time", "nice", "ionice", "timeout", "stdbuf", "setsid", "sudo", "doas", "xargs", "find", "watch", "caffeinate",
            "unbuffer", "chronic", "parallel", "busybox", "strace", "flock", "taskset", "chrt", "su", "runuser", "chroot", "nsenter", "firejail", "script")
INTERPRETERS = ("python", "python2", "python3", "perl", "ruby", "node", "nodejs", "deno", "bun", "php", "lua", "awk", "gawk", "osascript", "pwsh", "powershell")
SKIP = ("{", "}", "!", "if", "then", "else", "elif", "fi", "while", "until", "do", "done", "coproc", "function", "select")
DECLARE = ("export", "declare", "local", "readonly", "typeset")
BUILTIN = ("add", "commit", "status", "log", "diff", "show", "branch", "fetch", "pull", "merge", "tag", "remote", "rev-parse", "ls-files", "worktree", "cherry-pick", "revert",
           "reset", "clean", "bisect", "init", "clone", "mv", "rm", "grep", "blame", "describe", "switch", "checkout", "restore", "stash", "rebase", "config", "push", "apply",
           "am", "archive", "submodule", "notes", "reflog", "gc", "fsck", "ls-tree", "cat-file", "rev-list", "show-ref", "update-ref", "symbolic-ref", "for-each-ref",
           "format-patch", "shortlog", "difftool", "mergetool", "range-diff", "sparse-checkout", "maintenance", "help", "version")
VALUE_OPTS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--attr-source")
PASS_OPTS = ("-C", "--git-dir", "--work-tree")   # the global options the status check repeats
CONFIG_READ = ("--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool", "-l", "--list")
CONFIG_WRITE = ("--add", "--unset", "--unset-all", "--replace-all", "--rename-section", "--remove-section", "-e", "--edit")
CONFIG_VERBS = ("set", "unset", "edit", "rename-section", "remove-section")
CONFIG_VALUE_OPTS = ("-f", "--file", "--blob", "--type", "--default", "--comment")
SAFE_STASH = ("list", "show", "create", "store", "drop", "clear")
READ_ONLY = ("cd", "pushd", "popd", "true", "false", ":", "echo", "printf", "cat", "ls", "pwd", "test", "[", "[[", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "sort", "uniq", "date",
             "which", "type", "stat", "file", "basename", "dirname", "realpath", "readlink", "sleep", "export", "unset", "set", "read", "declare", "local", "readonly", "typeset", "id",
             "whoami", "hostname", "uname", "diff", "cmp", "tr", "cut", "find", "tee")   # programs that do not change the files of a work tree (`find` and `tee` are caught below)
TREE_GIT = ("apply", "rm", "mv", "reset", "merge", "cherry-pick", "revert", "am", "pull", "checkout", "switch", "restore", "clean", "stash", "rebase", "submodule", "sparse-checkout")   # git commands that rewrite the tree
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "f": "\f", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
HEX = "0123456789abcdefABCDEF"
NAME = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_"
SPACE = " \t\r"
ENV_ADVICE = "run it as `env -u GIT_DIR -u GIT_WORK_TREE git rebase ...`"


class Cmd:
    """One simple command: its words (UNRES inside a word marks an expansion whose value is not known) and the texts it reads on stdin (heredocs, here-strings)."""

    def __init__(self, words, stdin, writes=False):
        self.words, self.stdin, self.writes = words, stdin, writes   # writes: a redirection to a file other than /dev/null


class Parser:
    """The shell-lite reader of one command text: `run()` fills `out` with the simple commands, nested substitutions first."""

    def __init__(self, text, known, depth):
        self.t, self.v, self.depth = text, known, depth
        self.i, self.out, self.words, self.cur, self.have = 0, [], [], [], False
        self.pending_dash = False
        self.wdiv, self.wrote = False, False
        self.divert, self.stdin, self.pending = None, [], []   # divert: the next word is a redirection target ("file", "heredoc" or "herestr"); pending: [delimiter, strip tabs, index of its command or None]

    def lit(self, s):
        self.cur.append(s)
        self.have = True

    def endword(self):
        if not self.have:
            return
        word, self.cur, self.have = "".join(self.cur), [], False
        kind, self.divert = self.divert, None
        if kind == "heredoc":
            self.pending.append([word, self.pending_dash, None])
        elif kind == "herestr":
            self.stdin.append(word)
        elif kind is None:
            self.words.append(word)
        elif self.wdiv and word != "/dev/null":
            self.wrote = True

    def endcmd(self):
        self.endword()
        words = self.words
        if words and all(is_assign(w) for w in (words[1:] if words[0] in DECLARE else words)):
            for w in words[1:] if words[0] in DECLARE else words:
                self.v[w[:w.index("=")]] = w[w.index("=") + 1:]
        if words or self.stdin or self.wrote or any(p[2] is None for p in self.pending):
            for p in self.pending:
                if p[2] is None:
                    p[2] = len(self.out)
            self.out.append(Cmd(words, self.stdin, self.wrote))
        self.words, self.stdin, self.wrote = [], [], False

    def close(self, i):
        """The index of the `)` that closes the `(` before `i`, quotes and escapes skipped; the end of the text when it never closes."""
        t, depth = self.t, 1
        while i < len(t):
            c = t[i]
            if c == "\\":
                i += 1
            elif c in "'\"":
                j = t.find(c, i + 1)
                i = len(t) if j < 0 else j
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return i
            i += 1
        return len(t)

    def sub(self, inner):
        """A command substitution: its commands are read too, and the word gets a value that is not known."""
        if self.depth + 1 > MAX_DEPTH:
            self.out.append(Cmd([DEEP], []))
        else:
            p = Parser(inner, dict(self.v), self.depth + 1)
            p.run()
            self.out.extend(p.out)
        self.lit(UNRES)

    def expand(self, name, quoted):
        if name not in self.v:
            self.lit(UNRES)
        elif quoted:
            self.lit(self.v[name])
        else:   # unquoted: the value splits into words at its blanks, and an empty value is no word
            for c in self.v[name]:
                if c in " \t\n":
                    self.endword()
                else:
                    self.lit(c)

    def dollar(self, quoted):
        t, i = self.t, self.i
        nx = t[i + 1] if i + 1 < len(t) else ""
        if nx == "(":
            j = self.close(i + 2)
            self.sub(t[i + 2:j])
            self.i = j + 1
        elif nx == "{":
            j = t.find("}", i + 2)
            j = len(t) if j < 0 else j
            name = t[i + 2:j]
            self.expand(name, quoted) if name and all(c in NAME or c.isdigit() for c in name) and not name[0].isdigit() else self.lit(UNRES)
            self.i = j + 1
        elif nx and nx in NAME:
            j = i + 1
            while j < len(t) and (t[j] in NAME or t[j].isdigit()):
                j += 1
            self.expand(t[i + 1:j], quoted)
            self.i = j
        elif nx and (nx.isdigit() or nx in "@*#?$!-"):
            self.lit(UNRES)
            self.i = i + 2
        elif nx == "'" and not quoted:
            self.ansi()
        elif nx == '"' and not quoted:   # $"..." is "..."
            self.i = i + 1
        else:
            self.lit("$")
            self.i = i + 1

    def ansi(self):
        """`$'...'`: the escapes \\xHH, \\NNN, \\uHHHH and the one-letter ones are read, as a shell does."""
        t, i, out = self.t, self.i + 2, []
        while i < len(t) and t[i] != "'":
            c = t[i]
            if c == "\\" and i + 1 < len(t):
                i += 1
                c = t[i]
                if c in "xuU":
                    k = i + 1
                    limit = {"x": 2, "u": 4, "U": 8}[c]
                    while k < len(t) and k - i - 1 < limit and t[k] in HEX:
                        k += 1
                    out.append(chr(int(t[i + 1:k], 16)) if k > i + 1 and int(t[i + 1:k], 16) < 0x110000 else "")
                    i = k - 1
                elif c in "01234567":
                    k = i
                    while k < len(t) and k - i < 3 and t[k] in "01234567":
                        k += 1
                    out.append(chr(int(t[i:k], 8)))
                    i = k - 1
                else:
                    out.append(ESCAPES.get(c, "\\" + c))
            else:
                out.append(c)
            i += 1
        self.lit("".join(out))
        self.i = i + 1

    def backtick(self):
        t = self.t
        j = self.i + 1
        while j < len(t) and t[j] != "`":
            j += 2 if t[j] == "\\" else 1
        self.sub(t[self.i + 1:j].replace("\\`", "`").replace("\\\\", "\\"))
        self.i = j + 1

    def double(self):
        t, n = self.t, len(self.t)
        self.have = True
        self.i += 1
        while self.i < n and t[self.i] != '"':
            c = t[self.i]
            if c == "\\" and self.i + 1 < n:
                nx = t[self.i + 1]
                if nx in '$"\\`':
                    self.lit(nx)
                elif nx != "\n":
                    self.lit("\\" + nx)
                self.i += 2
            elif c == "$":
                self.dollar(True)
            elif c == "`":
                self.backtick()
            else:
                self.lit(c)
                self.i += 1
        self.i += 1

    def redirect(self):
        """A redirection: the operator, the fd before it, and (for `<<` and `<<<`) what the next word is."""
        t, n = self.t, len(self.t)
        if self.have and all(c.isdigit() for c in "".join(self.cur)):
            self.cur, self.have = [], False
        else:
            self.endword()
        j = self.i
        while j < n and t[j] in "<>&|":
            j += 1
        op = t[self.i:j]
        self.i = j
        if op == "<<<":
            self.divert = "herestr"
        elif op.startswith("<<"):
            self.divert, self.pending_dash = "heredoc", t[self.i:self.i + 1] == "-"
            if self.pending_dash:
                self.i += 1
        else:
            self.divert = "file"
            self.wdiv = ">" in op and not op.endswith("&")

    def bodies(self):
        """At a newline: the bodies of the heredocs asked for on the line, up to their delimiters."""
        t, pending = self.t, self.pending
        self.pending = []
        for delim, dash, idx in pending:
            lines = []
            while self.i < len(t):
                j = t.find("\n", self.i)
                j = len(t) if j < 0 else j
                line = t[self.i:j]
                self.i = j + 1
                if (line.lstrip("\t") if dash else line) == delim:
                    break
                lines.append(line)
            if idx is None:
                self.stdin.append("\n".join(lines))
            else:
                self.out[idx].stdin.append("\n".join(lines))

    def run(self):
        t, n = self.t, len(self.t)
        while self.i < n:
            c = t[self.i]
            if c == "\\":
                nx = t[self.i + 1] if self.i + 1 < n else ""
                self.i += 2
                if nx not in ("", "\n"):
                    self.lit(nx)
            elif c == "'":
                j = t.find("'", self.i + 1)
                j = n if j < 0 else j
                self.lit(t[self.i + 1:j])
                self.i = j + 1
            elif c == '"':
                self.double()
            elif c == "$":
                self.dollar(False)
            elif c == "`":
                self.backtick()
            elif c in "<>" and self.i + 1 < n and t[self.i + 1] == "(":   # process substitution
                j = self.close(self.i + 2)
                self.sub(t[self.i + 2:j])
                self.i = j + 1
            elif c in "<>":
                self.redirect()
            elif c == "#" and not self.have:
                j = t.find("\n", self.i)
                self.i = n if j < 0 else j
            elif c in SPACE:
                self.endword()
                self.i += 1
            elif c == "\n":
                self.endword()
                self.i += 1
                self.bodies()
                self.endcmd()
            elif c in ";&|()":
                self.endcmd()
                self.i += 1
            else:
                self.lit(c)
                self.i += 1
        self.endcmd()


def is_assign(w):
    k = w.find("=")
    return k > 0 and w[0] in NAME and all(c in NAME or c.isdigit() for c in w[:k])


def parse_commands(text, known=None, depth=0):
    """The simple commands of `text` as `Cmd`s (words, stdin texts), a command inside `$( )`, backticks or `<( )` before the command that holds it."""
    p = Parser(text, {} if known is None else known, depth)
    p.run()
    return p.out


def base(word):
    """The program a word names: after the last `/`, without `.exe`."""
    name = word[word.rfind("/") + 1:]
    name = name[:-4] if name.endswith(".exe") else name
    return "git" if name.lower() == "git" else name   # a case-insensitive file system runs `GIT` as git


def glob(pat, s):
    """`pat` matches `s`, where UNRES stands for any text."""
    if not pat:
        return not s
    if pat[0] == UNRES:
        return any(glob(pat[1:], s[k:]) for k in range(len(s) + 1))
    return bool(s) and pat[0] == s[0] and glob(pat[1:], s[1:])


def could_be_git(word):
    name = word[word.rfind("/") + 1:]
    return UNRES in name and ("git" in name.lower() or glob(name, "git") or glob(name, "git.exe"))   # `g${E}it`, and `git${IFS}stash`, one word that holds the name and an unknown


def show(words):
    text = " ".join(words).replace(UNRES, "$?")
    return text if len(text) <= 120 else text[:117] + "..."


class Ctx:
    """What a verdict needs besides the command: whether the agent is a subagent, the directory the shell is in (None: not known), and `probe(argv, unset, assign, cwd)`,
    which runs a command and gives (exit code, stdout) or None."""

    def __init__(self, cwd, subagent, probe, touched=False):
        self.cwd, self.subagent, self.probe, self.touched = cwd, subagent, probe, touched   # touched: an earlier command of the line may have changed files

    def at(self, cwd, touched=None):
        return Ctx(cwd, self.subagent, self.probe, self.touched if touched is None else touched)


def deny(rule, shown, why, safe):
    return (rule, shown, why, safe)


def env_words(words, unset, assign):
    """`env`'s own options and assignments, applied in order: (index of the command it runs, unset, assign); an `-S` string is split into words first."""
    i = 0
    while i < len(words):
        w = words[i]
        if w == "--":
            i += 1
            break
        if w in ("-u", "--unset") and i + 1 < len(words):
            unset.add(words[i + 1])
            assign.pop(words[i + 1], None)
            i += 2
        elif w.startswith("--unset=") or (w.startswith("-u") and len(w) > 2 and w[1] != "-"):
            name = w[8:] if w.startswith("--unset=") else w[2:]
            unset.add(name)
            assign.pop(name, None)
            i += 1
        elif w in ("-C", "--chdir") and i + 1 < len(words):
            i += 2
        elif is_assign(w):
            assign[w[:w.index("=")]] = w[w.index("=") + 1:]
            unset.discard(w[:w.index("=")])
            i += 1
        elif w.startswith("-") and w != "-":
            i += 1
        else:
            break
    return i


def scan(words, unset, assign, ctx, depth):
    """The deny for one simple command, or None. `unset` and `assign` are the environment changes in force (env prefixes)."""
    unset, assign = set(unset), dict(assign)
    i = 0
    while i < len(words) and is_assign(words[i]):
        assign[words[i][:words[i].index("=")]] = words[i][words[i].index("=") + 1:]
        unset.discard(words[i][:words[i].index("=")])
        i += 1
    if i == len(words):
        return None
    word, rest = words[i], words[i + 1:]
    prog = base(word)
    if prog == "git":
        return judge(rest, unset, assign, ctx, words[i:])
    if prog.startswith("git-") and UNRES not in prog and len(prog) > 4:
        return judge([prog[4:]] + rest, unset, assign, ctx, words[i:])
    if could_be_git(word):
        return deny("an unreadable command name", show(words[i:]), "the command name `%s` is built from an expansion that is not known, and may be git" % show([word]),
                    "write the program out (`git ...`) so that it can be checked")
    if depth >= MAX_DEPTH:
        return deny("a nesting too deep to read", show(words[i:]), "the command nests shells more than %d deep" % MAX_DEPTH, "write the git command at the top level")
    if prog in SHELLS:
        for k, w in enumerate(rest):
            if w.startswith("-") and not w.startswith("--") and "c" in w[1:]:
                if k + 1 < len(rest):
                    return check_text(rest[k + 1], ctx, depth + 1)
                break
        return None
    if prog == "eval":
        return check_text(" ".join(rest), ctx, depth + 1)
    if prog == "env":
        k = env_words(rest, unset, assign)
        if rest and rest[0] in ("-S", "--split-string") and len(rest) > 1:
            return check_text(" ".join(rest[1:]), ctx, depth + 1)
        return scan(rest[k:], unset, assign, ctx, depth + 1)
    if prog in WRAPPERS:
        for k, w in enumerate(rest):
            p = base(w)
            if p in ("git", "env", "eval") or p.startswith("git-") or p in SHELLS or p in WRAPPERS or UNRES in w:
                d = scan(rest[k:], unset, assign, ctx, depth + 1)
                if d:
                    return d
        return None
    if prog in INTERPRETERS or prog.rstrip("0123456789.") in INTERPRETERS:
        return opaque(rest, unset, assign, ctx)
    return None


def opaque(words, unset, assign, ctx):
    """An inline program of another language: every word `git` in it starts an invocation (quotes, commas and brackets read as blanks), over-approximated to the end of the text."""
    flat = []
    for w in words:
        for c in "'\",[]();{}=":
            w = w.replace(c, " ")
        flat += w.split()
    for k, w in enumerate(flat):
        if base(w) == "git":
            d = judge(flat[k + 1:], unset, assign, ctx, flat[k:])
            if d:
                return d
    return None


def positionals(args, valued):
    """The words of `args` that are not options (an option in `valued` takes the next word), and whether a `--` was seen."""
    out, dash, i = [], False, 0
    while i < len(args):
        a = args[i]
        if a == "--":
            dash = True
            out += args[i + 1:]
            break
        if a in valued:
            i += 1
        elif not a.startswith("-") or a == "-":
            out.append(a)
        i += 1
    return out, dash


def cluster(a, letters):
    """A short-option cluster (`-fq`) that holds one of `letters`."""
    return a.startswith("-") and not a.startswith("--") and any(c in letters for c in a[1:])


def dirty(opts, unset, assign, ctx):
    """(number of changed paths, None), or (None, why it cannot be known): `git status --porcelain` in the directory the command runs in."""
    if ctx.cwd is None or any(UNRES in o for o in opts):
        return None, "the directory is built from an expansion that is not known"
    got = ctx.probe(["git"] + opts + ["--no-optional-locks", "status", "--porcelain"], unset, assign, ctx.cwd)
    if got is None or got[0] != 0:
        return None, "`git status --porcelain` failed in %s (not a repository, git missing, or no answer within %d s)" % (ctx.cwd, PROBE_SECONDS)
    return len([x for x in got[1].split("\n") if x and not own_store(x)]), None


def own_store(line):
    """True for a `git status --porcelain` line of an untracked path in the plugin's own store folder (the profile's `store`): the hooks' records and state, which the plugin makes in the
    project from the first step on. They are no work to lose to `checkout`, `restore` or `stash` (which leave untracked files alone). A tracked file of the store that was changed, and an untracked
    file anywhere else, still count."""
    if not line.startswith("?? "):
        return False
    store = handback.hook_profile()["store"].strip("/")
    path = line[3:].strip('"')
    return bool(store) and ("/" + path.strip("/") + "/").find("/" + store + "/") >= 0


def judge(args, unset, assign, ctx, shown):
    """The deny for `git <args>`: global options skipped, the subcommand resolved through aliases, then the rules."""
    opts, k = [], 0
    while k < len(args):
        a = args[k]
        if a in VALUE_OPTS:
            if a in PASS_OPTS and k + 1 < len(args):
                opts += [a, args[k + 1]]
            k += 2
        elif a.startswith(("--git-dir=", "--work-tree=")):
            opts.append(a)
            k += 1
        elif a.startswith("-") and a != "-":
            k += 1
        else:
            break
    if k >= len(args):
        return None
    sub, rest = args[k], args[k + 1:]
    gl = args[:k]   # every global option, `-c` included: the alias lookup sees them
    for _ in range(6):
        if UNRES in sub:
            return deny("an unreadable subcommand", show(["git"] + args), "the git subcommand `%s` is built from an expansion that is not known" % show([sub]),
                        "write the subcommand out so that it can be checked")
        if sub in BUILTIN:
            break
        got = ctx.probe(["git"] + gl + ["config", "--get", "alias." + sub], unset, assign, ctx.cwd) if ctx.cwd is not None and not any(UNRES in x for x in gl) else None
        if got is None:
            return deny("an alias that cannot be read", show(["git"] + args), "`git %s` is not a git command and its alias could not be looked up" % sub,
                        "run the underlying git command")
        value = got[1].rstrip("\n") if got[0] == 0 else ""
        if not value:
            return None
        if value.startswith("!"):
            return check_text(value[1:], ctx, 1)
        words = Parser(value, {}, MAX_DEPTH)
        words.run()
        flat = [w for c in words.out for w in c.words]
        if not flat:
            return None
        sub, rest = flat[0], flat[1:] + rest
    else:
        return deny("aliases nested too deep", show(["git"] + args), "the alias of `git` nests more than 5 deep", "run the underlying git command")
    cmd = show(["git"] + args)
    where = ctx.cwd if ctx.cwd is not None else "the current directory"
    if rest and rest[0] in ("-h", "--help"):   # git prints its usage and does nothing else, only as the first argument (after `-m` it would be a value)
        return None
    if sub == "push":
        if ctx.subagent:
            return deny("git push from a subagent", cmd, "a subagent does not push", "report the commit SHAs to the lead, who pushes")
        return None
    if sub == "config":
        pos, _ = positionals(rest, CONFIG_VALUE_OPTS)
        flags = [a for a in rest if a.startswith("-")]
        write = any(a in CONFIG_WRITE or a.startswith("--unset") or a.startswith("--replace-all") for a in flags) or bool(pos and pos[0] in CONFIG_VERBS)
        read = any(a in CONFIG_READ or a.startswith("--get") for a in flags) or bool(pos and pos[0] in ("get", "list"))
        if write or (not read and len(pos) >= 2):
            return deny("git config write", cmd, "a `git config` write changes settings that outlive the task", "read with `git config --get <key>` or `git config --list`; the user changes settings")
        return None
    if sub == "rebase":
        exec_ = any(a in ("-x", "--exec") or a.startswith("--exec=") or (cluster(a, "x") and not cluster(a[:a.index("x")], "sXCS")) for a in rest)
        if exec_ and not ("GIT_DIR" in unset and "GIT_WORK_TREE" in unset):
            return deny("git rebase -x without env -u", cmd, "`-x` runs commands with GIT_DIR or GIT_WORK_TREE inherited, and acts on the wrong repository", ENV_ADVICE)
        return None
    if sub == "stash":
        pos, _ = positionals(rest, ())
        if pos and pos[0] in SAFE_STASH:
            return None
        rule, safe = "git stash over uncommitted changes", "commit the work first (`git add -A && git commit`), or leave the tree as it is; `git stash list` and `git stash show` are allowed"
    elif sub == "restore":
        staged = any(a == "--staged" or cluster(a, "S") for a in rest)
        worktree = any(a == "--worktree" or cluster(a, "W") for a in rest)
        if staged and not worktree:
            return None
        rule, safe = "git restore over uncommitted changes", "commit the work first; `git restore --staged <path>` only unstages and is allowed; `git show <rev>:<path>` reads an old version"
    elif sub == "checkout":
        if not checkout_discards(rest, unset, assign, ctx, opts):
            return None
        rule, safe = "git checkout -- over uncommitted changes", "commit the work first; use `git switch <branch>` to change branch and `git show <rev>:<path>` to read an old version"
    elif sub == "switch":
        if not any(a in ("--discard-changes", "-f", "--force", "-C", "--force-create") or a.startswith("--force-create=") or cluster(a, "fC") for a in rest):
            return None
        rule, safe = "git switch that discards changes", "commit the work first; a plain `git switch <branch>` refuses when it would overwrite changes"
    else:
        return None
    n, why = dirty(opts, unset, assign, ctx)
    if n is None:
        return deny(rule, cmd, "%s, so it cannot be told whether there is work to lose" % why, safe)
    if n == 0:
        if ctx.touched:
            return deny(rule, cmd, "the tree is clean now, but an earlier command of this line may change files, so it cannot be told whether there will be work to lose", safe)
        return None
    return deny(rule, cmd, "%d path(s) have uncommitted changes in %s (`git status --porcelain`)" % (n, where), safe)


def checkout_discards(rest, unset, assign, ctx, opts):
    """True when `git checkout <rest>` writes paths from the index or a tree (so it can overwrite work) rather than switching or creating a branch."""
    pos, dash = positionals(rest, ("-b", "-B", "--orphan", "--pathspec-from-file", "-U", "--unified", "--inter-hunk-context", "--conflict"))
    if dash or any(a in ("-f", "--force", "-p", "--patch", "--ours", "--theirs") or a.startswith("--pathspec-from-file") or cluster(a, "fp") for a in rest):
        return True
    if any(a in ("-b", "-B", "--orphan") for a in rest):
        return False
    if len(pos) >= 2 or (len(pos) == 1 and (pos[0] == "." or pos[0][:1] in ":*?[")):
        return True
    if len(pos) == 1 and pos[0] != "-":   # one word: a revision to switch to, or a path
        got = None if ctx.cwd is None else ctx.probe(["git"] + opts + ["rev-parse", "--verify", "--quiet", pos[0] + "^{commit}"], unset, assign, ctx.cwd)
        if got is not None and got[0] == 0:
            return False
        if got is None:
            return True
        # not a commit: a path (on disk or in the index) is restored, anything else is a branch git creates from a remote or refuses: no work is lost
        base_dir = ctx.cwd
        for k in range(len(opts) - 1):
            if opts[k] == "-C":
                base_dir = os.path.join(base_dir, opts[k + 1])
        if os.path.lexists(os.path.join(base_dir, pos[0])) or any(UNRES in o for o in opts):
            return True
        listed = ctx.probe(["git"] + opts + ["ls-files", "--", pos[0]], unset, assign, ctx.cwd)
        return listed is None or listed[0] != 0 or bool(listed[1].strip())
    return False


def check_text(text, ctx, depth=0):
    """The deny for the first denied simple command of `text`, tracking `cd`; None when all are allowed."""
    cwd, touched = ctx.cwd, ctx.touched
    for cmd in parse_commands(text, None, depth):
        w = cmd.words
        while w and w[0] in SKIP:
            if w[0] == "function":   # `function f { git stash; }`: the body follows the `{`
                w = w[w.index("{"):] if "{" in w else w[2:]
            else:
                w = w[1:]
        if w and w[0] == DEEP:
            return deny("a nesting too deep to read", show(w[:1]), "the command nests substitutions more than %d deep" % MAX_DEPTH, "write the git command at the top level")
        if w and base(w[0]) in ("cd", "pushd"):
            args = [a for a in w[1:] if a == "-" or not a.startswith("-")]
            cwd = None if not args or args[0] == "-" or UNRES in args[0] or args[0].startswith("~") or cwd is None else os.path.join(cwd, args[0])
            continue
        here = ctx.at(cwd, touched)
        d = scan(w, (), {}, here, depth)
        if d:
            return d
        touched = touched or cmd.writes or changes_files(w)
        if w and base(w[0]) in SHELLS and not any(a.startswith("-") and not a.startswith("--") and "c" in a[1:] for a in w[1:]):
            for s in cmd.stdin:   # a shell that reads its program from stdin
                d = check_text(s, here, depth + 1)
                if d:
                    return d
    return None


def changes_files(words):
    """True unless the simple command is known to leave the files of a work tree as they are: a program of READ_ONLY (`find` without an action that runs or deletes, `tee` without a file), or a git
    command that does not rewrite the tree. An assignment alone changes nothing."""
    i = 0
    while i < len(words) and is_assign(words[i]):
        i += 1
    if i == len(words):
        return False
    prog, rest = base(words[i]), words[i + 1:]
    if any(UNRES in w for w in words[i:i + 1]):
        return True
    if prog == "git":
        k = 0
        while k < len(rest) and rest[k].startswith("-"):
            k += 2 if rest[k] in VALUE_OPTS else 1
        return k >= len(rest) or UNRES in rest[k] or rest[k] in TREE_GIT or rest[k] not in BUILTIN
    if prog == "find":
        return any(a in ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf", "-fls") for a in rest)
    if prog == "tee":
        return any(not a.startswith("-") for a in rest)
    return prog not in READ_ONLY


def verdict(command, cwd=".", subagent=False, probe=None):
    """None when `command` may run; else (rule, command shown, why, safe form)."""
    return check_text(command, Ctx(cwd, subagent, probe or run_probe))


def run_probe(argv, unset, assign, cwd):
    """Run a git command (what the guard asks of git), in the environment the guarded command would have; (exit code, stdout) or None."""
    import subprocess
    import time
    env = {k: v for k, v in os.environ.items() if k not in unset}
    env.update(assign)
    left = min(PROBE_SECONDS, PROBE_TOTAL - SPENT[0])
    if left <= 0:
        return None
    t0 = time.time()
    try:
        done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=left, stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    finally:
        SPENT[0] += time.time() - t0


def message(d):
    rule, cmd, why, safe = d
    return "Git guard (genuine, sent by the hook that runs you): denied `%s`: %s. Safe form: %s." % (cmd, why, safe)


def tool_verdict(event, probe=None):
    """The deny for a PreToolUse event of `Bash` or of a git MCP tool, or None."""
    name, tin = event.get("tool_name"), event.get("tool_input")
    if not isinstance(name, str) or not isinstance(tin, dict):
        return None
    subagent = bool(event.get("agent_id"))
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) and event.get("cwd") else "."
    if name == "Bash":
        command = tin.get("command")
        return verdict(command, cwd, subagent, probe) if isinstance(command, str) else None
    if name.startswith("mcp__") and "__git_" in name:
        action = name[name.rindex("__git_") + 6:]
        path = tin.get("path") if isinstance(tin.get("path"), str) and tin.get("path") else cwd
        mode = tin.get("mode") if isinstance(tin.get("mode"), str) else (tin.get("action") if isinstance(tin.get("action"), str) else "")
        words = {"push": ["push"], "restore": ["restore"], "stash": ["stash"] + ([mode] if mode else [])}.get(action)
        if words is None:
            return None
        return check_text("git " + " ".join(words), Ctx(path, subagent, probe or run_probe))
    return None


def decide(event, probe=None):
    """(answer, rule, shown) for a PreToolUse event: the deny JSON object with the rule that fired and the command as the deny shows it, or (None, None, None) when it may run."""
    if event.get("hook_event_name") != "PreToolUse" or not handback.ours(event.get("agent_type")):
        return None, None, None
    try:
        d = tool_verdict(event, probe)
    except Exception:   # a command the reader cannot read is denied when it could be git
        text = (event.get("tool_input") or {}).get("command") if isinstance(event.get("tool_input"), dict) else None
        if not (isinstance(text, str) and ("git" in text.lower() or any(c in text for c in "'\"\\$`"))):
            return None, None, None
        return ({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                        "permissionDecisionReason": "Git guard (genuine, sent by the hook that runs you): the git guard could not read this command. Safe form: write the git command plainly."}},
                UNREADABLE, text)
    if d is None:
        return None, None, None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": message(d)}}, d[0], d[1]


def guard(event, probe=None):
    """The hook's answer for a PreToolUse event: the deny JSON object, or None."""
    return decide(event, probe)[0]


def deny_record(event, rule, shown):
    """The `harness.jsonl` line of a deny. The command is the one the deny shows (cut at SHOWN_MAX characters); the ids are those the event carries (the main thread has no `agent_id`),
    and `tool_use_id` ties the line to the denied tool result of the transcript. `guard` tells it from the hand-back check's `deny` line, which has `expected` and no `rule`."""
    shown = shown if isinstance(shown, str) else ""
    rec = dict(event="deny", guard="git", rule=rule, command=shown if len(shown) <= SHOWN_MAX else shown[:SHOWN_MAX] + "...", tool=event.get("tool_name"))
    for key, field in (("session_id", "session_id"), ("agent_id", "agent_id"), ("type", "agent_type"), ("tool_use_id", "tool_use_id")):
        if isinstance(event.get(field), str) and event[field]:
            rec[key] = event[field]
    return rec


def log_deny(event, rule, shown):
    """One `deny` line in the lab's log. Only in a lab whose store folder exists: `handback.log_line` makes the store when it is missing, and the hooks stay silent until the project
    has one (as the budget hooks do, through `lab_root`). Returns the path written, or None."""
    root = handback.lab_root(event)
    if not root:
        return None
    handback.log_line(root, deny_record(event, rule, shown))
    return root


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
            sys.stdout.flush()   # the deny is out before the log is touched: a log that fails or hangs cannot lose it
            try:
                log_deny(event, rule, shown)
            except Exception:
                pass
    except Exception:
        pass
    return 0


# ---- selftest ----

D, C = "dirty", "clean"   # the state of the work tree a table row runs in
S, SD = "store", "store and dirty"   # clean but for the untracked store folder of the plugin; dirty besides
FORMS = [   # (command, verdict, rule or None, tree, subagent): the spellings of each denied command and the allowed commands next to them
    # the plain forms and their safe forms
    ("git checkout -- a.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout -- a.txt", "allow", None, C, False),
    ("git checkout .", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout HEAD -- a.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout HEAD a.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout -f main", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout -p", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout main", "allow", None, D, False),
    ("git checkout -b topic", "allow", None, D, False),
    ("git checkout -b topic main", "allow", None, D, False),
    ("git switch main", "allow", None, D, False),
    ("git checkout a.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git restore a.txt", "deny", "git restore over uncommitted changes", D, False),
    ("git restore .", "deny", "git restore over uncommitted changes", D, False),
    ("git restore --source=HEAD~1 a.txt", "deny", "git restore over uncommitted changes", D, False),
    ("git restore -SW a.txt", "deny", "git restore over uncommitted changes", D, False),
    ("git restore --staged --worktree a.txt", "deny", "git restore over uncommitted changes", D, False),
    ("git restore --staged a.txt", "allow", None, D, False),
    ("git restore -S a.txt", "allow", None, D, False),
    ("git restore a.txt", "allow", None, C, False),
    ("git stash", "deny", "git stash over uncommitted changes", D, False),
    ("git stash push -m x", "deny", "git stash over uncommitted changes", D, False),
    ("git stash -u", "deny", "git stash over uncommitted changes", D, False),
    ("git stash pop", "deny", "git stash over uncommitted changes", D, False),
    ("git stash apply", "deny", "git stash over uncommitted changes", D, False),
    ("git stash save wip", "deny", "git stash over uncommitted changes", D, False),
    ("git stash", "allow", None, C, False),
    ("git stash list", "allow", None, D, False),
    ("git stash show -p", "allow", None, D, False),
    ("git rebase -x 'make test' main", "deny", "git rebase -x without env -u", C, False),
    ("git rebase --exec 'make test' main", "deny", "git rebase -x without env -u", C, False),
    ("git rebase --exec='make test' main", "deny", "git rebase -x without env -u", C, False),
    ("git rebase -xmake main", "deny", "git rebase -x without env -u", C, False),
    ("git rebase -ix make main", "deny", "git rebase -x without env -u", C, False),
    ("env -u GIT_DIR -u GIT_WORK_TREE git rebase -x 'make test' main", "allow", None, C, False),
    ("env -u GIT_WORK_TREE -u GIT_DIR git rebase -x 'make test' main", "allow", None, C, False),
    ("env --unset=GIT_DIR --unset=GIT_WORK_TREE git rebase -x 'make test' main", "allow", None, C, False),
    ("env -uGIT_DIR -uGIT_WORK_TREE git rebase -x t main", "allow", None, C, False),
    ("env -u GIT_DIR git rebase -x 'make test' main", "deny", "git rebase -x without env -u", C, False),
    ("env -u GIT_DIR -u GIT_WORK_TREE GIT_DIR=/x git rebase -x t main", "deny", "git rebase -x without env -u", C, False),
    ("GIT_DIR=/x/.git git rebase -x t main", "deny", "git rebase -x without env -u", C, False),
    ("git rebase main", "allow", None, C, False),
    ("git rebase -i main", "allow", None, C, False),
    ("git config user.name x", "deny", "git config write", C, False),
    ("git config --global core.editor vi", "deny", "git config write", C, False),
    ("git config --unset user.name", "deny", "git config write", C, False),
    ("git config --add remote.origin.fetch x", "deny", "git config write", C, False),
    ("git config -e", "deny", "git config write", C, False),
    ("git config set user.name x", "deny", "git config write", C, False),
    ("git config --file x.cfg a.b c", "deny", "git config write", C, False),
    ("git config user.name", "allow", None, C, False),
    ("git config --get user.name", "allow", None, C, False),
    ("git config --get-regexp '^alias'", "allow", None, C, False),
    ("git config --list", "allow", None, C, False),
    ("git config -l --show-origin", "allow", None, C, False),
    ("git config get user.name", "allow", None, C, False),
    ("git push origin main", "deny", "git push from a subagent", C, True),
    ("git push origin main", "allow", None, C, False),
    ("git push --force origin main", "deny", "git push from a subagent", C, True),
    ("git status", "allow", None, D, True),
    ("git log --oneline", "allow", None, D, True),
    ("git commit -m 'git stash'", "allow", None, D, False),
    ("echo git stash", "allow", None, D, False),
    ("git fetch origin && git merge --no-ff topic", "allow", None, D, False),
    ("git diff -- a.txt", "allow", None, D, False),
    ("git reset --hard", "allow", None, D, False),
    ("ls | grep git", "allow", None, D, False),
    ("git status # git stash", "allow", None, D, False),
    # spellings: spaces, quotes, escapes, ANSI-C and dashed forms
    ("git   restore    .", "deny", "git restore over uncommitted changes", D, False),
    ("git\trestore .", "deny", "git restore over uncommitted changes", D, False),
    ("git 'restore' .", "deny", "git restore over uncommitted changes", D, False),
    ('git "restore" .', "deny", "git restore over uncommitted changes", D, False),
    ("'git' restore .", "deny", "git restore over uncommitted changes", D, False),
    ('g"i"t re""store .', "deny", "git restore over uncommitted changes", D, False),
    ("g\\it res\\tore .", "deny", "git restore over uncommitted changes", D, False),
    ("git $'\\x72estore' .", "deny", "git restore over uncommitted changes", D, False),
    ("$'\\147it' restore .", "deny", "git restore over uncommitted changes", D, False),
    ("git checkout '--' a.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout \"--\" a.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout -\\- a.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git-restore .", "deny", "git restore over uncommitted changes", D, False),
    ("git  \\\n  restore .", "deny", "git restore over uncommitted changes", D, False),
    # global options
    ("git -C sub restore .", "deny", "git restore over uncommitted changes", D, False),
    ("git -C . -C sub stash", "deny", "git stash over uncommitted changes", D, False),
    ("git --no-pager stash", "deny", "git stash over uncommitted changes", D, False),
    ("git -p stash", "deny", "git stash over uncommitted changes", D, False),
    ("git --git-dir=.git --work-tree=. restore .", "deny", "git restore over uncommitted changes", D, False),
    ("git --git-dir .git restore .", "deny", "git restore over uncommitted changes", D, False),
    ("git -c core.pager=cat restore .", "deny", "git restore over uncommitted changes", D, False),
    ("git -c a=b config k v", "deny", "git config write", C, False),
    ("git -C d config k v", "deny", "git config write", C, False),
    ("git -C d push", "deny", "git push from a subagent", C, True),
    # aliases
    ("git -c alias.x=restore x .", "deny", "git restore over uncommitted changes", D, False),
    ("git -c alias.x='restore --staged' x .", "allow", None, D, False),
    ("git -c alias.x='!git stash' x", "deny", "git stash over uncommitted changes", D, False),
    ("git -c alias.x='!f() { git restore .; }; f' x", "deny", "git restore over uncommitted changes", D, False),
    ("git -c alias.a=b -c alias.b=stash a", "deny", "git stash over uncommitted changes", D, False),
    ("git -c alias.x=push x", "deny", "git push from a subagent", C, True),
    ("git -c alias.x=config x k v", "deny", "git config write", C, False),
    ("git cfgalias", "deny", "git config write", C, False),   # `cfgalias` is `config k v` in the fake config of the selftest
    ("git unknown-thing", "allow", None, D, False),
    # environment prefixes and chains
    ("FOO=1 git restore .", "deny", "git restore over uncommitted changes", D, False),
    ("A=1 B=2 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("GIT_DIR=x GIT_WORK_TREE=y git rebase -x t main", "deny", "git rebase -x without env -u", C, False),
    ("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.x GIT_CONFIG_VALUE_0=restore git x .", "deny", "git restore over uncommitted changes", D, False),
    ("true && git stash", "deny", "git stash over uncommitted changes", D, False),
    ("true; git stash", "deny", "git stash over uncommitted changes", D, False),
    ("false || git stash", "deny", "git stash over uncommitted changes", D, False),
    ("echo x | git stash", "deny", "git stash over uncommitted changes", D, False),
    ("sleep 1 & git stash", "deny", "git stash over uncommitted changes", D, False),
    ("echo a\ngit stash", "deny", "git stash over uncommitted changes", D, False),
    ("cd x && git restore .", "deny", "git restore over uncommitted changes", D, False),
    ("cd 'a b' && git restore .", "deny", "git restore over uncommitted changes", D, False),
    ("(cd x; git stash)", "deny", "git stash over uncommitted changes", D, False),
    ("{ git stash; }", "deny", "git stash over uncommitted changes", D, False),
    ("if true; then git stash; fi", "deny", "git stash over uncommitted changes", D, False),
    ("for i in 1; do git restore .; done", "deny", "git restore over uncommitted changes", D, False),
    ("! git stash", "deny", "git stash over uncommitted changes", D, False),
    ("git status && git push", "deny", "git push from a subagent", C, True),
    ("git status\n# git stash", "allow", None, D, False),
    ("git commit -m \"a; git stash\"", "allow", None, D, False),
    ("git commit -m 'a && git restore .'", "allow", None, D, False),
    # paths and wrappers
    ("/usr/bin/git restore .", "deny", "git restore over uncommitted changes", D, False),
    ("/opt/homebrew/bin/git stash", "deny", "git stash over uncommitted changes", D, False),
    ("./git stash", "deny", "git stash over uncommitted changes", D, False),
    ("'/usr/bin/git' stash", "deny", "git stash over uncommitted changes", D, False),
    ("C:/Program\\ Files/Git/bin/git.exe stash", "deny", "git stash over uncommitted changes", D, False),
    ("env git stash", "deny", "git stash over uncommitted changes", D, False),
    ("env -i git stash", "deny", "git stash over uncommitted changes", D, False),
    ("env FOO=1 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("command git stash", "deny", "git stash over uncommitted changes", D, False),
    ("exec git stash", "deny", "git stash over uncommitted changes", D, False),
    ("nohup git stash", "deny", "git stash over uncommitted changes", D, False),
    ("time git stash", "deny", "git stash over uncommitted changes", D, False),
    ("nice -n 5 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("timeout 5 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("sudo -u x git stash", "deny", "git stash over uncommitted changes", D, False),
    ("xargs git stash", "deny", "git stash over uncommitted changes", D, False),
    ("echo . | xargs -n1 git restore", "deny", "git restore over uncommitted changes", D, False),
    ("find . -name x -exec git restore {} \\;", "deny", "git restore over uncommitted changes", D, False),
    ("find . -maxdepth 1 -execdir git stash ';'", "deny", "git stash over uncommitted changes", D, False),
    ("bash -c 'git stash'", "deny", "git stash over uncommitted changes", D, False),
    ("sh -c \"git restore .\"", "deny", "git restore over uncommitted changes", D, False),
    ("bash -lc 'cd x && git stash'", "deny", "git stash over uncommitted changes", D, False),
    ("bash -c \"bash -c 'git stash'\"", "deny", "git stash over uncommitted changes", D, False),
    ("zsh -c 'git push'", "deny", "git push from a subagent", C, True),
    ("eval 'git stash'", "deny", "git stash over uncommitted changes", D, False),
    ("eval git stash", "deny", "git stash over uncommitted changes", D, False),
    ("bash <<EOF\ngit stash\nEOF", "deny", "git stash over uncommitted changes", D, False),
    ("bash <<< 'git stash'", "deny", "git stash over uncommitted changes", D, False),
    ("cat <<EOF\ngit stash\nEOF", "allow", None, D, False),
    ("echo $(git stash)", "deny", "git stash over uncommitted changes", D, False),
    ("echo `git stash`", "deny", "git stash over uncommitted changes", D, False),
    ("echo \"$(git stash)\"", "deny", "git stash over uncommitted changes", D, False),
    ("diff <(git stash) x", "deny", "git stash over uncommitted changes", D, False),
    ("x=$(git restore .)", "deny", "git restore over uncommitted changes", D, False),
    ("git status > out.txt && git stash", "deny", "git stash over uncommitted changes", D, False),
    ("git stash 2>&1", "deny", "git stash over uncommitted changes", D, False),
    ("git stash >/dev/null", "deny", "git stash over uncommitted changes", D, False),
    ("python3 -c \"import subprocess; subprocess.run(['git', 'stash'])\"", "deny", "git stash over uncommitted changes", D, False),
    ("perl -e 'system(\"git\", \"restore\", \".\")'", "deny", "git restore over uncommitted changes", D, False),
    ("python3 -c \"print('hello')\"", "allow", None, D, False),
    # variables
    ("G=git; $G stash", "deny", "git stash over uncommitted changes", D, False),
    ("G=git\n${G} restore .", "deny", "git restore over uncommitted changes", D, False),
    ("G='git stash'; $G", "deny", "git stash over uncommitted changes", D, False),
    ("export G=git && $G stash", "deny", "git stash over uncommitted changes", D, False),
    ("S=stash; git $S", "deny", "git stash over uncommitted changes", D, False),
    ("S=status; git $S", "allow", None, D, False),
    ("git $UNKNOWN", "deny", "an unreadable subcommand", D, False),
    ("$UNKNOWN stash", "deny", "an unreadable command name", D, False),
    ("\"$@\" stash", "deny", "an unreadable command name", D, False),
    ("GIT stash", "deny", "git stash over uncommitted changes", D, False),
    ("g${E}it stash", "deny", "an unreadable command name", D, False),
    ("$(echo git) stash", "deny", "an unreadable command name", D, False),
    ("$HOME/bin/tool stash", "allow", None, D, False),
    ("$HOME/bin/git stash", "deny", "git stash over uncommitted changes", D, False),
    ("echo $UNKNOWN", "allow", None, D, False),
    # round 2: a word that mixes the git name with an unknown, function bodies, `time` with options, the commands the verifier tried
    ("git${IFS}stash", "deny", "an unreadable command name", D, False),
    ("\"git\"${IFS}stash", "deny", "an unreadable command name", D, False),
    ("git${IFS}restore${IFS}.", "deny", "an unreadable command name", D, False),
    ("'git'${IFS}stash", "deny", "an unreadable command name", D, False),
    ("/usr/bin/git${IFS}stash", "deny", "an unreadable command name", D, False),
    ("echo ok; git${IFS}stash", "deny", "an unreadable command name", D, False),
    ("sudo git${IFS}stash", "deny", "an unreadable command name", D, False),
    ("function f { git stash; }; f", "deny", "git stash over uncommitted changes", D, False),
    ("function f() { git restore .; }", "deny", "git restore over uncommitted changes", D, False),
    ("f() { git stash; }; f", "deny", "git stash over uncommitted changes", D, False),
    ("f () {\n git stash\n}\nf", "deny", "git stash over uncommitted changes", D, False),
    ("function f { git status; }; f", "allow", None, D, False),
    ("time -p git stash", "deny", "git stash over uncommitted changes", D, False),
    ("time git stash", "deny", "git stash over uncommitted changes", D, False),
    ("time { git stash; }", "deny", "git stash over uncommitted changes", D, False),
    ("time -p git status", "allow", None, D, False),
    ("stdbuf -oL git stash", "deny", "git stash over uncommitted changes", D, False),
    ("stdbuf -o0 -e0 git restore .", "deny", "git restore over uncommitted changes", D, False),
    ("command -- git stash", "deny", "git stash over uncommitted changes", D, False),
    ("command git stash", "deny", "git stash over uncommitted changes", D, False),
    ("builtin command git stash", "deny", "git stash over uncommitted changes", D, False),
    ("exec git stash", "deny", "git stash over uncommitted changes", D, False),
    ("nohup git stash", "deny", "git stash over uncommitted changes", D, False),
    ("nice -n 10 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("ionice -c3 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("timeout 5 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("timeout --signal=KILL 5 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("setsid git stash", "deny", "git stash over uncommitted changes", D, False),
    ("sudo -u nobody git stash", "deny", "git stash over uncommitted changes", D, False),
    ("sudo -E git restore .", "deny", "git restore over uncommitted changes", D, False),
    ("env FOO=1 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("env -i git stash", "deny", "git stash over uncommitted changes", D, False),
    ("env -- git stash", "deny", "git stash over uncommitted changes", D, False),
    ("env -S 'git stash'", "deny", "git stash over uncommitted changes", D, False),
    ("xargs git stash", "deny", "git stash over uncommitted changes", D, False),
    ("echo . | xargs -n1 git restore", "deny", "git restore over uncommitted changes", D, False),
    ("find . -maxdepth 0 -exec git stash \\;", "deny", "git stash over uncommitted changes", D, False),
    ("find . -name x -execdir git restore . +", "deny", "git restore over uncommitted changes", D, False),
    ("watch -n1 git stash", "deny", "git stash over uncommitted changes", D, False),
    ("caffeinate git stash", "deny", "git stash over uncommitted changes", D, False),
    ("flock /tmp/l git stash", "deny", "git stash over uncommitted changes", D, False),
    ("busybox git stash", "deny", "git stash over uncommitted changes", D, False),
    ("strace -f git stash", "deny", "git stash over uncommitted changes", D, False),
    ("! git stash", "deny", "git stash over uncommitted changes", D, False),
    ("if git stash; then :; fi", "deny", "git stash over uncommitted changes", D, False),
    ("while git stash; do :; done", "deny", "git stash over uncommitted changes", D, False),
    ("for i in 1; do git restore .; done", "deny", "git restore over uncommitted changes", D, False),
    ("{ git stash; }", "deny", "git stash over uncommitted changes", D, False),
    ("(git stash)", "deny", "git stash over uncommitted changes", D, False),
    ("true || git stash", "deny", "git stash over uncommitted changes", D, False),
    ("git stash &", "deny", "git stash over uncommitted changes", D, False),
    ("git stash | cat", "deny", "git stash over uncommitted changes", D, False),
    ("git \\\nstash", "deny", "git stash over uncommitted changes", D, False),
    ("git stash\n", "deny", "git stash over uncommitted changes", D, False),
    ("  git   stash  ", "deny", "git stash over uncommitted changes", D, False),
    ("sh -c 'g\"\"it stash'", "deny", "git stash over uncommitted changes", D, False),
    # round 2: the other ways to discard
    ("git switch --discard-changes main", "deny", "git switch that discards changes", D, False),
    ("git switch -f main", "deny", "git switch that discards changes", D, False),
    ("git switch --force main", "deny", "git switch that discards changes", D, False),
    ("git switch -C topic", "deny", "git switch that discards changes", D, False),
    ("git switch -C topic main", "deny", "git switch that discards changes", D, False),
    ("git switch --force-create topic", "deny", "git switch that discards changes", D, False),
    ("git switch -fq main", "deny", "git switch that discards changes", D, False),
    ("git switch -f main", "allow", None, C, False),
    ("git switch -C topic", "allow", None, C, False),
    ("git switch -c topic", "allow", None, D, False),
    ("git switch --detach main", "allow", None, D, False),
    ("git switch -", "allow", None, D, False),
    ("git checkout --pathspec-from-file=list.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout --pathspec-from-file list.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout HEAD --pathspec-from-file=list.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout --pathspec-from-file=list.txt", "allow", None, C, False),
    ("git restore --pathspec-from-file=list.txt", "deny", "git restore over uncommitted changes", D, False),
    # round 2: false denials fixed
    ("git stash --help", "allow", None, D, False),
    ("git stash -h", "allow", None, D, False),
    ("git restore --help", "allow", None, D, False),
    ("git restore -h", "allow", None, D, False),
    ("git checkout --help", "allow", None, D, False),
    ("git checkout -h", "allow", None, D, False),
    ("git switch -h", "allow", None, D, False),
    ("git config --help", "allow", None, D, False),
    ("git rebase -h", "allow", None, D, False),
    ("git push --help", "allow", None, D, True),
    ("git stash push -m -h", "deny", "git stash over uncommitted changes", D, False),
    ("git stash save -h x", "deny", "git stash over uncommitted changes", D, False),
    ("git checkout feature", "allow", None, D, False),
    ("git checkout origin/feature", "allow", None, D, False),
    ("git checkout feature", "allow", None, C, False),
    ("git checkout a.txt", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout -- feature", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout feature other", "deny", "git checkout -- over uncommitted changes", D, False),
    ("git checkout feature/x.py", "allow", None, D, False),
    # round 2: a clean tree that an earlier command of the line may dirty
    ("echo x > a.txt && git stash", "deny", "git stash over uncommitted changes", C, False),
    ("echo x >> a.txt; git restore a.txt", "deny", "git restore over uncommitted changes", C, False),
    ("> a.txt; git checkout -- a.txt", "deny", "git checkout -- over uncommitted changes", C, False),
    ("touch b.txt && git stash -u", "deny", "git stash over uncommitted changes", C, False),
    ("sed -i s/a/b/ a.txt && git stash", "deny", "git stash over uncommitted changes", C, False),
    ("make && git stash", "deny", "git stash over uncommitted changes", C, False),
    ("./gen.sh; git restore .", "deny", "git restore over uncommitted changes", C, False),
    ("git apply p.diff && git stash", "deny", "git stash over uncommitted changes", C, False),
    ("git rm a.txt && git stash", "deny", "git stash over uncommitted changes", C, False),
    ("$X; git stash", "deny", "an unreadable command name", C, False),
    ("tee a.txt </dev/null; git stash", "deny", "git stash over uncommitted changes", C, False),
    ("find . -delete; git stash", "deny", "git stash over uncommitted changes", C, False),
    ("git status && git stash", "allow", None, C, False),
    ("git add -A && git commit -m x && git stash", "allow", None, C, False),
    ("ls && git stash", "allow", None, C, False),
    ("echo hi >/dev/null && git stash", "allow", None, C, False),
    ("echo hi 2>&1 && git stash", "allow", None, C, False),
    ("cd x && git stash", "allow", None, C, False),
    ("G=1; git stash", "allow", None, C, False),
    ("find . -name x && git stash", "allow", None, C, False),
    # round 2: the git MCP tools (`mcp__<server>__git_<tool> <input as JSON>`)
    ("mcp__git-cmds__git_push {}", "deny", "git push from a subagent", C, True),
    ("mcp__git-cmds__git_push {}", "allow", None, C, False),
    ("mcp__git-cmds__git_stash {}", "deny", "git stash over uncommitted changes", D, False),
    ("mcp__git-cmds__git_stash {\"mode\": \"list\"}", "allow", None, D, False),
    ("mcp__git-cmds__git_restore {\"path\": \"/work\"}", "deny", "git restore over uncommitted changes", D, False),
    ("mcp__git-cmds__git_restore {}", "allow", None, C, False),
    ("mcp__git-cmds__git_status {}", "allow", None, D, False),
    ("mcp__other__git_commit {}", "allow", None, D, True),
    # the plugin's own store folder (untracked) is no work to lose; a change next to it still is
    ("git checkout -- a.txt", "allow", None, S, False),
    ("git restore a.txt", "allow", None, S, False),
    ("git stash", "allow", None, S, False),
    ("git switch -f main", "allow", None, S, False),
    ("git checkout -- a.txt", "deny", "git checkout -- over uncommitted changes", SD, False),
    ("git stash", "deny", "git stash over uncommitted changes", SD, False),
    ("echo x > a.txt && git stash", "deny", "git stash over uncommitted changes", S, False),
    ("mcp__git-cmds__git_stash {}", "allow", None, S, False),
]
ALIASES = {"cfgalias": "config k v"}   # the user's config in the selftest


def fake_probe(tree):
    """A probe that answers as git would in a tree that is `dirty` or `clean`, with the aliases of ALIASES; the refs `main`, `HEAD` and `topic` exist."""
    def probe(argv, unset, assign, cwd):
        if "status" in argv:
            store = handback.hook_profile()["store"]
            return 0, {D: " M a.txt\n", S: "?? %s/\n" % store, SD: " M a.txt\n?? %s/\n" % store}.get(tree, "")
        if "ls-files" in argv:   # the index holds a.txt and src/x.py
            return 0, "a.txt\n" if argv[-1] == "a.txt" else ""
        if "rev-parse" in argv:
            ref = argv[-1][:-len("^{commit}")]
            return (0 if ref in ("main", "HEAD", "topic", "HEAD~1") else 1), ""
        if argv[-3:-1] == ["config", "--get"] or "--get" in argv:
            name = argv[-1][len("alias."):]
            for k, a in enumerate(argv):   # `-c alias.x=value` is visible to the lookup, as to git
                if a == "-c" and argv[k + 1].startswith("alias." + name + "="):
                    return 0, argv[k + 1].split("=", 1)[1] + "\n"
            for k, v in assign.items():   # GIT_CONFIG_KEY_n / GIT_CONFIG_VALUE_n
                if k.startswith("GIT_CONFIG_KEY_") and v == "alias." + name:
                    return 0, assign.get("GIT_CONFIG_VALUE_" + k[len("GIT_CONFIG_KEY_"):], "") + "\n"
            return (0, ALIASES[name] + "\n") if name in ALIASES else (1, "")
        return 1, ""
    return probe


def selftest():
    import json
    import subprocess
    import tempfile
    handback.pin_selftest_profile()   # the research profile's prefix, `murmuration-research:`, and its alias `murmuration:`
    bad = []

    def row(command, tree, sub):
        """The verdict of a table row: a Bash command, or a git MCP tool call written `mcp__<server>__git_<tool> <input JSON>`."""
        if command.startswith("mcp__"):
            name, _, js = command.partition(" ")
            event = dict(hook_event_name="PreToolUse", tool_name=name, tool_input=json.loads(js or "{}"), cwd="/work")
            if sub:
                event["agent_id"] = "a1"
            return tool_verdict(event, fake_probe(tree))
        return verdict(command, "/work", sub, fake_probe(tree))
    for command, want, rule, tree, sub in FORMS:
        got = row(command, tree, sub)
        if (got is None) != (want == "allow") or (got and got[0] != rule):
            bad.append("%r (%s, %s): wanted %s %s, got %s" % (command, tree, "subagent" if sub else "main", want, rule, got and got[0]))
    assert not bad, "\n".join(bad)
    for command, want, rule, tree, sub in FORMS:   # a deny names the command and the safe form
        got = row(command, tree, sub)
        if got:
            text = message(got)
            assert "`" in text and "Safe form:" in text and got[3] in text, text
    # a probe that fails: a destructive command over a tree that cannot be checked is denied, and says why
    assert "1 path(s)" in row("git stash", SD, False)[2] and "1 path(s)" in row("git stash", D, False)[2], "the store is not counted"
    got = verdict("git stash", "/work", False, lambda *a: None)
    assert got and "failed in" in got[2], got
    assert verdict("git stash", None, False, lambda *a: (0, "")) and "not known" in verdict("git stash", None, False, lambda *a: (0, ""))[2]
    assert verdict("cd ~ && git stash", "/work", False, fake_probe(D)), "a `cd` to a place that is not known is not a clean tree"
    assert verdict("x=" + "$(" * 20 + "git stash" + ")" * 20, "/work", False, fake_probe(D)), "nesting beyond the limit is denied"
    # a probe that takes too long is a failed probe, and the budget of a run is bounded
    keep = (PROBE_SECONDS, PROBE_TOTAL, SPENT[0])
    try:
        import time
        globals().update(PROBE_SECONDS=1, PROBE_TOTAL=1.5)
        SPENT[0] = 0.0
        t0 = time.time()
        assert run_probe([sys.executable, "-c", "import time; time.sleep(30)"], (), {}, ".") is None and time.time() - t0 < 3, "a probe is cut at PROBE_SECONDS"
        assert run_probe([sys.executable, "-c", "import time; time.sleep(30)"], (), {}, ".") is None and SPENT[0] >= 1.4, "the second probe gets what is left"
        t0 = time.time()
        assert run_probe([sys.executable, "-c", "pass"], (), {}, ".") is None and time.time() - t0 < 0.5, "a spent budget fails every probe at once"
    finally:
        globals().update(PROBE_SECONDS=keep[0], PROBE_TOTAL=keep[1])
        SPENT[0] = keep[2]
    got = verdict("git stash", "/work", False, lambda *a: None)
    assert got and "no answer within" in got[2] and "so it cannot be told" in got[2], got
    # scope: this plugin's agents and the unprefixed built-ins are guarded, another family's are not
    scope = [   # (agent_type, guarded): the guard acts on this plugin's prefix and on unprefixed types, not on another family's
        ("murmuration-research:author", True), ("murmuration:author", True), ("general-purpose", True), ("Explore", True), (None, True), ("", True), ("murmuration-software:implementer", False),
        ("other:implementer", False), ("x:y", False), ("murmuration:", True), ("murmuration-research:", True), (7, True)]
    for kind, guarded in scope:
        ev = dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input=dict(command="git push"), cwd="/work", agent_id="a1", agent_type=kind)
        assert (guard(ev, fake_probe(C)) is not None) == guarded, (kind, guarded)
    # every hook row of a plugin points at an entrypoint that exists: checked by the repository's core check
    # real events, real repositories, through the hook script itself
    def git(cwd, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        subprocess.run(["git"] + list(args), cwd=cwd, env=env, check=True, capture_output=True)

    def fire(cwd, command, **kw):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "CLAUDE_PROJECT_DIR"}   # a lab of the caller's own is not a place for these denies
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        proc = subprocess.run([sys.executable, os.path.abspath(__file__)], input=json.dumps(dict(hook_event_name="PreToolUse", tool_name="Bash", cwd=cwd, tool_input=dict(command=command), **kw)),
                              capture_output=True, text=True, env=env, encoding="utf-8")
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)["hookSpecificOutput"] if proc.stdout else None

    with tempfile.TemporaryDirectory() as tmp:
        repo = os.path.join(tmp, "repo")
        os.makedirs(os.path.join(repo, "sub"))
        git(repo, "init", "-q", "-b", "main")
        with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("one\n")
        git(repo, "add", "a.txt")
        git(repo, "commit", "-q", "-m", "first")
        assert fire(repo, "git restore a.txt") is None and fire(repo, "git stash") is None and fire(repo, "git checkout -- a.txt") is None, "a clean tree has nothing to lose"
        with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("two\n")
        for command in ("git restore a.txt", "git stash", "git checkout -- a.txt", "git checkout a.txt", "git -C %s restore ." % repo, "cd sub && git restore ..", "git --git-dir=.git --work-tree=. stash"):
            out = fire(repo if "-C" not in command else tmp, command)
            assert out and out["permissionDecision"] == "deny" and "uncommitted changes" in out["permissionDecisionReason"] and "Safe form" in out["permissionDecisionReason"], (command, out)
        assert fire(repo, "git restore --staged a.txt") is None and fire(repo, "git checkout main") is None and fire(repo, "git status") is None
        git(repo, "config", "alias.co", "checkout")
        git(repo, "config", "alias.unst", "!git stash")
        for command in ("git co -- a.txt", "git unst"):
            assert fire(repo, command), "an alias in the user's config is resolved: " + command
        assert fire(repo, "git config --get alias.co") is None and fire(repo, "git config core.x y"), "config reads pass, writes do not"
        assert fire(repo, "git push") is None and fire(repo, "git push", agent_id="a1", agent_type="murmuration:author"), "the main thread may push, a subagent may not"
        assert fire(repo, "git push", agent_id="a1", agent_type="x:y") is None, "another family's subagent is none of this guard's business"
        assert fire(repo, "git push", agent_id="a1", agent_type="general-purpose"), "a built-in subagent is guarded"
        assert fire(repo, "git checkout feature") is None and fire(repo, "git switch -f main") and fire(repo, "git stash --help") is None, "false denials gone, switch -f denied"
        # the log: a deny is one `deny` line when the lab's store exists, and nothing at all (no line, no folder) when it does not
        before = sorted(os.listdir(repo))
        store = os.path.join(repo, handback.hook_profile()["store"])
        log = os.path.join(store, handback.LOG)
        assert fire(repo, "git stash", session_id="s1", tool_use_id="toolu_1") and not os.path.exists(store) and sorted(os.listdir(repo)) == before, "no store: the deny is silent in the log and makes no folder"
        os.makedirs(store)

        def lines():
            if not os.path.exists(log):
                return []
            with open(log, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh.read().splitlines()]
        assert lines() == [], "a store with no deny yet has no line"
        assert fire(repo, "git status") is None and fire(repo, "git push", agent_id="a1", agent_type="x:y") is None and lines() == [], "an allowed command logs nothing"
        assert fire(repo, "git stash", session_id="s1", tool_use_id="toolu_1")
        (one,) = lines()
        assert (one["event"], one["guard"], one["rule"], one["command"], one["tool"]) == ("deny", "git", "git stash over uncommitted changes", "git stash", "Bash"), one
        assert (one["session_id"], one["tool_use_id"]) == ("s1", "toolu_1") and "agent_id" not in one and "type" not in one and one["t"], "the main thread has no agent id: %s" % one
        assert fire(repo, "git push", agent_id="a1", agent_type="murmuration:author", session_id="s1")
        assert fire(repo, "true && git restore a.txt")
        got = lines()
        assert len(got) == 3 and (got[1]["rule"], got[1]["agent_id"], got[1]["type"]) == ("git push from a subagent", "a1", "murmuration:author"), got
        assert got[2]["command"] == "git restore a.txt" and got[2]["rule"] == "git restore over uncommitted changes", "the command is the one the deny shows: %s" % got[2]
        assert sorted(os.listdir(store)) == [handback.LOG], "the log is the only thing a deny makes in the store"
        os.remove(log)
        os.mkdir(log)   # a log that cannot be written must not lose the deny
        out = fire(repo, "git stash")
        assert out and out["permissionDecision"] == "deny" and "Safe form" in out["permissionDecisionReason"], "a log that fails does not lose the deny"
        os.rmdir(log)
        os.rmdir(store)
        # the line of a command the guard cannot read, and a long command
        rec = deny_record(dict(tool_name="Bash", session_id="s9", agent_id="a2", agent_type="general-purpose"), UNREADABLE, "x" * 2000)
        assert rec["rule"] == UNREADABLE and rec["command"] == "x" * SHOWN_MAX + "..." and rec["agent_id"] == "a2" and rec["tool"] == "Bash", rec
        tool_verdict_was = tool_verdict
        try:
            globals()["tool_verdict"] = lambda event, probe=None: 1 / 0
            ans, rule, shown = decide(dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input=dict(command="git 'stash"), cwd=repo))
            assert ans and rule == UNREADABLE and shown == "git 'stash" and "could not read" in ans["hookSpecificOutput"]["permissionDecisionReason"], (ans, rule, shown)
            assert decide(dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input=dict(command="ls"), cwd=repo)) == (None, None, None)
        finally:
            globals()["tool_verdict"] = tool_verdict_was
        git(repo, "stash")
        assert fire(repo, "echo x > a.txt && git stash") and fire(repo, "git status && git stash") is None, "a clean tree that a chain may dirty is not clean"
        # the plugin's own store folder: untracked, it is no work to lose; a tracked file of it that changed, and an untracked file elsewhere, still are
        store = os.path.join(repo, handback.hook_profile()["store"])
        os.makedirs(os.path.join(store, ".harness"))
        for name in ("harness.jsonl", os.path.join(".harness", "state")):
            with open(os.path.join(store, name), "w", encoding="utf-8", newline="\n") as fh:
                fh.write("{}\n")
        assert fire(repo, "git checkout -- a.txt") is None and fire(repo, "git stash") is None and fire(repo, "git restore a.txt") is None, "an untracked store is not a dirty tree"
        with open(os.path.join(repo, "new.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("x\n")
        out = fire(repo, "git stash")
        assert out and "1 path(s)" in out["permissionDecisionReason"], "an untracked file elsewhere counts, the store does not: %s" % out
        os.remove(os.path.join(repo, "new.txt"))
        git(repo, "add", "-f", os.path.join(handback.hook_profile()["store"], "harness.jsonl"))
        git(repo, "commit", "-q", "-m", "records")
        assert fire(repo, "git stash") is None, "a tracked store file that did not change is nothing"
        with open(os.path.join(store, "harness.jsonl"), "a", encoding="utf-8", newline="\n") as fh:
            fh.write("{}\n")
        out = fire(repo, "git stash")
        assert out and "1 path(s)" in out["permissionDecisionReason"], "a tracked store file that changed is work: %s" % out
        git(repo, "checkout", "--", os.path.join(handback.hook_profile()["store"], "harness.jsonl"))
        os.environ.pop("CLAUDE_PLUGIN_ROOT", None)   # no profile: the hooks act on every agent
        assert fire(repo, "git push", agent_id="a1", agent_type="x:y"), "with no readable profile the guard acts on every agent"
        assert fire(tmp, "git stash") and "failed in" in fire(tmp, "git stash")["permissionDecisionReason"], "not a repository: cannot be checked, denied with the reason"
        assert fire(repo, "git rebase -x true main") and fire(repo, "env -u GIT_DIR -u GIT_WORK_TREE git rebase -x true main") is None
        with open(os.path.join(tmp, "events.txt"), "w", encoding="utf-8", newline="\n"):
            pass
        for raw in ("not json", "[]", "null", '{"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": "x"}',
                    '{"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": 5}}', '{"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "git stash"}}'):
            proc = subprocess.run([sys.executable, os.path.abspath(__file__)], input=raw, capture_output=True, text=True, encoding="utf-8")
            assert proc.returncode == 0 and proc.stdout == "", (raw, proc.stdout, proc.stderr)
    print("PASS git_guard (%d forms)" % len(FORMS))


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        selftest()
        sys.exit(0)
    try:
        code = main()
    except Exception:
        code = 0
    sys.exit(code)
