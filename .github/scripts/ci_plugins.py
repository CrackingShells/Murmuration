"""The plugins of this repository: every plugins/<name>/ that has a profile.json (the same rule as scripts/vendor_core.py). Imported by the other scripts here; standard library only."""
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def discover(repo=ROOT):
    """[(name, root)] sorted by name."""
    base = os.path.join(repo, "plugins")
    names = sorted(os.listdir(base)) if os.path.isdir(base) else []
    return [(n, os.path.join(base, n)) for n in names if os.path.isfile(os.path.join(base, n, "profile.json"))]


if __name__ == "__main__":
    import sys
    repo = sys.argv[1] if len(sys.argv) > 1 else ROOT
    for _, root in discover(repo):
        print(os.path.relpath(root, repo).replace(os.sep, "/"))
