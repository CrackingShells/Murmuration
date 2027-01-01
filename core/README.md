# core

What the Murmuration plugins share. Nothing here is installed directly: `python3 -I scripts/vendor_core.py`
copies it into `plugins/murmuration-research/` and `plugins/murmuration-software/` (each plugin's
`.core-manifest.json` lists the copies), and CI fails a range whose copies differ from this folder. Edit
here, re-vendor, never edit a copy. The design is `__reports__/murmuration_family/00-architecture_v0.md`.

A plugin differs from the other only by its `profile.json` (name, agent prefix, marker folder, store,
roles with budgets, policy values with their sources) and by its own agents, skills and scripts.
Everything below reads the profile.

| Part | Files | Does |
|:--|:--|:--|
| Profile | `profile.schema.json`, `python/profile.py`, `rust/src/profile.rs` | Loads `profile.json` and merges the user's `~/.config/murmuration/policy.json`, then a project's `.murmuration/policy.json`, over it (in each, top-level `policy`, then `plugins.<name>.policy`); reports which values these files override, and which file set each value |
| Hooks | `python/{handback,git_guard,registry,resume_brief,user_words,install_binary,run_hook}.py`, `rust/src/` | Budget and time notes per subagent, hand-back archive and report checks, the git guard, the agent registry, the SessionStart brief, the user-words log. Budgets and time notes exist only in the Rust binary (`budget.rs`, with the counting in `metering/`): without it there are none. For hand-backs, the git guard and the registry it is golden-equal to the Python hooks, which run when no binary is installed |
| Cost model | `python/cost_model/` | `cache_rule_v0`: the per-call cache rule and closed forms, with fixtures from recorded sessions. `predict` turns a planned topology into token flows and USD with an interval; `decide` prices the policy choices (reviewers, lead continuity). Plugin roles reach the calibration through `policy.calibrated_as`. A later model registers under a new name in `policy.cost_model` |
| Prediction ledger | `python/ledger.py`, `python/ledger_fixtures/` | Records a prediction before a level or wave is dispatched, closes it on the actual spend, and files one drift notice when the actual falls outside the interval |
| MCP server | `python/mcp_server.py`, `python/mcp_tools/` | Standard-library MCP over stdio: `status`, `policy_show`, `registry_list`, `cost_predict`, `ledger_predict`, `ledger_close`. The portable surface for hosts without hooks |
| Software helpers | `python/leaf.py`, `python/verdict.py` | `/leaf` worktree lifecycle and the reviewer verdict parser (the hand-off note writer, `handoff.py`, lives in the software plugin) |
| Skills | `skills/brief-contract/` | How every brief and hand-off note is written: goal, decisions, constraints, done-when; colgrep pointers instead of file lists |
| Skills | `skills/murmuration-guide/` | Which steps go through an MCP tool and why the few others are scripts, how the MCP tools combine for each purpose, what each record in the store means, how to read a drift notice, how to override a policy value |
| Tests | `tests/golden/` | Recorded hook output that the research plugin must keep producing |

Gates, from the repository root: `scripts/vendor_core.py --check`, `scripts/golden_hooks.py --check`
(it also runs `scripts/check_core_generic.py`, which refuses a research-only literal in core, and
usage read or a price held outside `rust/src/metering/`),
`scripts/e2e_handoff.py`, `scripts/e2e_family.py`, and each script's `--selftest`.

## Manifests and the checker

Each plugin's `plugin.spec.json` is the spec the `spawning-agent-plugins` skill generated its manifests
from. A change to the description or other text goes in the spec and in both generated manifests
(`plugin.json` and `.claude-plugin/plugin.json`); `version` is never edited by hand. Two
edits are by hand and a regeneration would drop them: the `com.openai` `hooks` pointer in `plugin.json`
(the hook rows are core's, not a skill-generated script) and `${CLAUDE_PLUGIN_ROOT}` in
`.claude-plugin/mcp.json` (the spec has no key for a Claude-only argument). The marketplace entry lives
in the CrackingShells Nest hub, so no marketplace file is written here.

`claude plugin validate` passes. `check_plugin.py` reports findings in three classes, all kept on purpose:

- MCP `args` carry `${PLUGIN_ROOT}` (Agent Plugins 1.0, which the specification allows in `args`) and
  `${CLAUDE_PLUGIN_ROOT}` (Claude Code), so the launch differs per ecosystem. The server is a script
  inside the plugin, not a published artifact, so there is nothing to pin; a relative path would depend
  on a working directory no host documents.
- `hooks/hooks.json` holds `PostToolBatch`, a Claude Code event. The file is the research plugin's, which
  Claude Code and Codex both read; Codex ignores an event it does not fire.
- Every hook row starts with the compiled hook binary or `python3`, not `uv run`, and names two
  placeholders (`${CLAUDE_PLUGIN_ROOT}`, `${CLAUDE_PLUGIN_DATA}`): the hooks must not depend on `uv`,
  and the binary lives in the data folder.
