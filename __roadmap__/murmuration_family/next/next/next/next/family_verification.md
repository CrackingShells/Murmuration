# Family verification

**Goal**: The plan's end-to-end checks run on the integrated branch: research unchanged, parameters swappable without a rebuild, the two plugins coexisting, the software loop working on a toy repository, and both plugins installable from a scratch marketplace.
**Pre-conditions**:
- [ ] All L3 leaves merged into `feat/murmuration-family`
**Success Gates**:
- ⬜ [run] `python3 -I scripts/golden_hooks.py --check` passes against the goldens recorded before the split (research behaviour unchanged after the rename, prefix aside)
- ⬜ [run] Changing `lambda`, `restart_overhead_K` or `lead.continuity` in a project's `.murmuration/policy.json` changes the corresponding `decide()` answer and hand-off behaviour without a rebuild, and `status` shows the override with its source
- ⬜ [run] With both plugins enabled in one scratch project, each budget hook budgets only its own family's agents, each MCP server answers under its own name, and the data folders are distinct
- ⬜ [run] On a toy repository with a three-leaf roadmap: `/leaf` creates and cleans worktrees, the git guard denies the M4 commands, a lead hand-off resumes with roadmap and registry intact, verdicts parse into `review` ledger records, and a predicted level closes with a drift verdict
- ⬜ [run] `check_plugin.py` passes on both plugin trees, and a scratch local marketplace installs both into a clean Claude Code config directory
- ⬜ [static] `__reports__/murmuration_family/04-verification_v0.md` records every check with its command and output summary
**References**: the plan's Verification section, carried into [R01](../../../../../../__reports__/murmuration_family/00-architecture_v0.md) §7 risks; `scripts/golden_hooks.py`, `scripts/e2e_handoff.py` — existing harnesses to reuse

## Step 1: Toy-repository end-to-end
**Goal**: The software loop works outside unit tests.
**Implementation Logic**:
1. `scripts/e2e_family.py`: create a scratch git repository with a three-leaf roadmap (via the vendored `dirtree-rdm`), enable both plugins with `--plugin-dir`, and drive the checks of gates 2–4 with scripted hook payloads and headless `claude -p` where a real session is needed.
2. Everything runs under one temp root that is removed at the end, including any `CARGO_TARGET_DIR`.
**Deliverables**: `scripts/e2e_family.py` (`toy_repo`, `check_overrides`, `check_coexistence`, `check_software_loop`)
**Consistency Checks**: `python3 -I scripts/e2e_family.py` (expected: PASS)
**Commit**: `test(family): end-to-end checks of both plugins on a toy repository`

## Step 2: Install check and report
**Goal**: Both plugins install from a marketplace, and the results are on record.
**Implementation Logic**:
1. A scratch local marketplace listing both plugins; install into a temporary config directory (`CLAUDE_CONFIG_DIR`); list skills, agents and MCP tools; remove the directory.
2. Run `check_plugin.py` on both trees. Write the report: each gate, command, outcome, and anything left unverified.
**Deliverables**: `scripts/e2e_family.py` (`check_install`), `__reports__/murmuration_family/04-verification_v0.md`
**Consistency Checks**: `python3 -I scripts/e2e_family.py --install && test -s __reports__/murmuration_family/04-verification_v0.md` (expected: PASS)
**Commit**: `reports(murmuration_family): end-to-end verification of the family`
