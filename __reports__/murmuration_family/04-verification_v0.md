# Murmuration family: end-to-end verification

Date: 2026-12-17. Leaf: [`family_verification`](../../__roadmap__/murmuration_family/next/next/next/next/family_verification.md).
Tree: `task/mf-family-verification` off `feat/murmuration-family` (all of L0-L3 merged). Informs [architecture v0](00-architecture_v0.md) section 7.

## Findings

1. **Gates 1-4 pass; gate 5 half passes.** Both plugins install from a scratch marketplace and their MCP servers connect through the loader. `check_plugin.py` reports 18 and 20 problems, in four classes, all from design choices the checker does not know (below).
2. **One merged leaf was wrong, and is fixed.** `cost_predict` and `ledger_predict` refused every plugin role. Each profile now maps its roles to calibrated Candler types (`policy.calibrated_as`, with basis and source), merged before this report. Two other points remain open: the hook binaries wait for a CI rebuild, and `check_plugin.py` and the family disagree on four conventions, which the roadmap records as a deviation.
3. **No model session was used.** The hook payloads are scripted in the shape the platform sends; what that leaves open is listed per gate.

## Gates

| # | Gate | Command | Outcome |
|:--|:--|:--|:--|
| 1 | Research unchanged | `python3 -I scripts/golden_hooks.py --check` | PASS: 0 differences against the recorded goldens, binary equal to the Python hooks; `check_core_generic` 0 findings in 46 files (44 s) |
| 2 | Parameters swap without a rebuild | `python3 -I scripts/e2e_family.py` | PASS: `lambda` 9 to 20 flips `second_reviewer` to two reviewers (software and research); `restart_overhead_K` 3-20 to 40-60 flips `lead_continuity` to compaction; `lead.handoff_at` 250000 moves the hand-off notice, `lead.continuity` compact silences it; `status` and `policy_show` list each override with its source; plugin trees byte-identical before and after |
| 3 | Coexistence | same | PASS: research, alias `murmuration:` and software agents are each budgeted by their own hook only; built-in `general-purpose` by neither; stores `__statera__` and `__instrumenta__` hold their own registry and `harness.jsonl` lines; servers answer as `murmuration-research` and `murmuration-software`; a `plugins.<name>.policy` override reaches only its plugin |
| 4 | Software loop on a toy repository | same | PASS: `/leaf` new, list, refusal of uncommitted and unmerged work, done after merge (worktree, target dir, branch, shared folders gone); the guard denies 11 M4 forms over uncommitted work, passes 7 safe ones, denies subagent `git push` only; reviewer hand-back stored, `ACCEPT` and `FIX` (2 findings) become `review` ledger records, a text with no verdict files nothing; a stub lead reading only the hand-off note scores 6 of 6, the compact brief too, roadmap and registry bytes unchanged; a predicted level (USD 0.16) closes with `inside: false` and a drift notice; `scripts/e2e_handoff.py` passes |
| 5a | `check_plugin.py` on both trees | `python3 -I check_plugin.py --root plugins/<name> --spec plugins/<name>/plugin.spec.json` | FAIL: research 18, software 20. Classes: hook command not `uv run ...` (11, 13); plugin root not the only placeholder (3, 3); `PostToolBatch` not portable (1, 1); MCP placeholders in args and per-ecosystem launch drift (3, 3). The hook rows use `python3` and `${CLAUDE_PLUGIN_DATA}/bin/murmuration.exe` on purpose |
| 5b | Install from a scratch marketplace | `python3 -I scripts/e2e_family.py --install` | PASS: temporary `CLAUDE_CONFIG_DIR` and `HOME`, no login, no network; both installed (0.3.3); research 4 skills, 5 agents; software 3 skills plus `/leaf`, 4 agents; each server lists 6 tools; `claude mcp list` shows both Connected, so the loader does substitute the `${CLAUDE_PLUGIN_ROOT}` the checker flags |

Total: 54 checks, 0 failures (`scripts/e2e_family.py --install`). The scratch root, the config directory and the marketplace copy are deleted at the end.

## Points for the coordinator

| Point | Detail | Consequence |
|:--|:--|:--|
| Stale research binary | `install_binary.py` refuses the shipped research binaries: `scripts/budget.py` changed since they were built | Hooks run as Python until CI rebuilds; the Rust path is covered by gate 1 only |
| No software binary | `plugins/murmuration-software` has no `bin/` | Same fallback, no Rust path in production until CI builds one |
| Checker conventions | `check_plugin.py` 1.2.0 expects `uv run` launchers and portable events; the family chose a data-folder binary and `PostToolBatch` | Either the spec records the deviations or the family follows the checker; gate 5a cannot pass as worded |
| Small drift | Research MCP launch had `-I`, software had not | Fixed with the role mapping; both now launch `python3 -I` (re-run: 0 failures) |
| Cost model roles | `ledger_predict` knew only the lab's agent types (`general-purpose`, `Plan`, `spec-verifier`, `main`); `implementer` was refused | Fixed: `policy.calibrated_as` maps implementer and reviewer to measured Candler types, scout and the research roles to unmeasured proxies; the coordinator predicted an implementer over the software MCP server (USD 2.05, 0.37-11.34) |

## Not verified

- A real session: no model dispatched an agent, so the hook payloads are scripted and the platform's own delivery of `SubagentStart` notes, `SubagentHandback` and `/leaf` expansion is untested here (`e2e_handoff.py --live` exists and spends tokens).
- The Rust hooks on the family project: gate 1 compares them with the Python hooks, but gates 2-4 ran the Python launcher.
- Codex and other Agent Plugins clients: only Claude Code was used.
