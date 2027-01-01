# Global policy layer

**Goal**: A global `policy.json` applies below the project's file, and `policy_show` names the file behind each value.
**Pre-conditions**:
- [x] C1 is released; R03 section 8 is decided
**Success Gates**:
- ⬜ `[run]` The Rust tests, the recorded scenarios and the `--selftest` of `profile.py` and the MCP server pass with a hostile `policy.json` in the real home folder
- ⬜ `[behavioral]` The budget hook and the MCP server give the same value for each of the five layers, on the same files
- ⬜ `[behavioral]` A broken global file is skipped by the hook and named, with its error, by the tool
**References**: [R03 §4 C2, §5, §8 decision 5](../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Add the global layer to the hook and to the profile
**Goal**: Both readers of policy apply the same five layers in the same order.
**Implementation Logic**:
- Order: profile, global `policy`, global `plugins.<name>.policy`, local `policy`, local `plugins.<name>.policy`.
- Reuse `profile.merge_policy`, which takes several layers, and `budget.lead_policy`. The home folder rule of `price.rs` gets one place that both prices and policy use; the Python side follows the same rule.
- The hook skips a broken file and goes on. A tool names the file and the error.
- The recorded scenarios and self-tests use an empty home folder; check that, since a global file now counts.
- Guard: the two sides disagree on the order.

Result 1: pending
**Deliverables**: `core/rust/src/budget.rs`, `core/python/profile.py`, a new recorded scenario under its own name
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` and `python3 -I plugins/murmuration-research/scripts/profile.py --selftest` (expected: PASS)
**Commit**: `feat(policy): apply a global policy file below the project's`

## Step 2: Name the file behind each value
**Goal**: Someone who sees an unexpected limit knows which file to open.
**Implementation Logic**:
`policy_show` keeps its present fields and adds the source of each value. A nested value names the file that set that value, not the file that set its parent.

Result 2: pending
**Deliverables**: `core/python/mcp_tools/policy_show.py`, `core/python/mcp_server.py`
**Consistency Checks**: the `--selftest` of both plugins' `mcp_server.py` and `python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(policy): name the file behind each value in policy_show`

## Step 3: Document it
**Goal**: A user finds the global file where the local one is described.
**Implementation Logic**:
The guide skill, `core/README.md`, both plugin READMEs, the build-loop skill and the persisted contracts in `CONTRIBUTING.md`, each where it names the local file today.

Result 3: pending
**Deliverables**: those files
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check` and `python3 -I scripts/check_core_generic.py` (expected: PASS)
**Commit**: `docs(policy): describe the global policy file`
