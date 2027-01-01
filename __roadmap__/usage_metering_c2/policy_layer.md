# Global policy layer

**Goal**: A global `policy.json` applies below the project's file, and `policy_show` names the file behind each value.
**Pre-conditions**:
- [x] C1 is released; R03 section 8 is decided
**Success Gates**:
- ✅ `[run]` The Rust tests, the recorded scenarios and the `--selftest` of `profile.py` and the MCP server pass with a hostile `policy.json` in the real home folder
- ✅ `[behavioral]` The budget hook and the MCP server give the same value for each of the five layers, on the same files
- ✅ `[behavioral]` A broken global file is skipped by the hook and named, with its error, by the tool
**References**: [R03 §4 C2, §5, §8 decision 5](../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Add the global layer to the hook and to the profile
**Goal**: Both readers of policy apply the same five layers in the same order.
**Implementation Logic**:
- Order: profile, global `policy`, global `plugins.<name>.policy`, local `policy`, local `plugins.<name>.policy`.
- Reuse `profile.merge_policy`, which takes several layers, and `budget.lead_policy`. The home folder rule of `price.rs` gets one place that both prices and policy use; the Python side follows the same rule.
- The hook skips a broken file and goes on. A tool names the file and the error.
- The recorded scenarios and self-tests use an empty home folder; check that, since a global file now counts.
- Guard: the two sides disagree on the order.

Result 1: done. Rust `budget::lead_policy` and `profile.load_profile` apply the five layers; `platform::home_dir` is the one home-folder rule, used by prices and policy. Scenario `global_policy_layers_v1` added (12 recorded ones untouched). It went red with the two files swapped, with the two layers of a file swapped, and with a broken global file ending the reading; the `profile.py` block went red with the files swapped, with a broken file skipped and with a file read without a project root.
Policy files are read only with a project root. Without that, `cost_model/selftest.py` (through `ledger.py --selftest` too) took the user's values and failed under a hostile home, and `leaf.py` failed on a broken global file.
Gate checks, run once with a temporary `HOME` and `USERPROFILE` holding the global file (a hostile one, then a broken one), the real `~/.config/murmuration` untouched: `cargo test` (18), `golden_hooks.py --check`, both e2e scripts, `cost_model/selftest.py`, and every `--selftest` pass on macOS, except `core/python/install_binary.py`, which cannot run from `core/` (it looks for `core/scripts/build_manifest.py`) whatever the home folder; its vendored copies pass. Not run on Windows.
Same files to the release binary and to `policy_show`: profile alone 200000, then 2000, 3000, 4000, 5000 as each layer is added, the hook silent one token below each and noticing at it. Broken global: the tool names the file and the parse error, the hook applies the project's 4000. A FIFO as the global file: same, since the hook now reads only a regular file of at most 1 MiB.
**Deliverables**: `core/rust/src/budget.rs`, `core/python/profile.py`, a new recorded scenario under its own name
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` and `python3 -I plugins/murmuration-research/scripts/profile.py --selftest` (expected: PASS)
**Commit**: `feat(policy): apply a global policy file below the project's`

## Step 2: Name the file behind each value
**Goal**: Someone who sees an unexpected limit knows which file to open.
**Implementation Logic**:
`policy_show` keeps its present fields and adds the source of each value. A nested value names the file that set that value, not the file that set its parent.

Result 2: done. `policy_show` adds `files`: per key the file that set the value, and for `calibrated_as` one per role. The new `mcp_server.py --selftest` block went red with the role map attributed as a whole.
**Deliverables**: `core/python/mcp_tools/policy_show.py`, `core/python/mcp_server.py`
**Consistency Checks**: the `--selftest` of both plugins' `mcp_server.py` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(policy): name the file behind each value in policy_show`

## Step 3: Document it
**Goal**: A user finds the global file where the local one is described.
**Implementation Logic**:
The guide skill, `core/README.md`, both plugin READMEs, the build-loop skill and the persisted contracts in `CONTRIBUTING.md`, each where it names the local file today.

Result 3: done, in those files and in the `description` lines of `core/profile.schema.json`.
**Deliverables**: those files
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check` and `python3 -I scripts/check_core_generic.py` (expected: PASS)
**Commit**: `docs(policy): describe the global policy file`
