#!/usr/bin/env python3
"""Copy `core/` into every plugin that has a `profile.json` (repository tool, not shipped; Python standard library only).

    core/rust       -> plugins/<name>/rust
    core/python/*   -> plugins/<name>/scripts/
    core/skills/*   -> plugins/<name>/skills/
    core/profile.schema.json -> plugins/<name>/scripts/profile.schema.json   (profile.py looks for the schema beside itself)

    python3 -I scripts/vendor_core.py            copy, and rewrite plugins/<name>/.core-manifest.json
    python3 -I scripts/vendor_core.py --check    exit 1 when a vendored file is missing, differs from core, or the manifest does not list exactly the files core provides

`.core-manifest.json` maps each vendored path (relative to the plugin root, "/" separators) to its sha256, so a vendored file can be told from a plugin-specific one. A file that
exists at a destination, is not in the manifest and differs from core is plugin-specific: vendoring refuses (exit 1) and writes nothing. Identical bytes are adopted into the manifest.
A file the manifest lists that core no longer provides is deleted.

`core/vendor.json` declares `extras`: folders copied from outside this repository into one plugin, pinned by repository, commit and a combined sha256 of the folder. A source is a plain `folder` or a git
`checkout` (the pinned commit is read with `git archive`, whatever its HEAD is); a source whose content does not hash to the pin is refused. The manifest records the commit, the combined hash and each file's
hash under `extras`, so `--check` verifies the copy without the source. An extra whose plugin has no profile.json is skipped.
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(REPO, "core")
PLUGINS = os.path.join(REPO, "plugins")
MANIFEST_NAME = ".core-manifest.json"
VENDOR_NAME = "vendor.json"
# (core folder, folder in the plugin); each is copied recursively, in this order
LAYOUT = [("rust", "rust"), ("python", "scripts"), ("skills", "skills")]
SINGLE = [("profile.schema.json", "scripts/profile.schema.json")]
SKIP_DIRS = {"target", "__pycache__", ".pytest_cache"}
SKIP_FILES = {".DS_Store"}


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def walk(folder):
    """Sorted paths (relative to `folder`, "/"-separated) of the files below it."""
    found = []
    for here, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        rel = os.path.relpath(here, folder).replace(os.sep, "/")
        found += [n if rel == "." else "%s/%s" % (rel, n) for n in names if n not in SKIP_FILES and not n.endswith(".pyc")]
    return sorted(found)


def provided():
    """{plugin-relative path: absolute source path} of everything core gives a plugin."""
    out = {}
    for src, dest in LAYOUT:
        base = os.path.join(CORE, src)
        if not os.path.isdir(base):
            continue
        for rel in walk(base):
            out["%s/%s" % (dest, rel)] = os.path.join(base, *rel.split("/"))
    for src, dest in SINGLE:
        if os.path.isfile(os.path.join(CORE, src)):
            out[dest] = os.path.join(CORE, src)
    return out


def plugins():
    """[(name, root)] of the plugins that have a profile.json."""
    if not os.path.isdir(PLUGINS):
        return []
    return [(n, os.path.join(PLUGINS, n)) for n in sorted(os.listdir(PLUGINS)) if os.path.isfile(os.path.join(PLUGINS, n, "profile.json"))]


def read_manifest(root):
    try:
        with open(os.path.join(root, MANIFEST_NAME), encoding="utf-8") as fh:
            files = json.load(fh).get("files")
        return files if isinstance(files, dict) else {}
    except (OSError, ValueError):
        return {}


def dest_path(root, rel):
    return os.path.join(root, *rel.split("/"))


def blocked(root, rel):
    """The first folder on the way to `rel` that is a file, or None."""
    path = root
    for part in rel.split("/")[:-1]:
        path = os.path.join(path, part)
        if os.path.exists(path) and not os.path.isdir(path):
            return os.path.relpath(path, root).replace(os.sep, "/")
    return None


def read_extras():
    """{plugin name: [extra, ...]} from core/vendor.json (empty when absent)."""
    try:
        with open(os.path.join(CORE, VENDOR_NAME), encoding="utf-8") as fh:
            return json.load(fh).get("extras", {})
    except (OSError, ValueError):
        return {}


def read_extras_manifest(root):
    try:
        with open(os.path.join(root, MANIFEST_NAME), encoding="utf-8") as fh:
            return json.load(fh).get("extras") or {}
    except (OSError, ValueError):
        return {}


def combined(files):
    """One hash over {relative path: sha256}, the same shape as build_manifest.sources_hash."""
    return hashlib.sha256("".join("%s\0%s\n" % (p, h) for p, h in sorted(files.items())).encode()).hexdigest()


def hash_tree(folder):
    return {rel: sha256(os.path.join(folder, *rel.split("/"))) for rel in walk_all(folder)}


def walk_all(folder):
    """Like walk, but skips nothing except .DS_Store: an extra is copied as its source ships it."""
    found = []
    for here, dirs, names in os.walk(folder):
        dirs.sort()
        rel = os.path.relpath(here, folder).replace(os.sep, "/")
        found += [n if rel == "." else "%s/%s" % (rel, n) for n in names if n not in SKIP_FILES]
    return sorted(found)


def resolve_extra(extra, scratch):
    """(folder holding the pinned content, None) or (None, why not). Every candidate is checked against the pinned sha256."""
    tried = []
    for src in extra.get("sources", []):
        if "folder" in src:
            folder = os.path.expanduser(src["folder"])
            label = "folder %s" % src["folder"]
            if not os.path.isdir(folder):
                tried.append("%s: not there" % label)
                continue
        elif "checkout" in src:
            repo = os.path.normpath(os.path.join(REPO, os.path.expanduser(src["checkout"])))
            label = "checkout %s" % src["checkout"]
            folder = os.path.join(scratch, "co%d" % len(tried))
            os.makedirs(folder)
            done = subprocess.run(["git", "-C", repo, "archive", extra["commit"], extra["path"]], capture_output=True)
            if done.returncode != 0:
                tried.append("%s: no commit %s there" % (label, extra["commit"][:12]))
                continue
            with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
                tar.extractall(folder, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
            folder = os.path.join(folder, *extra["path"].split("/"))
        else:
            continue
        if combined(hash_tree(folder)) != extra["sha256"]:
            tried.append("%s: content differs from the pin" % label)
            continue
        return folder, None
    return None, "; ".join(tried) or "no source listed"


def vendor():
    given, problems, plan = provided(), [], []
    declared = read_extras()
    scratch = tempfile.mkdtemp(prefix="vendor_core_")
    try:
        for name, root in plugins():
            listed = read_manifest(root)
            have_extras = read_extras_manifest(root)
            todo = []   # (extra, source folder or None, files {rel: hash})
            for extra in declared.get(name, []):
                dest_rel = extra["destination"]
                folder, why = resolve_extra(extra, scratch)
                held = have_extras.get(extra["name"], {})
                if folder is None and held.get("sha256") == extra["sha256"] and held.get("commit") == extra["commit"]:
                    todo.append((extra, None, held["files"]))   # no source here, copy already vendored at this pin
                elif folder is None:
                    problems.append("%s: extra %s: no source holds the pinned content (%s)" % (name, extra["name"], why))
                else:
                    todo.append((extra, folder, hash_tree(folder)))
                if os.path.isfile(dest_path(root, dest_rel)):
                    problems.append("%s: %s is a file where extra %s goes" % (name, dest_rel, extra["name"]))
                elif folder is not None:
                    for rel, h in todo[-1][2].items():
                        dest = dest_path(root, "%s/%s" % (dest_rel, rel))
                        if os.path.exists(dest) and rel not in held.get("files", {}) and sha256(dest) != h:
                            problems.append("%s: %s/%s exists, is not vendored and differs: refusing to overwrite a plugin-specific file" % (name, dest_rel, rel))
            for rel, src in given.items():
                dest = dest_path(root, rel)
                if os.path.isdir(dest):
                    problems.append("%s: %s is a directory where the vendored file goes: move it away" % (name, rel))
                elif blocked(root, rel):
                    problems.append("%s: %s cannot be written: %s is a file, not a folder" % (name, rel, blocked(root, rel)))
                elif os.path.exists(dest) and rel not in listed and sha256(dest) != sha256(src):
                    problems.append("%s: %s exists, is not vendored and differs from core: refusing to overwrite a plugin-specific file" % (name, rel))
            plan.append((name, root, listed, have_extras, todo))
        if problems:
            for p in problems:
                print("FAIL", p)
            return 1
        for name, root, listed, have_extras, todo in plan:
            for rel, src in given.items():
                dest = dest_path(root, rel)
                if os.path.exists(dest) and sha256(dest) == sha256(src):
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copyfile(src, dest)
                shutil.copymode(src, dest)
            for rel in sorted(set(listed) - set(given)):   # no longer provided by core
                try:
                    os.unlink(dest_path(root, rel))
                except OSError:
                    pass
            manifest = {"files": {rel: sha256(src) for rel, src in sorted(given.items())}}
            extras_out = {}
            for extra, folder, files in todo:
                base = extra["destination"]
                if folder is not None:
                    for rel in files:
                        src, dest = os.path.join(folder, *rel.split("/")), dest_path(root, "%s/%s" % (base, rel))
                        if os.path.exists(dest) and sha256(dest) == files[rel]:
                            continue
                        os.makedirs(os.path.dirname(dest), exist_ok=True)
                        shutil.copyfile(src, dest)
                        shutil.copymode(src, dest)
                old = have_extras.get(extra["name"], {}).get("files", {})
                for rel in sorted(set(old) - set(files)):   # the pin dropped it
                    try:
                        os.unlink(dest_path(root, "%s/%s" % (base, rel)))
                    except OSError:
                        pass
                extras_out[extra["name"]] = {"commit": extra["commit"], "destination": base, "files": dict(sorted(files.items())), "sha256": extra["sha256"]}
            if extras_out:
                manifest["extras"] = extras_out
            with open(os.path.join(root, MANIFEST_NAME), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
            print("vendored %d files and %d extras into %s" % (len(given), len(extras_out), os.path.relpath(root, REPO)))
        return 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def check_extras(name, root, bad):
    declared = {e["name"]: e for e in read_extras().get(name, [])}
    held = read_extras_manifest(root)
    for ename, extra in sorted(declared.items()):
        rec = held.get(ename)
        if not rec:
            bad.append("%s: extra %s is in core/vendor.json but not in the manifest (run vendor_core.py)" % (name, ename))
            continue
        if rec.get("commit") != extra["commit"] or rec.get("sha256") != extra["sha256"]:
            bad.append("%s: extra %s: the manifest is behind core/vendor.json (run vendor_core.py)" % (name, ename))
        base, files = extra["destination"], rec.get("files", {})
        for rel, want in sorted(files.items()):
            dest = dest_path(root, "%s/%s" % (base, rel))
            if not os.path.isfile(dest):
                bad.append("%s: %s/%s is missing" % (name, base, rel))
            elif sha256(dest) != want:
                bad.append("%s: %s/%s differs from the pinned %s" % (name, base, rel, ename))
        if combined(files) != extra["sha256"]:
            bad.append("%s: extra %s: the manifest's file hashes do not add up to the pin" % (name, ename))
        folder = dest_path(root, base)
        if os.path.isdir(folder):
            bad += ["%s: %s/%s is in the pinned copy's folder but not in the pin" % (name, base, rel) for rel in walk_all(folder) if rel not in files]
    bad += ["%s: extra %s is in the manifest but not in core/vendor.json" % (name, e) for e in sorted(set(held) - set(declared))]


def check_hook_rows(name, root, bad):
    """Every row of the plugin's hooks/hooks.json points at something that exists: a `${CLAUDE_PLUGIN_ROOT}/...` path is a file of the plugin, a subcommand of the hook binary is one that its
    main.rs handles, has a Python script of that name (the binary hands what it cannot decide to it) and is on the list of `scripts/run_hook.py`."""
    import re
    path = os.path.join(root, "hooks", "hooks.json")
    if not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as fh:
            events = json.load(fh)["hooks"]
        main_rs = open(os.path.join(root, "rust", "src", "main.rs"), encoding="utf-8").read()
        run_hook = open(os.path.join(root, "scripts", "run_hook.py"), encoding="utf-8").read()
    except (OSError, ValueError, KeyError) as e:
        bad.append("%s: hooks.json, rust/src/main.rs or scripts/run_hook.py cannot be read (%s)" % (name, e))
        return
    handled = set(re.findall(r'Some\("([a-z_]+)"\) =>', main_rs))
    listed = set(re.findall(r'\["([a-z_]+)"\]', run_hook))
    for event, rows in events.items():
        for row in rows:
            for hook in row.get("hooks", []):
                words = [hook.get("command", "")] + [str(a) for a in hook.get("args", [])]
                where = "%s: hooks.json %s %s" % (name, event, " ".join(words[-2:]))
                for w in words:
                    if w.startswith("${CLAUDE_PLUGIN_ROOT}/") and not os.path.isfile(os.path.join(root, *w[len("${CLAUDE_PLUGIN_ROOT}/"):].split("/"))):
                        bad.append("%s: %s is not a file of the plugin" % (where, w))
                if words[0].startswith("${CLAUDE_PLUGIN_DATA}/bin/murmuration"):
                    sub = words[1] if len(words) > 1 else ""
                    if sub not in handled:
                        bad.append("%s: the binary has no subcommand %r" % (where, sub))
                    if not os.path.isfile(os.path.join(root, "scripts", sub + ".py")):
                        bad.append("%s: no scripts/%s.py behind the binary's %r" % (where, sub, sub))
                    if sub not in listed:
                        bad.append("%s: scripts/run_hook.py does not run %r" % (where, sub))


def check():
    given, bad = provided(), []
    found = plugins()
    if not found:
        bad.append("no plugin with a profile.json")
    for name, root in found:
        listed = read_manifest(root)
        if not listed:
            bad.append("%s: %s is missing or empty" % (name, MANIFEST_NAME))
        for rel, src in given.items():
            dest, want = dest_path(root, rel), sha256(src)
            if rel not in listed:
                bad.append("%s: %s is not in the manifest" % (name, rel))
            elif listed[rel] != want:
                bad.append("%s: %s: the manifest is behind core (run vendor_core.py)" % (name, rel))
            if os.path.isdir(dest):
                bad.append("%s: %s is a directory where the vendored file goes" % (name, rel))
            elif not os.path.isfile(dest):
                bad.append("%s: %s is missing" % (name, rel))
            elif sha256(dest) != want:
                bad.append("%s: %s differs from core" % (name, rel))
        bad += ["%s: %s is in the manifest but core no longer provides it" % (name, rel) for rel in sorted(set(listed) - set(given))]
        check_extras(name, root, bad)
        check_hook_rows(name, root, bad)
    for line in bad:
        print("FAIL", line)
    if bad:
        print("A vendored copy is never edited in place: edit core/ (or core/vendor.json) and run `python3 -I scripts/vendor_core.py`, then commit the result.")
    print("FAIL" if bad else "PASS", "vendor_core", len(bad), "problems")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(check() if "--check" in sys.argv[1:] else vendor())
