# MCP server

**Goal**: A stdlib Python MCP server, shared by every family plugin, exposes status, policy and cost prediction over stdio, with tools discovered one module per tool.
**Pre-conditions**:
- [ ] core_extraction and cost_model_v0 merged
**Success Gates**:
- ⬜ [run] `python3 -I core/python/mcp_server.py --selftest` drives a real stdio session: `initialize`, `tools/list`, then `tools/call` on each tool; malformed JSON, an unknown method and an unknown tool return JSON-RPC errors without killing the server
- ⬜ [run] `status` reports spend per agent from the state the budget hook already keeps, and the overridden policy keys with their sources; `policy_show` returns the merged policy; `cost_predict` returns `cost_model.predict` output for a given topology
- ⬜ [run] Dropping a new module into `core/python/mcp_tools/` adds a tool with no edit to the server (selftest does this in a temp copy)
- ⬜ [run] Each plugin registers the server under its own name (`.claude-plugin/mcp.json` for Claude Code, root `mcp.json` for the others), and a Claude Code session in a scratch project lists its tools
- ⬜ [review] An adversarial verifier finds no protocol defect, no unbounded read, and no write outside the plugin data folder
**References**: [R01 D2, D3, §4.2](../../../../__reports__/murmuration_family/00-architecture_v0.md) — what the server exposes and why Python; [R05 mcp_server consequence](../../../../__reports__/murmuration_family/01-harness_reach_v0.md) — where each host reads MCP config; the MCP specification (look it up with context7 or the official site) — protocol version, `initialize`, `tools/list`, `tools/call`

## Step 1: Server and tool discovery
**Goal**: A minimal, correct MCP stdio server with pluggable tools.
**Implementation Logic**:
1. Newline-delimited JSON-RPC 2.0 over stdin/stdout; `initialize` (negotiate the protocol version, declare the `tools` capability), `notifications/initialized`, `tools/list`, `tools/call`, `ping`. Logs go to stderr only.
2. Tools are modules in `mcp_tools/` exporting `TOOL` (name, description, inputSchema) and `call(args, ctx)`. `ctx` holds the plugin root, data folder, project root and loaded profile.
3. Inputs are validated against each tool's schema subset; errors come back as tool errors, never as a crash.
**Deliverables**: `core/python/mcp_server.py` (`serve`, `discover_tools`, `selftest`), `core/python/mcp_tools/__init__.py`
**Consistency Checks**: `python3 -I core/python/mcp_server.py --selftest` (expected: PASS)
**Commit**: `feat(core): stdlib MCP server with tools discovered per module`

## Step 2: Status, policy and cost tools
**Goal**: The release-1 read tools of decision D2 work.
**Implementation Logic**:
1. `status`: spend per agent from the budget hook's state, the overridden policy keys and their sources. Read the state the hooks write; do not duplicate it.
2. `policy_show`: the merged policy with sources. `cost_predict`: validate the topology, call `cost_model.predict`, return flows, USD, interval and model name.
3. `registry_list`, `ledger_predict` and `ledger_close` are not here: L3 adds them as modules.
**Deliverables**: `core/python/mcp_tools/status.py`, `core/python/mcp_tools/policy_show.py`, `core/python/mcp_tools/cost_predict.py`
**Consistency Checks**: `python3 -I core/python/mcp_server.py --selftest` (expected: PASS)
**Commit**: `feat(core): status, policy and cost prediction tools`

## Step 3: Register in each plugin
**Goal**: Hosts start the server from each plugin under that plugin's own name.
**Implementation Logic**:
1. Vendor the server into every plugin. Claude Code: `.claude-plugin/mcp.json` (or the form `spawning-agent-plugins` prescribes) with `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/mcp_server.py`. Other hosts: the root `mcp.json` in the form R05 found portable.
2. The server name equals the plugin name, so two families coexist.
3. Check: a headless Claude Code session with `--plugin-dir` in a scratch project lists the tools; remove the scratch project afterwards.
**Deliverables**: `plugins/*/.claude-plugin/mcp.json`, `plugins/*/mcp.json`, vendored server
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check && claude plugin validate plugins/murmuration` (expected: PASS)
**Commit**: `feat(core): register the MCP server in every plugin`
