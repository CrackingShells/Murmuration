"""policy_show: the merged policy (the plugin's profile, then the project's `.murmuration/policy.json`) with the source of each entry."""

TOOL = {
    "name": "policy_show",
    "title": "Show the policy",
    "description": "The merged policy of this plugin: every key with its value or range and its `source`, and `overridden`, the keys the project's .murmuration/policy.json replaced with the override's source. "
                   "Give `key` for one entry.",
    "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
        "key": {"type": "string", "minLength": 1, "maxLength": 100, "description": "One policy key, for example lambda or lead.continuity; omit for all of them."}}},
    "annotations": {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
}


def call(args, ctx):
    profile, overridden = ctx.merged()
    policy = profile["policy"]
    if "key" in args:
        if args["key"] not in policy:
            raise ValueError("no policy key %r; the keys are: %s" % (args["key"], ", ".join(sorted(policy))))
        policy, overridden = {args["key"]: policy[args["key"]]}, {k: v for k, v in overridden.items() if k == args["key"]}
    return {"plugin": profile["name"], "policy": policy, "overridden": overridden}
