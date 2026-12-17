# Core extraction

**Goal**: The generic hooks live in `core/`, read every research-specific value from `profile.json`, and are vendored back into `plugins/murmuration/` with byte-identical behaviour.
**Pre-conditions**:
- [ ] profile_contract merged: `core/python/profile.py` and `core/README.md` (the split table is this leaf's work list)
**Success Gates**:
- ⬜ [run] `python3 -I scripts/golden_hooks.py --check` exits 0 after every step: hook stdout, exit codes and `harness.jsonl` lines on the recorded payloads equal the goldens recorded in step 1
- ⬜ [run] The CI self-test loop (`user_words lab_init lab_status budget handback resume_brief build_manifest`, each `--selftest`), `check_text_io.py` and `cargo test --features testclock` pass in `plugins/murmuration/`
- ⬜ [run] `python3 -I scripts/vendor_core.py --check` exits 0, and exits 1 after any byte of a vendored file is changed
- ⬜ [static] No `murmuration:` literal and no role table remains in `core/` outside tests and fixtures; `budget.py`'s `DEFAULT`/`TIME_DEFAULT` come from the profile
- ⬜ [review] An adversarial verifier tries to find a payload where research output changes and fails to
**References**: [R01 §2](../../../__reports__/murmuration_family/00-architecture_v0.md) — vendoring layout; `core/README.md` — which part of each hook is generic and which profile key replaces each hard-coded value

## Step 1: Record golden hook outputs
**Goal**: The research plugin's current behaviour is pinned before anything moves.
**Implementation Logic**:
1. `scripts/golden_hooks.py` (repository tool, not shipped): run each hook (`budget`, `handback`, `resume_brief`, `user_words`) through its Python entry and through the built binary, on the payloads the selftests already construct plus a few recorded real events, in a temp lab; capture stdout, exit code and the files written (`harness.jsonl`, hand-back archive).
2. Normalise only what varies by run (temp paths, clock via `MURMURATION_NOW` / the `testclock` feature), and record goldens under `core/tests/golden/`.
3. `--check` replays and compares byte for byte; `--record` rewrites goldens and is only used in this step.
**Deliverables**: `scripts/golden_hooks.py` (`record`, `check`, `PAYLOADS`); `core/tests/golden/*.json`
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `test(core): record golden hook outputs before the split`

## Step 2: Move the generic code into core and vendor it back
**Goal**: `core/` is the source of the generic hooks, and the plugin keeps identical copies at today's paths.
**Implementation Logic**:
1. `git mv` the generic Python modules (per `core/README.md`) to `core/python/`, and `plugins/murmuration/rust/` to `core/rust/`. `lab_init.py`, `lab_status.py`, agents and skills stay in the plugin.
2. `scripts/vendor_core.py`: for each `plugins/*/profile.json`, copy `core/rust` → `plugins/<name>/rust`, `core/python/*` → `plugins/<name>/scripts/`, `core/skills/*` → `plugins/<name>/skills/`; write `plugins/<name>/.core-manifest.json` (path → sha256) so `--check` can tell a vendored file from a plugin-specific one and catch drift. Never overwrite a plugin-specific file; refuse if a name collides.
3. Run it. The plugin's files are byte-identical to before, so `build_manifest.py sources-hash` is unchanged and no rebuild is needed.
**Deliverables**: `core/python/` (moved modules), `core/rust/` (moved crate), `scripts/vendor_core.py` (`vendor`, `check`, `MANIFEST_NAME`), `plugins/murmuration/.core-manifest.json`
**Consistency Checks**: `python3 -I scripts/vendor_core.py --check && python3 -I scripts/golden_hooks.py --check && python3 -I plugins/murmuration/scripts/build_manifest.py sources-hash` (expected: PASS)
**Commit**: `refactor(core): move the generic hooks into core and vendor them back`

## Step 3: Drive the Python hooks from the profile
**Goal**: No research-specific value is hard-coded in the core Python hooks.
**Implementation Logic**:
1. `budget.py`: the agent prefix, the role budget and time defaults come from `load_profile`; the `murmuration:` checks become `profile["prefix"]`. `handback.py`: the report check runs for roles whose `handback_check` is `report`; the archive path stays as today for the research profile. `resume_brief.py`: dispatch on `profile["resume_brief"]` to a provider function; `research` is today's content.
2. The profile is found at `CLAUDE_PLUGIN_ROOT` (fallback: the script's parent directory, which is the plugin root in both the plugin and a vendored copy).
3. Re-vendor; goldens and selftests unchanged.
**Deliverables**: `core/python/budget.py` (profile-driven `role_of`, budget defaults), `core/python/handback.py` (`needs_report`), `core/python/resume_brief.py` (`PROVIDERS`, `research_brief`), vendored copies
**Consistency Checks**: `python3 -I scripts/vendor_core.py && python3 -I scripts/vendor_core.py --check && python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `refactor(core): drive the Python hooks from profile.json`

## Step 4: Drive the hook binary from the profile
**Goal**: The Rust binary reads the same profile and stays equal to the Python hooks.
**Implementation Logic**:
1. `budget.rs`/`handback.rs` read `profile.json` from `CLAUDE_PLUGIN_ROOT` with the crate's own `json.rs` (no new dependencies). `tables.rs` and `gen_tables.py` go away or are generated from the profile; prefer reading at run time, since a software plugin ships the same binary with another profile.
2. A missing or unreadable profile makes the binary behave as today's research defaults and log once, never crash a hook.
3. Re-vendor. The Rust sources change, so local `doubt()` will install the Python launcher until CI rebuilds; expected.
**Deliverables**: `core/rust/src/budget.rs`, `core/rust/src/handback.rs`, a `profile` module (`load_profile`), vendored copies
**Consistency Checks**: `CARGO_TARGET_DIR=$TMPDIR/mf-core cargo test --features testclock --manifest-path core/rust/Cargo.toml && python3 -I scripts/vendor_core.py --check && python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `refactor(core): drive the hook binary from profile.json`
