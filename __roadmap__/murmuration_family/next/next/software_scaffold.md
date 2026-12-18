# Software plugin scaffold

**Goal**: `plugins/murmuration-software/` is an installable plugin for Claude Code, Agent Plugins 1.0 clients and Codex, with its profile and the core hooks wired to its own prefix.
**Pre-conditions**:
- [ ] software_roles_design and core_extraction merged
**Success Gates**:
- ⬜ [run] `claude plugin validate plugins/murmuration-software` passes
- ⬜ [run] `check_plugin.py` from the `spawning-agent-plugins` skill passes on the plugin tree, or every remaining warning is justified in the plugin README
- ⬜ [run] `plugins/murmuration-software/profile.json` validates through `core/python/profile.py`; its prefix is `murmuration-software:`, marker `__roadmap__`, roles lead/implementer/reviewer/scout with the budgets of R01 §5, and a policy block with sources
- ⬜ [run] The core hook selftests pass inside the software plugin after `vendor_core.py` (the budget hook budgets `murmuration-software:implementer` and ignores `murmuration:explorer`)
**References**: [R05 consequences](../../../../__reports__/murmuration_family/01-harness_reach_v0.md) — which manifests and files to emit; the `spawning-agent-plugins` skill — generates manifests from one spec; [R01 §5](../../../../__reports__/murmuration_family/00-architecture_v0.md) — roles and budgets

## Step 1: Manifests from one spec
**Goal**: The three manifests exist and agree.
**Implementation Logic**:
1. Load the `spawning-agent-plugins` skill and follow it: one spec, generating `.claude-plugin/plugin.json` (Claude Code, with agents), the root `plugin.json` restricted to the Agent Plugins whitelist with `extensions["com.openai"].hooks`, and nothing for hosts R05 defers.
2. Name `murmuration-software`, version equal to the research plugin's (one family version), licence AGPL-3.0-only, description saying what works on which host.
3. Add the plugin to the root `.claude-plugin/marketplace.json`.
**Deliverables**: `plugins/murmuration-software/.claude-plugin/plugin.json`, `plugins/murmuration-software/plugin.json`, the spec file the skill uses, `.claude-plugin/marketplace.json`
**Consistency Checks**: `claude plugin validate plugins/murmuration-software` (expected: PASS)
**Commit**: `feat(software): manifests for Claude Code, Agent Plugins and Codex`

## Step 2: Profile, hooks and README
**Goal**: The software plugin runs the core hooks on its own agents.
**Implementation Logic**:
1. `profile.json` as in the gates; policy keys and sources as the research profile, plus `lead.continuity = "handoff"`, `lead.handoff_at` just under the auto-compact window, `reviewers.per_leaf = 1`, `reviewers.on_tie = 1`, `lambda = 9`, `worker.turn_limit = null`, `scout.when = "design_time"`.
2. `hooks/hooks.json`: the core rows (binary install, budget, hand-back, user words, resume brief) as in the research plugin, minus research-only rows. L3 adds the software hooks.
3. Run `vendor_core.py` so the core lands in the plugin. README: per-host table (what is enforced, what is advisory where hooks are missing), and the managing-roadmaps binaries note.
**Deliverables**: `plugins/murmuration-software/profile.json`, `plugins/murmuration-software/hooks/hooks.json`, `plugins/murmuration-software/README.md`, `plugins/murmuration-software/LICENSE`, vendored core
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check && python3 -I plugins/murmuration-software/scripts/budget.py --selftest` (expected: PASS)
**Commit**: `feat(software): profile, core hooks and README`
