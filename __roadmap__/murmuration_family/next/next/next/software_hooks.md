# Software hooks

**Goal**: The software plugin enforces its rules at events: an agent registry, a git guard against the M4 accident commands, a leaf-report check at hand-back, and a resume brief built from the roadmap.
**Pre-conditions**:
- [ ] software_scaffold and mcp_server merged
**Success Gates**:
- ⬜ [run] Through a real PreToolUse payload the git guard denies `git checkout -- <path>`, `git restore` and `git stash` over uncommitted changes, `git rebase -x` without `env -u GIT_DIR -u GIT_WORK_TREE`, `git config` writes (not reads), and `git push` from a subagent; it allows the safe form of each and every other git command
- ⬜ [run] Spelling variants are denied too (`git -C dir checkout -- x`, `cd x && git restore .`, an absolute git path, `GIT_DIR=… git rebase -x`, `git -c a=b config k v`, extra quoting and spaces); a selftest table lists each form with its verdict
- ⬜ [run] SubagentStart appends `{id, name, role, leaf, ts}` to `__statera__/agents.jsonl`; the `registry_list` MCP tool returns it
- ⬜ [run] A `murmuration-software:implementer` hand-back without its leaf report is blocked once with a notice, then allowed; other roles are untouched
- ⬜ [run] On resume or compact, the brief lists roadmap status, open reviews and the registry, bounded in length
- ⬜ [run] Each new binary subcommand equals its Python fallback on the selftest payloads
- ⬜ [review] An adversarial verifier tries to get a denied command past the guard and fails
**References**: [R01 §4.4, D2](../../../../../__reports__/murmuration_family/00-architecture_v0.md); the campaign README Gotchas — the M4 git rules; the existing budget and hand-back hooks (find with colgrep) — the binary-plus-fallback pattern

## Step 1: Git guard
**Goal**: The M4 accident commands are denied at PreToolUse, whatever their spelling.
**Implementation Logic**:
1. Split the Bash command into simple commands (`;`, `&&`, `||`, `|`, newlines; quotes respected); find each git invocation after env assignments and path prefixes; skip global options (`-C`, `-c`, `--git-dir`, …) to reach the subcommand.
2. Deny rules as in the gates. Uncommitted changes are checked with `git status --porcelain` in the target directory; if that cannot be checked, deny and say why.
3. Subagent detection from the payload's agent fields. A deny names the rule and the safe form.
**Deliverables**: `core/python/git_guard.py` (`parse_commands`, `verdict`, `selftest`), `core/rust/src/git_guard.rs`, the subcommand in `main.rs`, the `hooks/hooks.json` row
**Consistency Checks**: `python3 -I core/python/git_guard.py --selftest && CARGO_TARGET_DIR=$TMPDIR/mf-hooks cargo test --manifest-path core/rust/Cargo.toml git_guard` (expected: PASS)
**Commit**: `feat(software): git guard against the M4 accident commands`

## Step 2: Registry and leaf-report check
**Goal**: Every agent is recorded, and an implementer cannot hand back without its report.
**Implementation Logic**:
1. SubagentStart appends the registry line; the leaf comes from the brief's `leaf:` line when present.
2. SubagentStop: for roles whose `handback_check` is `leaf_report`, look for the report the brief named; block once (as the research explorer check does), then allow.
3. The `registry_list` tool module.
**Deliverables**: `core/python/registry.py`, `core/rust/src/registry.rs`, `core/python/handback.py` (`leaf_report` check), `core/python/mcp_tools/registry_list.py`, hooks rows
**Consistency Checks**: `python3 -I core/python/registry.py --selftest && python3 -I core/python/handback.py --selftest && python3 -I core/python/mcp_server.py --selftest` (expected: PASS)
**Commit**: `feat(software): agent registry and leaf-report check at hand-back`

## Step 3: Roadmap resume brief
**Goal**: A resumed or compacted lead gets roadmap state without reading files.
**Implementation Logic**:
1. Provider `software` in `resume_brief.PROVIDERS`: the vendored `dirtree-rdm` status of each campaign under `__roadmap__/`, in-progress leaves, open reviews (registry reviewers without a verdict) and the registry tail.
2. Output capped in lines; a missing tool degrades to a one-line note.
**Deliverables**: `core/python/resume_brief.py` (`software_brief`), selftest
**Consistency Checks**: `python3 -I core/python/resume_brief.py --selftest && python3 -I scripts/vendor_core.py --check` (expected: PASS)
**Commit**: `feat(software): resume brief from the roadmap and the registry`
