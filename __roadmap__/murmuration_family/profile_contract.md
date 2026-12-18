# Profile contract and policy block

**Goal**: One schema defines a plugin's profile and its sourced policy block, and one stdlib loader merges a project override over it and reports what was overridden.
**Pre-conditions**:
- [x] Architecture v0 §4.1 and decision D1 written
**Success Gates**:
- ⬜ [run] `python3 -I core/python/profile.py --selftest` exits 0 and covers: a valid profile loads; a value without `source` is rejected; a top-level override and a per-plugin override merge in the D1 order; an unknown policy key in an override is rejected, not silently kept
- ⬜ [run] `plugins/murmuration/profile.json` validates through the loader, and its role table equals today's `DEFAULT`/`TIME_DEFAULT` in `budget.py` (a selftest case reads both)
- ⬜ [static] Every hook and script in architecture §1's table is classified generic or research-only in `core/README.md`, with the profile key that replaces each hard-coded research value
**References**: [R01 §3 D1, §4.1](../../__reports__/murmuration_family/00-architecture_v0.md) — merge order and the profile shape; `budget.py` role tables and its `murmuration:` prefix checks (locate with colgrep) — the values the profile must carry

## Step 1: Schema and loader with tests
**Goal**: The profile contract exists as a JSON Schema and a loader that enforces it.
**Implementation Logic**:
1. `core/profile.schema.json` (draft 2020-12): `name`, `prefix`, `marker`, `roles` (budget_usd, time_min, model, handback_check), `resume_brief`, `policy`. Every policy entry is `Sourced`: `{value, source}` or `{low, high, source}`. Release-1 keys as in R01 §4.1, including `reviewers.on_tie = 1` and `lead.handoff_at`.
2. `core/python/profile.py`, stdlib only. No schema library exists in stdlib, so write a small validator for exactly the shapes the schema uses, and keep the two in step with a selftest that walks the schema. `load_profile(plugin_root, project_root)` reads `profile.json`, then `.murmuration/policy.json` (top-level `policy`, then `plugins.<name>.policy`), and returns `(profile, overridden)`, where `overridden` maps each overridden key to the override's source.
3. A missing override file is normal; a malformed one raises `ProfileError` with a message the caller can show, never a silent default.
**Deliverables**: `core/profile.schema.json`; `core/python/profile.py` (`load_profile`, `merge_policy`, `validate_profile`, `ProfileError`, `selftest`)
**Consistency Checks**: `python3 -I core/python/profile.py --selftest` (expected: PASS)
**Commit**: `feat(core): profile schema and loader with project overrides`

## Step 2: Research profile and the generic/research split
**Goal**: The research plugin's hard-coded values are written down as its profile, and every hook is classified.
**Implementation Logic**:
1. `plugins/murmuration/profile.json`: name `murmuration` (the rename is L3), prefix `murmuration:`, marker `__statera__`, the five roles with today's budget and time defaults, `handback_check: report` for explorer only, `resume_brief: research`, and the policy block with sources (λ: "Eliott 2026-12-17; λ* ≈ 9 from w02-c9"; K: "probe bracket 3–20, unmeasured; synthesis row 1"; and so on). Nothing reads it yet.
2. `core/README.md`: a table of every hook and script with its generic part, its research-only part, and the profile key that replaces each hard-coded value. This is the work list for `core_extraction`.
3. A selftest case asserts the profile's role table equals `budget.py`'s tables, so drift between them fails before the extraction.
**Deliverables**: `plugins/murmuration/profile.json`; `core/README.md` (split table); `core/python/profile.py` (selftest case `research_profile_matches_budget_tables`)
**Consistency Checks**: `python3 -I core/python/profile.py --selftest` (expected: PASS)
**Commit**: `feat(core): research profile and the generic/research split of the hooks`
