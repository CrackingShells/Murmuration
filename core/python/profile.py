#!/usr/bin/env python3
"""Load a plugin's profile and merge the project's policy override over it.

Python standard library only. The profile shape is `core/profile.schema.json`; this file validates exactly the JSON Schema keywords
that schema uses (`selftest` walks the schema and fails on a keyword the validator lacks, so the two stay in step).

    profile.py --selftest                              check the validator, the merge and the research profile
    profile.py PLUGIN_ROOT [PROJECT_ROOT]              print the merged policy and the overridden keys

Merge order (architecture D1): the profile's `policy`, then the top-level `policy` of `<project>/.murmuration/policy.json`,
then its `plugins.<name>.policy`. An override replaces a whole entry; its `source` is reported. A missing override file is normal;
a malformed one raises ProfileError.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OVERRIDE_PATH = os.path.join(".murmuration", "policy.json")
KEYWORDS = {"$schema", "$id", "$defs", "$ref", "title", "description", "type", "enum", "properties", "required",
            "additionalProperties", "minimum", "minLength", "pattern"}
TYPES = {"object": dict, "string": str, "null": type(None), "boolean": bool}


class ProfileError(Exception):
    """A profile or an override that cannot be used; the message is meant to be shown."""


def schema_path():
    for p in (os.path.join(HERE, "..", "profile.schema.json"), os.path.join(HERE, "profile.schema.json")):
        if os.path.exists(p):
            return os.path.normpath(p)
    raise ProfileError("profile.schema.json not found beside %s" % HERE)


def load_schema():
    return read_json(schema_path())


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except OSError as e:
        raise ProfileError("cannot read %s: %s" % (path, e.strerror or e))
    except ValueError as e:
        raise ProfileError("%s is not valid JSON: %s" % (path, e))


def is_type(value, name):
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, TYPES[name]) and not (name != "boolean" and isinstance(value, bool))


def check(value, schema, root, where, errors):
    """Append to `errors` one line per violation of `schema` by `value` (the keywords in KEYWORDS only)."""
    if "$ref" in schema:
        node = root
        for part in schema["$ref"][2:].split("/"):
            node = node[part]
        return check(value, node, root, where, errors)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(is_type(value, n) for n in names):
            return errors.append("%s: expected %s" % (where, " or ".join(names)))
    if "enum" in schema and value not in schema["enum"]:
        errors.append("%s: must be one of %s" % (where, ", ".join(json.dumps(x) for x in schema["enum"])))
    if "minimum" in schema and is_type(value, "number") and value < schema["minimum"]:
        errors.append("%s: below the minimum %s" % (where, schema["minimum"]))
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append("%s: empty" % where)
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append("%s: does not match %s" % (where, schema["pattern"]))
    if isinstance(value, dict):
        for k in schema.get("required", []):
            if k not in value:
                errors.append("%s: missing %r" % (where, k))
        props, extra = schema.get("properties", {}), schema.get("additionalProperties", True)
        for k, v in value.items():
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
            merged[key] = entry
            overridden[key] = entry["source"]
    return merged, overridden


def load_override(project_root):
    """The override file's content, or None when the project has none."""
    path = os.path.join(project_root, OVERRIDE_PATH) if project_root else None
    if not path or not os.path.exists(path):
        return None, path
    data = read_json(path)
    errors = validate(data, "Override", path)
    if errors:
        raise ProfileError("; ".join(errors))
    return data, path


def load_profile(plugin_root, project_root=None):
    """(profile, overridden): the plugin's profile.json with the project's override merged into its policy."""
    path = os.path.join(plugin_root, "profile.json")
    profile = validate_profile(read_json(path), path)
    override, opath = load_override(project_root)
    if override is None:
        return profile, {}
    name = profile["name"]
    layers = [(opath + " policy", override.get("policy", {})),
              (opath + " plugins.%s.policy" % name, (override.get("plugins", {}).get(name) or {}).get("policy", {}))]
    policy, overridden = merge_policy(profile["policy"], *layers)
    return dict(profile, policy=policy), overridden


def schema_keywords(node, found):
    if isinstance(node, dict):
        for k, v in node.items():
            found.add(k)
            if k in ("properties", "$defs"):   # the keys below these are names, not keywords
                for sub in v.values():
                    schema_keywords(sub, found)
            elif k == "additionalProperties" and isinstance(v, dict):
                schema_keywords(v, found)
    return found


def selftest():
    import copy
    import tempfile
    schema = load_schema()
    unsupported = schema_keywords(schema, set()) - KEYWORDS
    assert not unsupported, "the schema uses keywords the validator lacks: %s" % sorted(unsupported)

    def src(**kw):
        return dict(kw, source="selftest 2026-12-17")
    profile = {"name": "demo", "prefix": "demo:", "marker": "__demo__", "resume_brief": "research",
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

    # 1. a valid profile loads
    assert validate_profile(copy.deepcopy(profile)) and not validate(profile)
    with tempfile.TemporaryDirectory() as tmp:
        plug, proj = os.path.join(tmp, "plug"), os.path.join(tmp, "proj")
        os.makedirs(plug)
        os.makedirs(os.path.join(proj, ".murmuration"))
        json.dump(profile, open(os.path.join(plug, "profile.json"), "w", encoding="utf-8"))
        got, over = load_profile(plug, proj)   # no override file: normal
        assert got == profile and over == {}, (got, over)
        assert load_profile(plug)[1] == {} and load_profile(plug, None)[0] == profile
        # 2. a value without `source` is rejected; so is a bad shape
        rejects(dict(profile, policy={"lambda": {"value": 9}}), "missing 'source'")
        rejects(dict(profile, policy={"lambda": {"value": 9, "source": ""}}), "empty")
        rejects(dict(profile, policy={"restart_overhead_K": src(value=3)}), "unknown key 'value'")
        rejects(dict(profile, policy={"lead.continuity": src(value="never")}), "must be one of")
        rejects({k: v for k, v in profile.items() if k != "roles"}, "missing 'roles'")
        rejects(dict(profile, roles={"w": {"budget_usd": 1, "time_min": 1, "model": "m", "handback_check": "maybe"}}), "must be one of")
        # 3. D1 order: profile, then top-level, then per-plugin; the override's source is reported
        ov = {"policy": {"lambda": src(value=5), "restart_overhead_K": src(low=1, high=2)},
              "plugins": {"demo": {"policy": {"lambda": {"value": 7, "source": "plugin layer"}, "lead.handoff_at": src(value=900000)}},
                          "other": {"policy": {"lambda": src(value=1)}}}}
        json.dump(ov, open(os.path.join(proj, OVERRIDE_PATH), "w", encoding="utf-8"))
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
            json.dump(bad, open(os.path.join(proj, OVERRIDE_PATH), "w", encoding="utf-8"))
            try:
                load_profile(plug, proj)
            except ProfileError as e:
                assert text in str(e) and "policy.json" in str(e), (text, str(e))
            else:
                raise AssertionError("accepted %s" % text)
        open(os.path.join(proj, OVERRIDE_PATH), "w", encoding="utf-8").write("{not json")
        try:
            load_profile(plug, proj)
        except ProfileError as e:
            assert "not valid JSON" in str(e)
        else:
            raise AssertionError("malformed override accepted")
    research_profile_matches_budget_tables()
    print("PASS")


def research_profile_matches_budget_tables():
    """The research plugin's role table equals budget.py's, so drift fails before the extraction."""
    plugin = os.path.normpath(os.path.join(HERE, "..", "..", "plugins", "murmuration"))
    if not os.path.exists(os.path.join(plugin, "profile.json")):
        return print("research_profile_matches_budget_tables: skipped (no plugins/murmuration/profile.json beside core/)")
    sys.path.insert(0, os.path.join(plugin, "scripts"))
    import budget
    profile, _ = load_profile(plugin)
    roles = profile["roles"]
    assert {r: v["budget_usd"] for r, v in roles.items()} == budget.DEFAULT, "budget_usd drifted from budget.DEFAULT"
    assert {r: v["time_min"] for r, v in roles.items()} == budget.TIME_DEFAULT, "time_min drifted from budget.TIME_DEFAULT"
    assert profile["prefix"] == "murmuration:" and profile["marker"] == "__statera__"
    assert [r for r, v in roles.items() if v["handback_check"] == "report"] == ["explorer"]
    assert (budget.OTHER_ROLE, budget.OTHER_TIME) == (2.0, 15.0), "the fallback for an unlisted role changed"


def main(argv):
    if argv[1:] == ["--selftest"]:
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
