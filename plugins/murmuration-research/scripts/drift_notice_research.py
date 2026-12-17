#!/usr/bin/env python3
"""The research plugin's drift notice: a cost prediction that missed its interval is filed as a puzzle in `__scrupuli__/`, where the lab's wave notes already dispose of puzzles.

Python standard library only. `ledger.close_level` calls `file_notice` for a profile whose `resume_brief` is `research` (the module is found by that name beside ledger.py).

    drift_notice_research.py --selftest    check it on a temporary lab

The file is `__scrupuli__/wave-NN-ledger-<level>.md` with one puzzle `## S-wNN-ledger-<level>-1` (NN: the number of the lab's latest wave note, 00 before the first); the puzzle stays open until a closed wave note
says `followed:` or `parked:` for it, as lab_status.py reads them. A file that exists is never overwritten: the name gets a numeric suffix.
"""
import sys

sys.dont_write_bytecode = True
import glob  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import tempfile  # noqa: E402


def wave_number(root):
    nums = [int(m.group(1)) for p in glob.glob(os.path.join(root, "__statera__", "wave-*.md")) for m in [re.match(r"^wave-(\d+)\.md$", os.path.basename(p))] if m]
    return max(nums, default=0)


def file_notice(root, level, text):
    """Write the puzzle; returns {channel: "puzzle", path (relative to root), id}."""
    slug = re.sub(r"[^a-z0-9]+", "-", level.lower()).strip("-") or "level"
    nn = "%02d" % wave_number(root)
    folder = os.path.join(root, "__scrupuli__")
    os.makedirs(folder, exist_ok=True)
    for i in range(1, 100):
        name = "ledger-%s%s" % (slug, "" if i == 1 else "-%d" % i)
        path = os.path.join(folder, "wave-%s-%s.md" % (nn, name))
        pid = "S-w%s-%s-1" % (nn, name)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
        except FileExistsError:
            continue
        body = "# Cost drift: level %s\n\n## %s\n\n%s\n\nrefs: the level's `predict` and `close` records in the store's `ledger.jsonl`\n" % (level, pid, text)
        with os.fdopen(fd, "wb") as fh:
            fh.write(body.encode("utf-8"))
        return {"channel": "puzzle", "path": os.path.relpath(path, root).replace(os.sep, "/"), "id": pid}
    raise OSError("no free puzzle file name for level %r" % level)


def selftest():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import lab_status
    with tempfile.TemporaryDirectory() as root:
        os.makedirs(os.path.join(root, "__statera__"))
        a = file_notice(root, "L1 / wave", "the miss")
        assert a["channel"] == "puzzle" and a["id"] == "S-w00-ledger-l1-wave-1" and a["path"] == "__scrupuli__/wave-00-ledger-l1-wave.md", a
        open(os.path.join(root, "__statera__", "wave-07.md"), "w").write("# wave 7\n")
        b = file_notice(root, "L1-wave", "again")
        c = file_notice(root, "L1-wave", "a third")
        assert b["id"] == "S-w07-ledger-l1-wave-1" and c["id"] == "S-w07-ledger-l1-wave-2-1", (b, c)
        found = {p["id"]: p for p in lab_status.open_puzzles(root)}
        assert set(found) == {a["id"], b["id"], c["id"]} and "the miss" in found[a["id"]]["text"], "the lab's own reader finds the puzzles open"
        assert lab_status.puzzle_warnings(root) == [], lab_status.puzzle_warnings(root)
    print("PASS drift_notice_research")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    else:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
