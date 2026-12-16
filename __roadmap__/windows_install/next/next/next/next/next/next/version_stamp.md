# Version stamped into the binary

**Goal**: `murmuration --version` prints the release it ships in, and the manifest records it.
**Pre-conditions**:
- [x] A3 approved (Eliott, 2026-12-15: lockstep)
**Success Gates**:
- ✅ [run] Built with `MURMURATION_VERSION=0.3.3`, `murmuration.exe --version` prints `murmuration 0.3.3`; built without it, `murmuration (unreleased build)`: both checked (47bd6f4)
- ✅ [run] `build_manifest.py --version 0.3.3` writes `"version": "0.3.3"`; `manifest_matches.py --version` fails on a mismatch; `build_manifest.py --selftest` passes: PASS (47bd6f4)
**References**: findings F5; `.cz.toml` (the bump rewrites only `plugin.json`)

## Step 1: Stamp and record the version
**Goal**: The version comes from the build environment, not from `Cargo.toml`, so CI can stamp the version the release will cut.
**Implementation Logic**:
`main.rs` prints `option_env!("MURMURATION_VERSION")`, else `(unreleased build)`: no run-time cost, no new hashed file. `build_manifest.py` gains `--version V` (key `version`, format stays 2; `install_binary.py` ignores it) and LF for its manifest write; `manifest_matches.py` gains `--version V`.
**Deliverables**: `plugins/murmuration/rust/src/main.rs` (`main`), `plugins/murmuration/scripts/build_manifest.py` (`build`, `write_manifest`, `main`, `selftest`), `.github/scripts/manifest_matches.py` (`main`)
**Consistency Checks**: `python3 -I plugins/murmuration/scripts/build_manifest.py --selftest` (expected: PASS)
**Commit**: `fix(murmuration): --version prints the release it ships in`
