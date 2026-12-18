"""The tools of the MCP server: one module in this folder is one tool, found by `mcp_server.discover_tools` (a file whose name starts with `_` is not a tool).

A module exports
    TOOL     {"name": str matching [A-Za-z0-9_-]{1,64}, "description": str, "inputSchema": {"type": "object", ...}} and optionally "title" and "annotations"
             (a read-only tool sets {"readOnlyHint": true}); the schema uses only the keywords of `mcp_server.SCHEMA_KEYWORDS`
    call(args, ctx)   `args` already fits the schema; returns a JSON-serialisable dict (sent as text and as structuredContent) or a str.
                      Raise ValueError (or profile.ProfileError) with a message the model can act on: it becomes a result with isError. Any other exception is logged and
                      reported without its detail.
`ctx` is the server's Context: plugin_root, data_dir (None unless the host gives one), project_root, profile, merged() -> (profile, overridden), lab_root().
A tool reads with a cap on every file and does not write: the server's contract is read-only. The exceptions are `ledger_predict` and `ledger_close` (one appended line each, annotated readOnlyHint false); a tool that records something else belongs in its own leaf with its own tests.
A broken module is logged and skipped at start; the server serves the rest. A new module needs a server restart.
"""
