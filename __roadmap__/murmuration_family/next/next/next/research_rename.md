# Research rename

**Goal**: `murmuration` becomes `murmuration-research` and no lab breaks: both agent prefixes are budgeted for one release, `/lab` offers to rewrite the old agent line, and the marketplace `renames` entry is prepared locally for Eliott to publish.
**Pre-conditions**:
- [ ] L2 merged; the other L3 leaves merged first (this leaf rebases over them)
**Success Gates**:
- ⬜ [run] `claude plugin validate plugins/murmuration-research`, every research selftest and `vendor_core.py --check` pass
- ⬜ [run] In a scratch lab the budget hook budgets both `murmuration:explorer` and `murmuration-research:explorer` against the same table, and ignores `murmuration-software:implementer`
- ⬜ [run] In a scratch lab whose `settings.local.json` holds `"agent": "murmuration:research-pi"`, `lab_init.py` reports the old line and rewrites it only with `--migrate`; no other byte changes
- ⬜ [static] The marketplace change (`"renames": {"murmuration": "murmuration-research"}` plus the new entry) is committed on a local branch of the marketplace checkout the coordinator names; nothing is pushed
- ⬜ [static] No `plugins/murmuration/` path remains outside history, CHANGELOG and the rename notes
**References**: Claude Code plugin marketplace docs on `renames` (look up through context7 or the official docs); [R01](../../../../../__reports__/murmuration_family/00-architecture_v0.md) — migration rules; the marketplace checkout path comes from the coordinator's brief

## Step 1: Move the plugin and accept both prefixes
**Goal**: The research plugin lives at its new path and name, and old agent types still count.
**Implementation Logic**:
1. `git mv plugins/murmuration plugins/murmuration-research`; rename in both manifests, `profile.json` (`name`, `prefix`), the repository marketplace, README and CONTRIBUTING. CI discovers plugins by `profile.json`, so the workflow should need no edit; if it does, that is an L2 defect to report.
2. `profile.json` gains `prefix_aliases: ["murmuration:"]`; core `role_of` accepts aliases in Python and Rust (schema updated). The alias is documented as removed in the next minor release.
3. Re-vendor and rerun every selftest.
- Agent Plugins 1.0 hosts discover a plugin by its root `plugin.json`, which the research plugin lacks (found by mcp_server). Give the renamed plugin the same manifest set the software scaffold has, so its root `mcp.json` is found.
**Deliverables**: `plugins/murmuration-research/` (moved), `core/profile.schema.json` (`prefix_aliases`), `core/python/budget.py` and `core/rust/src/budget.rs` (alias match), `.claude-plugin/marketplace.json`
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check && claude plugin validate plugins/murmuration-research` (expected: PASS)
**Commit**: `feat(research)!: rename the plugin to murmuration-research and accept the old prefix`

## Step 2: Lab migration
**Goal**: An existing lab is told about the rename and can fix itself.
**Implementation Logic**:
1. `lab_init.py` (and the `/lab` command text) detects the old agent line in `settings.local.json` and prints the exact rewrite; `--migrate` applies it and keeps every other byte.
2. `user_words.py` matches both `/murmuration:lab` and `/murmuration-research:lab`.
**Deliverables**: `plugins/murmuration-research/scripts/lab_init.py` (`migrate_agent_line`), `core/python/user_words.py` (both lab commands), selftests
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/lab_init.py --selftest && python3 -I plugins/murmuration-research/scripts/user_words.py --selftest` (expected: PASS)
**Commit**: `feat(research): offer the agent-line rewrite to labs made before the rename`

## Step 3: Marketplace rename, prepared locally
**Goal**: The marketplace change exists for Eliott to publish, with the release order written down.
**Implementation Logic**:
1. On a local branch `feat/murmuration-research-rename` of the marketplace checkout: the `renames` entry and the new plugin entry. Commit there only.
2. `__reports__/murmuration_family/03-rename_notes.md`: what to publish in which order (this repository's release first, then the marketplace), and what users see.
**Deliverables**: marketplace local branch commit; `__reports__/murmuration_family/03-rename_notes.md`
**Consistency Checks**: `test -s __reports__/murmuration_family/03-rename_notes.md` (expected: PASS)
**Commit**: `reports(murmuration_family): rename and release order for the marketplace`
