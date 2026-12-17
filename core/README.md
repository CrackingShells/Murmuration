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
| Profile | `profile.schema.json`, `python/profile.py`, `rust/src/profile.rs` | Loads `profile.json` and merges a project's `.murmuration/policy.json` over it (top-level `policy`, then `plugins.<name>.policy`); reports which values a project overrides |
| Hooks | `python/{budget,handback,git_guard,registry,resume_brief,user_words,install_binary,run_hook}.py`, `rust/src/*.rs` | Budget and time notes per subagent, hand-back archive and report checks, the git guard, the agent registry, the SessionStart brief, the user-words log. The Rust binary is golden-equal to the Python hooks, which run when no binary is installed |
| Cost model | `python/cost_model/` | `phase_a_v0`: the per-call cache rule and closed forms of the `agent-cost-theory` lab, with fixtures from its recorded results. `predict` turns a planned topology into token flows and USD with an interval; `decide` prices the policy choices (reviewers, lead continuity). Plugin roles reach the calibration through `policy.calibrated_as`. A later model registers under a new name in `policy.cost_model` |
| Prediction ledger | `python/ledger.py`, `python/ledger_fixtures/` | Records a prediction before a level or wave is dispatched, closes it on the actual spend, and files one drift notice when the actual falls outside the interval |
| MCP server | `python/mcp_server.py`, `python/mcp_tools/` | Standard-library MCP over stdio: `status`, `policy_show`, `registry_list`, `cost_predict`, `ledger_predict`, `ledger_close`. The portable surface for hosts without hooks |
| Software helpers | `python/leaf.py`, `python/verdict.py` | `/leaf` worktree lifecycle and the reviewer verdict parser (the hand-off note writer, `handoff.py`, lives in the software plugin) |
| Skills | `skills/brief-contract/` | How every brief and hand-off note is written: goal, decisions, constraints, done-when; colgrep pointers instead of file lists |
| Skills | `skills/murmuration-guide/` | How the MCP tools combine for each purpose, what each record in the store means, how to read a drift notice, how to override a policy value |
| Tests | `tests/golden/` | Recorded hook output that the research plugin must keep producing |

Gates, from the repository root: `scripts/vendor_core.py --check`, `scripts/golden_hooks.py --check`
(it also runs `scripts/check_core_generic.py`, which refuses a research-only literal in core),
`scripts/e2e_handoff.py`, `scripts/e2e_family.py`, and each script's `--selftest`.

`vendor.json` pins what is copied from other repositories (today the `managing-roadmaps` skill, into
the software plugin only), with its commit and checksum.
