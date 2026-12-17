"""Exit 0 when every plugin's bin/manifest.json (plugins/*/profile.json) was written from the sources in this checkout, else 1.

    python3 -I .github/scripts/manifest_matches.py [--version V] [--repo DIR]

Compares scripts_sha256 and rust_sources_sha256, the two fields install_binary.py trusts, against what build_manifest.py computes from the tree now, and requires a binary for every target in ALL_TARGETS.
With --version it also requires the manifest's `version` (the MURMURATION_VERSION stamped into the binaries) to equal V, so a release never ships binaries that print another version.
Used by the `changes` job (a stale manifest makes a push gated) and by the `release` job (never release a tree whose binaries are not its own).
Each plugin is checked with its own scripts/build_manifest.py. Standard library only; lives outside the plugins so that it is not shipped.
"""
import argparse
import importlib.util
import json
import os
import sys

sys.dont_write_bytecode = True  # no __pycache__ beside the scripts or in a plugin tree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ci_plugins  # noqa: E402

KEYS = ("scripts_sha256", "rust_sources_sha256")


def load_build_manifest(root):
    spec = importlib.util.spec_from_file_location("build_manifest", os.path.join(root, "scripts", "build_manifest.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check(name, root, version):
    """A problem line, or None when the plugin's manifest matches its sources."""
    build_manifest = load_build_manifest(root)
    try:
        with open(os.path.join(root, "bin", "manifest.json"), encoding="utf-8") as fh:
            have = json.load(fh)
    except (OSError, ValueError) as err:
        return "%s: cannot read bin/manifest.json: %s" % (name, err)
    now = build_manifest.build(root)
    missing = [t for t in build_manifest.ALL_TARGETS if t not in (have.get("binaries") or {})]
    if missing:
        return "%s: bin/manifest.json has no binary for %s" % (name, ", ".join(missing))
    differ = [k for k in KEYS if have.get(k) != now[k]]
    if differ:
        return "%s: bin/manifest.json differs from the sources in %s: %s" % (name, root, ", ".join(differ))
    recorded = have.get("version")
    if version is not None and recorded != version:
        return "%s: bin/manifest.json records %s, expected version %s: the binaries do not print the release being cut" % (name, "version %s" % recorded if recorded else "no version", version)
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="manifest_matches.py", description=__doc__.split("\n")[0])
    ap.add_argument("--version", default=None, metavar="V", help="also require each manifest's version (the MURMURATION_VERSION stamped into the binaries) to be V")
    ap.add_argument("--repo", default=ci_plugins.ROOT, help="the repository to check (default: this one)")
    a = ap.parse_args(argv)
    found = ci_plugins.discover(a.repo)
    if not found:
        print("manifest_matches: no plugin with a profile.json under %s" % a.repo)
        return 1
    problems = [p for p in (check(n, r, a.version) for n, r in found) if p]
    for p in problems:
        print("manifest_matches: " + p)
    if problems:
        return 1
    print("manifest_matches: bin/manifest.json matches the sources of %s%s" % (", ".join(n for n, _ in found), "" if a.version is None else ", version %s" % a.version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
