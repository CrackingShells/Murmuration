# Core vendoring and drift check

**Goal**: CI refuses a vendored copy that differs from `core/`, builds the hook binary once from `core/rust`, and ships it with a correct manifest into every plugin; the software plugin carries a pinned copy of managing-roadmaps.
**Pre-conditions**:
- [ ] core_extraction merged (`scripts/vendor_core.py`, `.core-manifest.json`)
**Success Gates**:
- ⬜ [run] `python3 -I scripts/vendor_core.py --check` runs in a CI job on every PR and push; locally, the job's commands fail on a planted one-byte drift and pass on the clean tree
- ⬜ [run] The build matrix builds from `core/rust` once per target and `commit_back` writes the binaries and a manifest into each `plugins/*/bin/` whose `build_manifest.py sources-hash` matches that plugin's sources (checked locally with a fixture second plugin)
- ⬜ [static] `.cz.toml` bumps every `plugins/*/.claude-plugin/plugin.json` version together
- ⬜ [run] `core/vendor.json` declares the managing-roadmaps copy with its source repository and commit; `vendor_core.py` copies it into `plugins/murmuration-software/skills/managing-roadmaps/` and `--check` covers it
**References**: [R04 CONTRIBUTING §Versioning](../../../../CONTRIBUTING.md) — release job and `build(bin)`; `.github/workflows/guard-binaries.yml` — the artefact to change

## Step 1: Drift check job
**Goal**: A vendored copy that differs from `core/` fails CI.
**Implementation Logic**:
1. Add a step (or a small job) running `python3 -I scripts/vendor_core.py --check` on PRs and pushes, on ubuntu only (the check is pure Python).
2. The message names the drifted file and says to edit `core/` and re-run `vendor_core.py`.
**Deliverables**: `.github/workflows/guard-binaries.yml` (vendored-copies step)
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `ci(guard-binaries): fail when a vendored copy differs from core`

## Step 2: One build, every plugin
**Goal**: The binaries are built once from `core/rust` and land in each plugin with that plugin's manifest.
**Implementation Logic**:
1. Replace the fixed `PLUGIN=plugins/murmuration` with a list discovered from `plugins/*/profile.json`. Build from `core/rust` (identical to every vendored copy, which step 1 guarantees).
2. `commit_back` copies each target's binary into every plugin's `bin/<target>/` and runs that plugin's `build_manifest.py`; the self-test replay runs per plugin.
3. `.cz.toml`: every plugin's `plugin.json` in `version_files`. `.github/scripts/manifest_matches.py` checks each plugin.
4. No hard-coded plugin name remains in the workflow, so the L3 rename changes no CI line.
**Deliverables**: `.github/workflows/guard-binaries.yml` (plugin discovery, per-plugin `commit_back`), `.github/scripts/manifest_matches.py` (all plugins), `.cz.toml` (`version_files`)
**Consistency Checks**: `python3 -I -c "import sys; t=open('.github/workflows/guard-binaries.yml',encoding='utf-8').read(); sys.exit('plugins/murmuration' in t.replace('plugins/murmuration-',''))"` (expected: PASS)
**Commit**: `ci(guard-binaries): build the hook binary once and ship it to every plugin`

## Step 3: Pinned managing-roadmaps copy
**Goal**: The software plugin ships managing-roadmaps without a plugin dependency.
**Implementation Logic**:
1. `core/vendor.json`: `extras` per plugin, each with source path, repository, commit and destination. For `murmuration-software`: `managing-roadmaps` from `cracking-shells-playbook` at a recorded commit (local checkout `../cracking-shells-playbook`, `plugins/managing-roadmaps/skills/managing-roadmaps`).
2. `vendor_core.py` copies extras when the source is available and the recorded commit matches; `--check` verifies the copy against the manifest hashes without needing the source repository.
3. The copy includes the darwin `dirtree-rdm` binaries as the source ships them; record that Linux and Windows binaries are absent upstream in the plugin README.
**Deliverables**: `core/vendor.json`, `scripts/vendor_core.py` (`extras`), `plugins/murmuration-software/skills/managing-roadmaps/` (generated)
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `build(vendor): pinned managing-roadmaps copy for the software plugin`
