# CI: version lockstep and Windows self-tests

**Goal**: CI stamps the next release's version into every binary and refuses a release whose binaries carry another; the Windows row runs the script self-tests.
**Pre-conditions**:
- [ ] `version_stamp` and `budget_fixes` done (`--version`, `MURMURATION_EXE`)
**Success Gates**:
- ✅ [static] The workflow parses; every job that reads the version gets it from `changes`: parses (pyyaml); actionlint clean; shellcheck of every `run:` clean, and a planted SC2086 is caught (6bef5a2)
- ⬜ [run] The PR run is green on 5 targets and its `preview` prints 0.3.3 (in `push_release`)
- ⬜ [run] The push run: binaries print `murmuration 0.3.3`, `bin/manifest.json` has `"version": "0.3.3"`, `release` cuts v0.3.3 (in `push_release`)
- ✅ [static] Added Windows-row minutes stated from measured self-test times: 64 s on a local Windows machine, 51 s of it user_words (affede9)
**References**: findings F5; `guard-binaries.yml` jobs `changes`, `build`, `assemble`, `install_smoke`, `release`, `preview`

## Step 1: The next version, stamped and checked
**Goal**: Lockstep, at the cost of a rebuild only for a release whose changes skip the hashed sources.
**Implementation Logic**:
`changes` (already full history) installs commitizen and computes the next version with `cz bump --dry-run` (a PR: on the merge plus title and body, as `preview` did; `preview` reads the output); it is also gated when the manifest's `version` differs, on non-PR events. `build` exports `MURMURATION_VERSION`, checks its own binary's `--version` and adds a `version` file to its artefact; `assemble` requires three files and one version and passes `--version` to `build_manifest.py`; `install_smoke` checks `--version`; `release` fails closed between bump and push unless the manifest's version equals the new tag.
**Deliverables**: `.github/workflows/guard-binaries.yml` (jobs `changes`, `build`, `assemble`, `install_smoke`, `preview`, `release`)
**Consistency Checks**: `uvx --with pyyaml python -c "import sys,yaml; yaml.safe_load(open(sys.argv[1], encoding='utf-8'))" .github/workflows/guard-binaries.yml` (expected: PASS)
**Commit**: `ci(guard-binaries): stamp the next release's version into the binaries`

## Step 2: Script self-tests on Windows
**Goal**: CI sees what only Windows shows.
**Implementation Logic**:
After the replay, `install_smoke`'s Windows row runs `--selftest` for `user_words`, `lab_init`, `lab_status`, `budget` (with `MURMURATION_EXE` set to the assembled binary), `handback`, `resume_brief`, `build_manifest`. That row already puts a `python3` on PATH, which `budget`'s self-test calls by name; `build` has none. `install_binary` stays out (its stand-in is the POSIX launcher).
**Deliverables**: `.github/workflows/guard-binaries.yml` (job `install_smoke`, step "The script self-tests pass (Windows)")
**Consistency Checks**: `grep -c -- "--selftest" .github/workflows/guard-binaries.yml` (expected: PASS)
**Commit**: `ci(guard-binaries): run the script self-tests on Windows`
