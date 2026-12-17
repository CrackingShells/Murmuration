"""Put the binaries CI built into every plugin and write each plugin's bin/manifest.json.

    python3 -I .github/scripts/ship_bin.py --from DIR --version V [--sources-hash H] [--repo DIR]

DIR holds <target>/<binary> folders, built once from core/rust. For every plugin (plugins/*/profile.json) it replaces bin/<target>/ with them, marks the Unix binaries executable and runs
that plugin's own scripts/build_manifest.py with --expect-targets and --version, so each manifest hashes that plugin's own sources. Then:
- --sources-hash H: a plugin whose `build_manifest.py sources-hash` is not H was not built from (is not a copy of) the sources that were built: exit 3;
- a manifest.json in DIR is the reference of the build: a plugin whose scripts_sha256 or rust_sources_sha256 differs from it has other sources than the build had: exit 3;
- two plugins with different manifests (the sources are vendored, so they cannot differ): exit 1.
Exit 0 when all agree. Standard library only; lives outside the plugins so that it is not shipped.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ beside the scripts or in a plugin tree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ci_plugins  # noqa: E402

KEYS = ("scripts_sha256", "rust_sources_sha256")


def run(root, *args):
    return subprocess.run([sys.executable, "-I", os.path.join(root, "scripts", "build_manifest.py"), *args], capture_output=True, text=True, encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ship_bin.py", description=__doc__.split("\n")[0])
    ap.add_argument("--from", dest="src", required=True, metavar="DIR")
    ap.add_argument("--version", required=True, metavar="V")
    ap.add_argument("--sources-hash", default=None, metavar="H")
    ap.add_argument("--repo", default=ci_plugins.ROOT)
    a = ap.parse_args(argv)
    targets = sorted(d for d in os.listdir(a.src) if os.path.isdir(os.path.join(a.src, d)))
    found = ci_plugins.discover(a.repo)
    if not targets or not found:
        print("ship_bin: %s" % ("no target folder in %s" % a.src if not targets else "no plugin with a profile.json"))
        return 1
    reference = None
    if os.path.isfile(os.path.join(a.src, "manifest.json")):
        with open(os.path.join(a.src, "manifest.json"), encoding="utf-8") as fh:
            reference = json.load(fh)
    code, first = 0, None
    for name, root in found:
        if a.sources_hash is not None:
            h = run(root, "sources-hash").stdout.strip()
            if h != a.sources_hash:
                print("ship_bin: %s has sources %s, the build was from %s: is plugins/%s/rust a copy of core/rust? (python3 -I scripts/vendor_core.py --check)" % (name, h[:12], a.sources_hash[:12], name))
                return 3
        bindir = os.path.join(root, "bin")
        os.makedirs(bindir, exist_ok=True)
        for old in os.listdir(bindir):
            if os.path.isdir(os.path.join(bindir, old)):
                shutil.rmtree(os.path.join(bindir, old))
        for t in targets:
            shutil.copytree(os.path.join(a.src, t), os.path.join(bindir, t))
            if "windows" not in t:
                for f in os.listdir(os.path.join(bindir, t)):
                    os.chmod(os.path.join(bindir, t, f), 0o755)
        done = run(root, "--expect-targets", ",".join(targets), "--version", a.version)
        sys.stdout.write("%s: %s" % (name, done.stdout))
        if done.returncode != 0:
            sys.stderr.write(done.stderr)
            return 1
        with open(os.path.join(bindir, "manifest.json"), encoding="utf-8") as fh:
            m = json.load(fh)
        if reference is not None and any(m.get(k) != reference.get(k) for k in KEYS):
            print("ship_bin: %s: the hashed sources differ from the build's manifest" % name)
            return 3
        if first is None:
            first = (name, m)
        elif m != first[1]:
            print("ship_bin: the manifests of %s and %s differ: their sources are not the same copy of core" % (first[0], name))
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
