"""registry_list: the agents the SubagentStart hook registered in the lab (`<store>/agents.jsonl`), newest last (the last line of an id counts: the hook completes a line by appending it again). Reads that file, never writes, never creates a folder."""
import json
import os

import profile as profile_mod   # the family's profile.py (mcp_server puts it first on the path)

FILE = "agents.jsonl"     # the registry's name (registry.FILE)
TAIL = 1 << 18            # bytes read from the end of the file
MAX_TEXT = 300            # characters of a field
DEFAULT_LIMIT, MAX_LIMIT = 50, 200

TOOL = {
    "name": "registry_list",
    "title": "Registered agents",
    "description": "The subagents the lab's SubagentStart hook registered, oldest first: id, name, role, the leaf the brief named (null when none) and the start time. `limit` keeps the newest N (default 50, "
                   "at most 200) and `role` keeps one role. `lab_root` is null when the project has none of the plugin's folders; `count` is the number of agents the file holds in the part read.",
    "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
        "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT},
        "role": {"type": "string", "maxLength": 100}}},
    "annotations": {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
}


def read_tail(path):
    """(bytes, cut): the last TAIL bytes of a regular file (else ProfileError); `cut` when the file is longer."""
    fd = profile_mod.open_regular(path)
    try:
        size = os.fstat(fd).st_size
        cut = size > TAIL
        if cut:
            os.lseek(fd, size - TAIL, os.SEEK_SET)
        chunks, got = [], 0
        while got < TAIL:
            chunk = os.read(fd, min(1 << 16, TAIL - got))
            if not chunk:
                break
            chunks.append(chunk)
            got += len(chunk)
    except OSError as e:
        raise profile_mod.ProfileError("cannot read %s: %s" % (path, e.strerror or e))
    finally:
        os.close(fd)
    return b"".join(chunks), cut


def text(x):
    return x[:MAX_TEXT] if isinstance(x, str) else None


def call(args, ctx):
    profile, _ = ctx.merged()
    lab = ctx.lab_root()
    limit, role = args.get("limit", DEFAULT_LIMIT), args.get("role")
    out = {"plugin": profile["name"], "lab_root": lab, "agents": [], "count": 0, "truncated": False, "skipped_outside_lab": 0}
    if not lab:
        return out
    path = os.path.join(lab, profile["store"], FILE)
    if not ctx.inside(lab, path):
        out["skipped_outside_lab"] = 1
        return out
    if not os.path.lexists(path):
        return out
    data, cut = read_tail(path)
    lines = data.split(b"\n")
    kept = {}   # the last line of an id wins (the registry completes a line by appending it again), at the place of its first
    for raw in lines[1:] if cut else lines:   # the first line of a tail may be half a line
        try:
            rec = json.loads(raw.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(rec, dict) and isinstance(rec.get("id"), str):
            kept[rec["id"]] = {"id": text(rec["id"]), "name": text(rec.get("name")), "role": text(rec.get("role")), "leaf": text(rec.get("leaf")), "ts": text(rec.get("ts"))}
    found = list(kept.values())
    if role is not None:
        found = [a for a in found if a["role"] == role]
    out["count"], out["truncated"], out["agents"] = len(found), cut or len(found) > limit, found[-limit:]
    return out
