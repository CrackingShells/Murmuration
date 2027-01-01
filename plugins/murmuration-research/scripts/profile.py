#!/usr/bin/env python3
"""Load a plugin's profile and merge the user's and the project's policy files over it.

Python standard library only. The profile shape is `core/profile.schema.json`; this file validates exactly the JSON Schema keywords
that schema uses (`selftest` walks the schema and fails on a keyword the validator lacks, so the two stay in step).

    profile.py --selftest                              check the validator, the merge and the research profile
    profile.py PLUGIN_ROOT [PROJECT_ROOT]              print the merged policy and the overridden keys

Merge order: the profile's `policy`, then the user's `~/.config/murmuration/policy.json`, then `<project>/.murmuration/policy.json`;
in each file its top-level `policy`, then its `plugins.<name>.policy`. Without a project root neither file is read. An override replaces a whole entry; its `source` is reported.
A missing file is normal; a malformed one raises ProfileError.
"""
import sys

sys.dont_write_bytecode = True   # a selftest imports other scripts: leave no __pycache__ in the plugin tree
import json  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import stat  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OVERRIDE_PATH = os.path.join(".murmuration", "policy.json")
KEYWORDS = {"$schema", "$id", "$defs", "$ref", "title", "description", "type", "enum", "properties", "required",
            "additionalProperties", "minimum", "minLength", "pattern", "minProperties", "propertyNames", "items"}
TYPES = {"object": dict, "string": str, "null": type(None), "boolean": bool, "array": list}


class ProfileError(Exception):
    """A profile or an override that cannot be used; the message is meant to be shown."""


def schema_path():
    for p in (os.path.join(HERE, "..", "profile.schema.json"), os.path.join(HERE, "profile.schema.json")):
        if os.path.exists(p):
            return os.path.normpath(p)
    raise ProfileError("profile.schema.json not found beside %s" % HERE)


def load_schema():
    return read_json(schema_path())


READ_CAP = 1 << 20   # bytes read_json accepts


def open_regular(path):
    """An open read-only fd of `path`, which must be a regular file (fstat on the opened fd, so nothing can swap it in between). O_NONBLOCK keeps the open of a FIFO from
    waiting for a writer; a FIFO, a device (/dev/zero) and a directory are refused with ProfileError, never read."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0))
    except OSError as e:
        raise ProfileError("cannot read %s: %s" % (path, e.strerror or e))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ProfileError("%s is not a regular file" % path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_capped(path, cap=READ_CAP):
    """The bytes of the regular file `path`, at most `cap` of them: ProfileError for a file that is not regular or is longer than `cap` (cap + 1 bytes are read at most)."""
    fd = open_regular(path)
    try:
        chunks, got = [], 0
        while got <= cap:
            chunk = os.read(fd, min(1 << 16, cap + 1 - got))
            if not chunk:
                break
            chunks.append(chunk)
            got += len(chunk)
    except OSError as e:
        raise ProfileError("cannot read %s: %s" % (path, e.strerror or e))
    finally:
        os.close(fd)
    if got > cap:
        raise ProfileError("%s is over the %d byte cap" % (path, cap))
    return b"".join(chunks)


def read_json(path, cap=READ_CAP):
    def no_dups(pairs):
        seen, dup = set(), set()
        for k, _ in pairs:
            (dup if k in seen else seen).add(k)
        if dup:
            raise ValueError("duplicate key %s" % ", ".join(repr(k) for k in sorted(dup)))
        return dict(pairs)

    def no_constant(name):
        raise ValueError("%s is not allowed" % name)
    try:
        return json.loads(read_capped(path, cap).decode("utf-8-sig"), object_pairs_hook=no_dups, parse_constant=no_constant)   # a BOM is dropped, as the hooks drop it
    except (ValueError, RecursionError) as e:
        raise ProfileError("%s is not valid JSON: %s" % (path, e))


def is_type(value, name):
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return isinstance(value, TYPES[name]) and not (name != "boolean" and isinstance(value, bool))


def check(value, schema, root, where, errors):
    """Append to `errors` one line per violation of `schema` by `value` (the keywords in KEYWORDS only)."""
    if "$ref" in schema:
        node = root
        for part in schema["$ref"][2:].split("/"):
            if not isinstance(node, dict) or part not in node:
                raise ProfileError("unknown schema reference %s" % schema["$ref"])
            node = node[part]
        return check(value, node, root, where, errors)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(is_type(value, n) for n in names):
            errors.append("%s: expected %s" % (where, " or ".join(names)))
            return errors
    if "enum" in schema and value not in schema["enum"]:
        errors.append("%s: must be one of %s" % (where, ", ".join(json.dumps(x) for x in schema["enum"])))
    if "minimum" in schema and is_type(value, "number") and value < schema["minimum"]:
        errors.append("%s: below the minimum %s" % (where, schema["minimum"]))
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append("%s: empty" % where)
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append("%s: does not match %s" % (where, schema["pattern"]))
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            check(item, schema["items"], root, "%s[%d]" % (where, i), errors)
    if isinstance(value, dict):
        for k in schema.get("required", []):
            if k not in value:
                errors.append("%s: missing %r" % (where, k))
        if len(value) < schema.get("minProperties", 0):
            errors.append("%s: must not be empty" % where)
        if is_type(value.get("low"), "number") and is_type(value.get("high"), "number") and value["low"] > value["high"]:
            errors.append("%s: low is above high" % where)
        props, extra = schema.get("properties", {}), schema.get("additionalProperties", True)
        for k, v in value.items():
            if "propertyNames" in schema:
                check(k, schema["propertyNames"], root, "%s name %r" % (where, k), errors)
            if k in props:
                check(v, props[k], root, "%s.%s" % (where, k), errors)
            elif extra is False:
                errors.append("%s: unknown key %r" % (where, k))
            elif isinstance(extra, dict):
                check(v, extra, root, "%s.%s" % (where, k), errors)
    return errors


def validate(value, def_name=None, where="profile"):
    """The violations of the schema (or of one of its `$defs`) by `value`, as a list of lines."""
    root = load_schema()
    return check(value, {"$ref": "#/$defs/" + def_name} if def_name else root, root, where, [])


def validate_profile(profile, where="profile"):
    """Raise ProfileError listing every violation, else return the profile."""
    errors = validate(profile, None, where)
    if errors:
        raise ProfileError("; ".join(errors))
    return profile


def merge_policy(base, *layers):
    """`base` with each `(label, policy)` layer over it, in order. Returns (merged, overridden): key -> the overriding entry's source.
    A layer's entries are checked first: an entry without `source`, or a key the schema does not know, raises ProfileError."""
    merged, overridden = dict(base), {}
    for label, policy in layers:
        errors = validate(policy, "Policy", label)
        if errors:
            raise ProfileError("; ".join(errors))
        for key, entry in policy.items():
            if key == "calibrated_as" and key in merged:   # a role map merges role by role: an override remaps one role and keeps the others
                entry = {"value": dict(merged[key]["value"], **entry["value"]), "source": entry["source"]}
            merged[key] = entry
            overridden[key] = entry["source"]
    return merged, overridden


def global_path():
    """The user's own policy file, or None without a home folder. The variable is the one the hooks read (platform.rs): `~` expansion would fall back to others."""
    home = os.environ.get("USERPROFILE" if os.name == "nt" else "HOME")
    return os.path.join(home, ".config", "murmuration", "policy.json") if home else None


def load_override(path):
    """The content of the policy file `path`, or None when there is none."""
    if not path or not os.path.exists(path):
        return None
    data = read_json(path)
    errors = validate(data, "Override", path)
    if errors:
        raise ProfileError("; ".join(errors))
    return data


def load_profile(plugin_root, project_root=None, files=None):
    """(profile, overridden): the plugin's profile.json with the user's and the project's policy files merged into its policy.
    A dict given as `files` gets, per policy key, the file its value comes from; for `calibrated_as`, which merges role by role, {role: file}."""
    path = os.path.join(plugin_root, "profile.json")
    profile = validate_profile(read_json(path), path)
    name = profile["name"]
    layers = []
    for opath in (global_path(), os.path.join(project_root, OVERRIDE_PATH)) if project_root else ():
        override = load_override(opath)
        if override is not None:
            layers += [(opath, override.get("policy", {})), (opath, (override.get("plugins", {}).get(name) or {}).get("policy", {}))]
    policy, overridden = merge_policy(profile["policy"], *layers)
    if files is not None:
        for where, layer in [(path, profile["policy"])] + layers:
            for key, entry in layer.items():
                files[key] = dict(files.get(key, {}), **dict.fromkeys(entry["value"], where)) if key == "calibrated_as" else where
    return dict(profile, policy=policy), overridden


def schema_keywords(node, found):
    if isinstance(node, dict):
        for k, v in node.items():
            found.add(k)
            if k in ("properties", "$defs"):   # the keys below these are names, not keywords
                for sub in v.values():
                    schema_keywords(sub, found)
            elif k in ("additionalProperties", "propertyNames", "items") and isinstance(v, dict):
                schema_keywords(v, found)
    return found


def selftest():
    import copy
    import tempfile
    sys.path.insert(0, HERE)
    import handback
    schema = load_schema()
    unsupported = schema_keywords(schema, set()) - KEYWORDS
    assert not unsupported, "the schema uses keywords the validator lacks: %s" % sorted(unsupported)

    def src(**kw):
        return dict(kw, source="selftest 2026-12-17")
    profile = {"name": "demo", "prefix": "demo:", "marker": "__demo__", "store": "__demo__", "scratch": "__tmp__", "resume_brief": "research",
               "other_role": src(budget_usd=1.0, time_min=5),
               "roles": {"worker": {"budget_usd": 2.0, "time_min": 15, "model": "sonnet", "handback_check": "none"}},
               "policy": {"lambda": src(value=9), "restart_overhead_K": src(low=3, high=20),
                          "lead.continuity": src(value="handoff"), "worker.turn_limit": src(value=None)}}

    def rejects(p, text, def_name=None):
        try:
            validate_profile(p) if def_name is None else merge_policy({}, ("x", p))
        except ProfileError as e:
            assert text in str(e), (text, str(e))
            return
        raise AssertionError("accepted: %s" % text)

    def hooks_read(plug):
        """The same file through the hooks' own reader."""
        os.environ["CLAUDE_PLUGIN_ROOT"] = plug
        del handback._PROFILE[:]
        return handback.hook_profile()

    # 1. a valid profile loads
    assert validate_profile(copy.deepcopy(profile)) and not validate(profile)
    with tempfile.TemporaryDirectory() as tmp:
        plug, proj = os.path.join(tmp, "plug"), os.path.join(tmp, "proj")
        os.makedirs(plug)
        os.makedirs(os.path.join(proj, ".murmuration"))
        json.dump(profile, open(os.path.join(plug, "profile.json"), "w", encoding="utf-8", newline="\n"))
        got, over = load_profile(plug, proj)   # no override file: normal
        assert got == profile and over == {}, (got, over)
        assert load_profile(plug)[1] == {} and load_profile(plug, None)[0] == profile
        lean = hooks_read(plug)
        assert {k: lean[k] for k in ("problem", "name", "prefix", "marker", "store", "scratch", "other", "roles")} == dict(
            problem=None, name="demo", prefix="demo:", marker="__demo__", store="__demo__", scratch="__tmp__", other=(1.0, 5.0), roles={"worker": (2.0, 15.0, "none")}), ("the hooks read another profile", lean)
        # 2. a value without `source` is rejected; so is a bad shape
        rejects(dict(profile, policy={"lambda": {"value": 9}}), "missing 'source'")
        rejects(dict(profile, policy={"lambda": {"value": 9, "source": ""}}), "does not match")
        rejects(dict(profile, policy={"restart_overhead_K": src(value=3)}), "unknown key 'value'")
        rejects(dict(profile, policy={"lead.continuity": src(value="never")}), "must be one of")
        rejects({k: v for k, v in profile.items() if k != "roles"}, "missing 'roles'")
        assert not validate(dict(profile, prefix_aliases=["old:", "older-one:"])), "aliases are an array of prefixes"
        # a role map: valid with a basis and a source per role; a bad basis or a missing source is rejected; an override merges role by role and keeps the others
        cal = {"implementer": {"value": "general-purpose", "basis": "measured", "source": "s"}, "scout": {"value": "Plan", "basis": "unmeasured", "source": "s"}}
        assert not validate(dict(profile, policy={"calibrated_as": src(value=cal)})), "a role map is valid"
        rejects(dict(profile, policy={"calibrated_as": src(value={"implementer": {"value": "general-purpose", "basis": "guess", "source": "s"}})}), "must be one of")
        rejects(dict(profile, policy={"calibrated_as": src(value={"implementer": {"value": "general-purpose", "basis": "measured"}})}), "missing 'source'")
        mg, _ = merge_policy({"calibrated_as": src(value=cal)}, ("o", {"calibrated_as": {"value": {"scout": {"value": "Explore", "basis": "unmeasured", "source": "o"}}, "source": "override"}}))
        assert mg["calibrated_as"]["value"]["scout"]["value"] == "Explore" and mg["calibrated_as"]["value"]["implementer"]["value"] == "general-purpose" and mg["calibrated_as"]["source"] == "override"
        rejects(dict(profile, prefix_aliases="old:"), "expected array")
        rejects(dict(profile, prefix_aliases=["old"]), "prefix_aliases[0]: does not match")
        rejects(dict(profile, prefix_aliases=["old:", 3]), "prefix_aliases[1]: expected string")
        rejects(dict(profile, roles={"w": {"budget_usd": 1, "time_min": 1, "model": "m", "handback_check": "maybe"}}), "must be one of")
        # 3. D1 order: profile, then top-level, then per-plugin; the override's source is reported
        ov = {"policy": {"lambda": src(value=5), "restart_overhead_K": src(low=1, high=2)},
              "plugins": {"demo": {"policy": {"lambda": {"value": 7, "source": "plugin layer"}, "lead.handoff_at": src(value=900000)}},
                          "other": {"policy": {"lambda": src(value=1)}}}}
        json.dump(ov, open(os.path.join(proj, OVERRIDE_PATH), "w", encoding="utf-8", newline="\n"))
        got, over = load_profile(plug, proj)
        assert got["policy"]["lambda"]["value"] == 7, "per-plugin wins over top-level"
        assert got["policy"]["restart_overhead_K"]["low"] == 1, "top-level wins over the profile"
        assert got["policy"]["lead.continuity"]["value"] == "handoff", "an untouched key keeps the profile's value"
        assert got["policy"]["lead.handoff_at"]["value"] == 900000, "an override may add a known key"
        assert over == {"lambda": "plugin layer", "restart_overhead_K": "selftest 2026-12-17", "lead.handoff_at": "selftest 2026-12-17"}, over
        assert profile["policy"]["lambda"]["value"] == 9, "the profile is not mutated"
        # 4. an unknown key, a missing source, a malformed file: ProfileError naming the file, never a silent default
        for bad, text in [({"policy": {"lamda": src(value=1)}}, "unknown key 'lamda'"),
                          ({"plugins": {"demo": {"policy": {"lambda": {"value": 1}}}}}, "missing 'source'"),
                          ({"polcy": {}}, "unknown key 'polcy'"), ({"plugins": {"demo": {"policy": {"x": 1}}}}, "unknown key 'x'")]:
            json.dump(bad, open(os.path.join(proj, OVERRIDE_PATH), "w", encoding="utf-8", newline="\n"))
            try:
                load_profile(plug, proj)
            except ProfileError as e:
                assert text in str(e) and "policy.json" in str(e), (text, str(e))
            else:
                raise AssertionError("accepted %s" % text)
        open(os.path.join(proj, OVERRIDE_PATH), "w", encoding="utf-8", newline="\n").write("{not json")
        try:
            load_profile(plug, proj)
        except ProfileError as e:
            assert "not valid JSON" in str(e)
        else:
            raise AssertionError("malformed override accepted")
    # catches: a layer applied out of order, or a file's other layer skipped (the hook's scenario `global_policy_layers_v1` holds the same order);
    # a file read without a project, which would put the user's values into `leaf.py` and the cost model's self-test
    with tempfile.TemporaryDirectory() as tmp:
        plug, proj = os.path.join(tmp, "plug"), os.path.join(tmp, "proj")
        mine = global_path()   # below the empty home the self-test runs in
        for d in (plug, os.path.join(proj, ".murmuration"), os.path.dirname(mine)):
            os.makedirs(d, exist_ok=True)
        json.dump(dict(profile, policy={"lead.handoff_at": src(value=1000)}), open(os.path.join(plug, "profile.json"), "w", encoding="utf-8", newline="\n"))
        at = lambda n: {"lead.handoff_at": src(value=n * 1000)}
        local = os.path.join(proj, OVERRIDE_PATH)
        for top in range(1, 6):
            for path, first in ((mine, 2), (local, 4)):
                body = {}
                if top >= first:
                    body["policy"] = at(first)
                if top > first:
                    body["plugins"] = {"demo": {"policy": at(first + 1)}}
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    json.dump(body, fh)
            assert load_profile(plug, proj)[0]["policy"]["lead.handoff_at"]["value"] == top * 1000, "layer %d of 5 does not win over the layers below it" % top
        with open(mine, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("{not json")
        try:
            load_profile(plug, proj)
        except ProfileError as e:
            assert mine in str(e) and "not valid JSON" in str(e), str(e)
        else:
            raise AssertionError("malformed global file accepted")
        assert load_profile(plug)[1] == {}, "without a project root no policy file is read"
        os.remove(mine)
    # 5. hard cases: wrong top-level types, ranges, non-finite numbers, duplicate keys, blank text, empty roles, unknown def
    for bad in ([], None, "x", 3):
        rejects(bad, "expected object")
    rejects(dict(profile, policy={"restart_overhead_K": src(low=20, high=3)}), "low is above high")
    rejects(dict(profile, policy={"lambda": src(value=float("nan"))}), "expected number")
    rejects(dict(profile, policy={"lambda": src(value=float("inf"))}), "expected number")
    rejects(dict(profile, policy={"lambda": {"value": 9, "source": "  "}}), "does not match")
    rejects(dict(profile, roles={}), "must not be empty")
    rejects(dict(profile, roles={"": profile["roles"]["worker"]}), "name ''")
    try:
        validate({}, "NoSuchDef")
    except ProfileError as e:
        assert "NoSuchDef" in str(e)
    else:
        raise AssertionError("unknown def accepted")
    with tempfile.TemporaryDirectory() as tmp:
        plug, proj = os.path.join(tmp, "plug"), os.path.join(tmp, "proj")
        os.makedirs(plug)
        os.makedirs(os.path.join(proj, ".murmuration"))
        json.dump(profile, open(os.path.join(plug, "profile.json"), "w", encoding="utf-8", newline="\n"))
        for text, want in [("[]", "expected object"), ("null", "expected object"), ('{"policy": []}', "expected object"),
                           ('{"policy": {"lambda": {"value": NaN, "source": "s"}}}', "NaN is not allowed"),
                           ('{"policy": {}, "policy": {}}', "duplicate key 'policy'")]:
            open(os.path.join(proj, OVERRIDE_PATH), "w", encoding="utf-8", newline="\n").write(text)
            try:
                load_profile(plug, proj)
            except ProfileError as e:
                assert want in str(e) and "policy.json" in str(e), (text, str(e))
            else:
                raise AssertionError("accepted %s" % text)
        for text in ("[]", "null", json.dumps(profile)[:-1] + ', "name": "b"}', json.dumps(dict(profile, prefix_aliases="old:")), json.dumps(dict(profile, prefix_aliases=["old:", 3]))):
            open(os.path.join(plug, "profile.json"), "w", encoding="utf-8", newline="\n").write(text)
            try:
                load_profile(plug)
            except ProfileError as e:
                assert "profile.json" in str(e), str(e)
            else:
                raise AssertionError("accepted profile %s" % text)
            assert hooks_read(plug)["problem"] == "unreadable", "the hooks accept the profile %s" % text
    research_profile_matches_fallback(handback)
    print("PASS")


def front_matter(path):
    """The `key: value` lines of an agent file's YAML front matter (top level, scalars only)."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    assert lines[0] == "---", "%s has no front matter" % path
    out = {}
    for line in lines[1:]:
        if line == "---":
            return out
        m = re.match(r"^([A-Za-z]+): *(\S.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    raise AssertionError("%s: front matter is not closed" % path)


def compare_research(plugin, profile, handback):
    """Assert that `profile` agrees with the hooks' fallback (handback.RESEARCH_FALLBACK), the agent files' front matter and the shipped price table."""
    assert handback._values(profile) == handback.RESEARCH_FALLBACK, "the profile drifted from handback.RESEARCH_FALLBACK"
    turns = profile["policy"]["worker.turn_limit"]["value"]
    for role, v in profile["roles"].items():
        fm = front_matter(os.path.join(plugin, "agents", role + ".md"))
        assert fm["model"] == v["model"], "%s: model %s in the profile, %s in agents/%s.md" % (role, v["model"], fm["model"], role)
        assert int(fm["maxTurns"]) == turns, "%s: maxTurns %s, worker.turn_limit %s" % (role, fm["maxTurns"], turns)
    with open(os.path.join(plugin, "rust", "src", "metering", "price.rs"), encoding="utf-8") as fh:   # the profile cites this table's Sonnet row
        inp, _, read, write = (float(x) for x in re.search(r'\("claude-sonnet-5-5", \[([^\]]*)\]', fh.read()).group(1).split(",")[:4])
    ratios = profile["policy"]["price_ratios"]["value"]
    assert (ratios["rho"], ratios["alpha"]) == (read / inp, write / inp), "price_ratios drifted from the price table of rust/src/metering/price.rs"


def research_profile_matches_fallback(handback):
    """The research plugin's profile equals what the hooks do without one, so drift between the two fails early. A mutated copy must fail."""
    import copy
    above = os.path.dirname(os.path.dirname(HERE))   # the repository from core/python, its plugins/ from a vendored copy
    plugin = os.path.join(above if os.path.basename(above) == "plugins" else os.path.join(above, "plugins"), "murmuration-research")
    if not os.path.isdir(os.path.join(plugin, "scripts")):
        return print("research_profile_matches_fallback: skipped (this is an installed plugin, not the repository)")
    profile, _ = load_profile(plugin)
    compare_research(plugin, profile, handback)

    def mutated(edit):
        p = copy.deepcopy(profile)
        edit(p)
        try:
            compare_research(plugin, p, handback)
        except AssertionError:
            return
        raise AssertionError("a mutated profile still matched")
    mutated(lambda p: p.update(prefix_aliases=[]))
    mutated(lambda p: p["roles"]["author"].update(model="opus"))
    mutated(lambda p: p["roles"]["reproducer"].update(budget_usd=9.0))
    mutated(lambda p: p["roles"]["reproducer"].update(time_min=1.0))
    mutated(lambda p: p["roles"]["author"].update(handback_check="report"))
    mutated(lambda p: p["policy"]["worker.turn_limit"].update(value=151))
    mutated(lambda p: p["policy"]["price_ratios"]["value"].update(rho=0.5))


def _utf8_stdio():
    """Reports are UTF-8 on every OS, whatever the locale (check_text_io.py requires it of every script that ships)."""
    for stream, extra in ((sys.stdin, {}), (sys.stdout, {"newline": "\n"}), (sys.stderr, {"newline": "\n"})):
        try:
            stream.reconfigure(encoding="utf-8", **extra)
        except (AttributeError, ValueError, OSError):
            pass


def main(argv):
    _utf8_stdio()
    if argv[1:] == ["--selftest"]:
        import tempfile
        with tempfile.TemporaryDirectory() as home:   # the developer's own policy file changes no result
            os.environ.update(HOME=home, USERPROFILE=home)
            return selftest()
    if len(argv) not in (2, 3):
        sys.exit(__doc__)
    try:
        profile, over = load_profile(argv[1], argv[2] if len(argv) == 3 else None)
    except ProfileError as e:
        sys.exit("profile: %s" % e)
    print(json.dumps({"policy": profile["policy"], "overridden": over}, indent=2))


if __name__ == "__main__":
    main(sys.argv)
