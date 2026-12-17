#!/usr/bin/env python3
"""The worktree lifecycle of a leaf of your roadmap: create it, clean it, list it (Python standard library only; no plugin names anything here, the profile drives the folders).

    leaf.py [--project DIR] new GROUP/LEAF [--base BRANCH]     worktree + branch task/<slug> + a target dir for cargo; prints a JSON record
    leaf.py [--project DIR] done SLUG                          remove the worktree, the branch and the target dir of a merged leaf with nothing uncommitted
    leaf.py [--project DIR] list                               open leaves, their disk use, and leftovers where the record and the disk disagree
    leaf.py --selftest

Layout, from the project (the main checkout, found even when run inside one of its worktrees): worktree `<project>-worktrees/<slug>`, cargo target `<project>-worktrees/.targets/<slug>`
(outside the worktree, so it never dirties it; the lead exports it as CARGO_TARGET_DIR), records in `<project>/<store>/leaves.jsonl` (`store` from the plugin's profile.json; one JSON
event per line, appended). GROUP/LEAF is any two names you choose for the leaf (a group of leaves, then the leaf); SLUG is `<group>-<leaf>` with `_` written `-`. The base is the branch the main checkout is on, or --base.

Git safety: git runs with an explicit cwd and GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE and GIT_COMMON_DIR removed; it never writes config, never runs checkout --, restore or stash, and `done` has
no force: it refuses unless `git branch --merged <base>` lists the branch and `git status` is clean, then `git worktree remove` and `git branch -d` (which refuse by themselves otherwise).
"""
import sys

sys.dont_write_bytecode = True
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PART = re.compile(r"^[a-z0-9][a-z0-9_]*$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")
RECORDS = "leaves.jsonl"


class LeafError(Exception):
    """A refusal or a failure whose message is meant to be shown."""


def git(cwd, *args, check=True):
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV_DROP}
    p = subprocess.run(["git"] + list(args), cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    if check and p.returncode:
        raise LeafError("git %s: %s" % (" ".join(args[:2]), p.stderr.strip() or p.stdout.strip() or "exit %d" % p.returncode))
    return p.stdout.strip() if check else p


def main_checkout(start):
    """The main checkout's root, whether `start` is in it or in one of its linked worktrees."""
    common = git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if os.path.basename(common) != ".git":
        raise LeafError("%s is not in a repository with a main checkout (common git dir %s)" % (start, common))
    return os.path.dirname(common)


def layout(project, slug):
    root = project + "-worktrees"
    return {"worktree": os.path.join(root, slug), "target": os.path.join(root, ".targets", slug), "branch": "task/" + slug}


def slug_of(spec):
    parts = spec.split("/")
    if len(parts) != 2 or not all(PART.match(p) for p in parts):
        raise LeafError("expected GROUP/LEAF, two names of lowercase letters, digits and _ (got %r)" % spec)
    return "-".join(p.replace("_", "-") for p in parts)


def records_path(project, store):
    return os.path.join(project, store, RECORDS)


def read_records(project, store):
    try:
        with open(records_path(project, store), encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except FileNotFoundError:
        return []


def record(project, store, event):
    path = records_path(project, store)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(dict(event, at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())), sort_keys=True) + "\n")


def open_leaves(project, store):
    """{slug: its `new` record} for the leaves with no later `done`."""
    out = {}
    for r in read_records(project, store):
        if r.get("event") == "new":
            out[r["slug"]] = r
        elif r.get("event") == "done":
            out.pop(r["slug"], None)
    return out


def current_branch(cwd):
    p = git(cwd, "symbolic-ref", "--short", "-q", "HEAD", check=False)
    if p.returncode or not p.stdout.strip():
        raise LeafError("the main checkout has no branch checked out (detached HEAD): pass --base")
    return p.stdout.strip()


def branch_exists(project, branch):
    return git(project, "show-ref", "--verify", "--quiet", "refs/heads/" + branch, check=False).returncode == 0


def disk_use(path):
    """Bytes below `path` (symlinks are counted, not followed); 0 when it is missing."""
    total, stack = 0, [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    else:
                        total += e.stat(follow_symlinks=False).st_size
        except OSError:
            pass
    return total


def new_leaf(project, store, spec, base=None):
    slug = slug_of(spec)
    project = main_checkout(project)
    p = layout(project, slug)
    base = base or current_branch(project)
    if not branch_exists(project, base):
        raise LeafError("base branch %s does not exist" % base)
    if branch_exists(project, p["branch"]):
        raise LeafError("branch %s already exists" % p["branch"])
    for key in ("worktree", "target"):
        if os.path.lexists(p[key]):
            raise LeafError("%s already exists: %s" % (key, p[key]))
    os.makedirs(os.path.dirname(p["worktree"]), exist_ok=True)
    git(project, "worktree", "add", "-b", p["branch"], p["worktree"], base)
    os.makedirs(p["target"])
    rec = dict(p, event="new", slug=slug, base=base, project=project)
    record(project, store, rec)
    return rec


def close_leaf(project, store, slug):
    if not SLUG.match(slug):
        raise LeafError("not a leaf slug: %r" % slug)
    project = main_checkout(project)
    p = layout(project, slug)
    rec = open_leaves(project, store).get(slug, {})
    base = rec.get("base") or current_branch(project)
    if not branch_exists(project, p["branch"]):
        raise LeafError("branch %s does not exist: nothing to close (see `list`)" % p["branch"])
    merged = [b.lstrip("*+ ").strip() for b in git(project, "branch", "--merged", base).splitlines()]
    if p["branch"] not in merged:
        raise LeafError("branch %s is not merged into %s: merge it first (there is no force)" % (p["branch"], base))
    if os.path.isdir(p["worktree"]):
        if git(p["worktree"], "status", "--porcelain", "--untracked-files=all"):
            raise LeafError("the worktree %s has uncommitted work: commit or discard it yourself first" % p["worktree"])
        git(project, "worktree", "remove", p["worktree"])
    git(project, "worktree", "prune")
    git(project, "branch", "-d", p["branch"])
    if os.path.isdir(p["target"]) and not os.path.islink(p["target"]):
        shutil.rmtree(p["target"])
    elif os.path.lexists(p["target"]):
        os.unlink(p["target"])
    for folder in (os.path.dirname(p["target"]), os.path.dirname(p["worktree"])):   # the shared folders go with the last leaf
        try:
            os.rmdir(folder)
        except OSError:
            pass
    record(project, store, {"event": "done", "slug": slug, "branch": p["branch"], "base": base})
    return dict(p, slug=slug, base=base)


def list_leaves(project, store):
    """One row per leaf known by a record or by the disk: slug, branch, worktree, target, bytes, and `issues` (empty when record and disk agree)."""
    project = main_checkout(project)
    opened = open_leaves(project, store)
    slugs = set(opened)
    root = project + "-worktrees"
    for folder in (root, os.path.join(root, ".targets")):
        try:
            slugs |= {n for n in os.listdir(folder) if SLUG.match(n)}
        except OSError:
            pass
    slugs |= {b[len("task/"):] for b in git(project, "for-each-ref", "--format=%(refname:short)", "refs/heads/task/").splitlines()}
    rows = []
    for slug in sorted(slugs):
        p = layout(project, slug)
        have = {"worktree": os.path.isdir(p["worktree"]), "target": os.path.isdir(p["target"]), "branch": branch_exists(project, p["branch"])}
        issues = [] if slug in opened else ["no open record"]
        issues += ["%s missing on disk" % k for k, v in have.items() if not v and slug in opened]
        issues += ["%s present but %s" % (k, "no open record" if slug not in opened else "unexpected") for k, v in have.items() if v and slug not in opened and k != "branch"]
        if slug not in opened and have["branch"] and not (have["worktree"] or have["target"]):
            issues = ["branch without record or worktree"]
        rows.append(dict(p, slug=slug, bytes=disk_use(p["worktree"]) + disk_use(p["target"]), issues=issues))
    return rows


def _utf8_stdio():
    """Reports are UTF-8 on every OS, whatever the locale (check_text_io.py requires it of every script that ships)."""
    for stream, extra in ((sys.stdin, {}), (sys.stdout, {"newline": "\n"}), (sys.stderr, {"newline": "\n"})):
        try:
            stream.reconfigure(encoding="utf-8", **extra)
        except (AttributeError, ValueError, OSError):
            pass


def selftest():
    root = tempfile.mkdtemp(prefix="leafself-")
    ok = []
    def check(name, cond):
        ok.append(name)
        if not cond:
            raise AssertionError(name)
    def refuses(fn, *a):
        try:
            fn(*a)
        except LeafError:
            return True
        return False
    saved = {k: os.environ.get(k) for k in GIT_ENV_DROP}
    ident = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    saved.update({k: os.environ.get(k) for k in ident})
    try:
        os.environ.update(ident)
        os.environ["GIT_DIR"] = os.path.join(root, "bogus")   # must be ignored by every call
        os.environ["GIT_WORK_TREE"] = os.path.join(root, "bogus")
        repo = os.path.join(root, "proj")
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "main")
        with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("a\n")
        git(repo, "add", "a.txt")
        git(repo, "commit", "-q", "-m", "init")
        repo = main_checkout(repo)
        r = new_leaf(repo, "store", "camp_x/leaf_y")
        check("slug", r["slug"] == "camp-x-leaf-y" and r["branch"] == "task/camp-x-leaf-y")
        check("worktree and target exist", os.path.isdir(r["worktree"]) and os.path.isdir(r["target"]) and r["worktree"].startswith(repo + "-worktrees"))
        check("branch from base", git(repo, "rev-parse", r["branch"]) == git(repo, "rev-parse", "main"))
        check("recorded", [e["event"] for e in read_records(repo, "store")] == ["new"])
        check("refuses an existing branch", refuses(new_leaf, repo, "store", "camp_x/leaf_y"))
        git(repo, "branch", "task/other-leaf")
        check("refuses a branch of another leaf", refuses(new_leaf, repo, "store", "other/leaf"))
        os.makedirs(layout(repo, "path-taken")["worktree"])
        check("refuses an existing path", refuses(new_leaf, repo, "store", "path/taken"))
        check("refuses a bad name", refuses(new_leaf, repo, "store", "../x/y") and refuses(new_leaf, repo, "store", "single"))
        with open(os.path.join(r["target"], "blob"), "wb") as fh:
            fh.write(b"x" * 1000)
        rows = {x["slug"]: x for x in list_leaves(repo, "store")}
        check("list: open leaf with disk use", rows["camp-x-leaf-y"]["issues"] == [] and rows["camp-x-leaf-y"]["bytes"] >= 1000)
        check("list: leftovers", "branch without record or worktree" in rows["other-leaf"]["issues"] and rows["path-taken"]["issues"])
        git(repo, "branch", "-D", "task/other-leaf")
        os.rmdir(layout(repo, "path-taken")["worktree"])
        with open(os.path.join(r["worktree"], "b.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("b\n")
        git(r["worktree"], "add", "b.txt")
        git(r["worktree"], "commit", "-q", "-m", "work")
        check("done refuses an unmerged branch", refuses(close_leaf, repo, "store", r["slug"]) and os.path.isdir(r["worktree"]))
        git(repo, "merge", "-q", "--no-ff", "-m", "merge", r["branch"])
        with open(os.path.join(r["worktree"], "dirty.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("d\n")
        check("done refuses uncommitted work", refuses(close_leaf, repo, "store", r["slug"]) and os.path.exists(os.path.join(r["worktree"], "dirty.txt")))
        os.unlink(os.path.join(r["worktree"], "dirty.txt"))
        close_leaf(repo, "store", r["slug"])
        check("done removed worktree, target and branch", not os.path.lexists(r["worktree"]) and not os.path.lexists(r["target"]) and not branch_exists(repo, r["branch"]))
        check("done recorded", [e["event"] for e in read_records(repo, "store")] == ["new", "done"] and open_leaves(repo, "store") == {})
        check("the shared folders went with the last leaf", not os.path.exists(repo + "-worktrees"))
        check("list empty after done", list_leaves(repo, "store") == [])
        r2 = new_leaf(repo, "store", "c/d")
        shutil.rmtree(r2["target"])
        check("list: record and disk disagree", list_leaves(repo, "store")[0]["issues"] == ["target missing on disk"])
        check("done refuses an unknown leaf", refuses(close_leaf, repo, "store", "nope"))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(root, ignore_errors=True)
    check("nothing left behind", not os.path.exists(root))
    print("PASS: leaf selftest (%d checks)" % len(ok))
    return 0


def run(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="leaf.py", description=__doc__.split("\n")[0])
    ap.add_argument("--project", default=os.getcwd())
    ap.add_argument("--plugin-root", default=os.path.dirname(HERE))
    sub = ap.add_subparsers(dest="verb", required=True)
    n = sub.add_parser("new")
    n.add_argument("spec")
    n.add_argument("--base")
    sub.add_parser("done").add_argument("slug")
    sub.add_parser("list")
    a = ap.parse_args(argv)
    sys.path.insert(0, HERE)   # `python3 -I` does not put the script's folder on the path
    import profile as profile_mod
    try:
        store = profile_mod.load_profile(a.plugin_root)[0]["store"]
        if a.verb == "new":
            r = new_leaf(a.project, store, a.spec, a.base)
            print(json.dumps(r, indent=1, sort_keys=True))
            print("export CARGO_TARGET_DIR=%s" % json.dumps(r["target"]))
        elif a.verb == "done":
            print(json.dumps(close_leaf(a.project, store, a.slug), indent=1, sort_keys=True))
        else:
            rows = list_leaves(a.project, store)
            for r in rows:
                print("%-32s %8.1f MB  %s" % (r["slug"], r["bytes"] / 1e6, "; ".join(r["issues"]) or "ok"))
            if not rows:
                print("no leaves")
    except (LeafError, profile_mod.ProfileError) as e:
        print("leaf: %s" % e, file=sys.stderr)
        return 1
    return 0


def main(argv):
    _utf8_stdio()
    if argv[1:] == ["--selftest"]:
        return selftest()
    return run(argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
