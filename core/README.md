# core

The single source of what the Murmuration plugins share (architecture v0, `__reports__/murmuration_family/00-architecture_v0.md`).
Today it holds the profile contract:

- `profile.schema.json`: the shape of a plugin's `profile.json`, and of the project override `.murmuration/policy.json`.
- `python/profile.py`: `load_profile(plugin_root, project_root)` merges profile defaults, the override's top-level `policy`, then
  `plugins.<name>.policy`, and returns `(profile, overridden)`. Check: `python3 -I core/python/profile.py --selftest`.

## Generic and research-only parts of today's plugin

This is the work list for `core_extraction`. "Profile key" names what replaces each hard-coded research value; `(new)` marks a key
the schema does not carry yet. Every file below is under `plugins/murmuration/`.

| File | Generic part | Research-only part | Profile key that replaces it |
|:--|:--|:--|:--|
| `scripts/budget.py` (hook: SubagentStart, PreToolUse(Agent), PostToolBatch, PostToolUse, SubagentStop; Rust port `rust/src/budget.rs`) | state file, lock, transcript scan, USD and minutes fractions, notes at 50/75/87.5/93.75 %, raises, hard ceiling, dispatch records, price table, `Budget:`/`Time:` brief lines | `murmuration:` prefix checks (`role_of`, `dispatch`, `bind`); role tables `DEFAULT`, `TIME_DEFAULT`, `OTHER_ROLE`, `OTHER_TIME`; lab folder `__statera__` and `harness.jsonl` path; start note text naming `__instrumenta__` | `prefix`; `roles.<role>.budget_usd`, `roles.<role>.time_min`; `marker`; `(new)` fallback role budget and time; `(new)` instrumenta folder |
| `scripts/handback.py` (hook: SubagentStop, PreToolUse and PostToolUse on `SubagentHandback`; Rust port `rust/src/handback.rs`) | archive of each hand-back, log line writer, lab-root lookup, `Lazy` regex helper, denied-once marker | `EXPLORER = "murmuration:explorer"` report check; `__statera__/handbacks` store and `wave-NN-` file names | `roles.<role>.handback_check`, `prefix`; `marker`; `(new)` store folder and archive naming |
| `scripts/run_hook.py` | Python fallback runner (`-S -I`, bytecode cached, never fails an agent) | none | none |
| `scripts/install_binary.py` (hook: SessionStart) | binary selection, sha256 and manifest checks, install under `${CLAUDE_PLUGIN_DATA}/bin` | the in-lab self-test payloads use `murmuration:` agent types and `__statera__` | `prefix`, `marker` (self-test only) |
| `scripts/build_manifest.py` | target list, binary names, `bin/manifest.json` writer | plugin name in the binary name `murmuration.exe` | `name` |
| `scripts/check_text_io.py` | UTF-8 text I/O static check | none | none |
| `scripts/user_words.py` (hook: UserPromptSubmit) | verbatim prompt log, project-root lookup from the session's first `cwd` | writes only where `__statera__/` exists, to `__statera__/user_words.md` | `marker`; `(new)` user-words file |
| `scripts/resume_brief.py` (hook: SessionStart `resume\|compact`) | hook plumbing, never fails the session | the brief itself: current wave note `__statera__/wave-NN.md`, open puzzles from `__scrupuli__/` | `resume_brief` (provider id in core), `marker` |
| `scripts/lab_status.py` (skill `lab-status`) | price table (`PRICES`, checked equal to `budget.py`'s), spend report | claims, labels, puzzles, waves | `marker`; the price table moves to core |
| `scripts/lab_init.py` (skill `lab`) | project-root option | creates the five stores (`__statera__`, `__pondus__`, `__scrupuli__`, `__design__`, `__instrumenta__`) and the first question | `marker`; `(new)` folder layout per family |
| `hooks/hooks.json` | event rows and the Python/Rust command forms | none | none; `murmuration.exe` follows `name` |
| `rust/src/{main,hook,json,platform,text,tables}.rs` | hook entry points, JSON, platform, Python-compatible text rules | binary name | `name` |
| `rust/src/budget.rs`, `rust/src/handback.rs` | ports of the two scripts above, golden-equal to them | same as the scripts | same keys as the scripts |
| `agents/*.md`, `skills/research-loop`, `skills/lab` | none (role text is per plugin) | all of it: explorer, author, reproducer, proof-adversary, research-pi | `roles.<role>.model` mirrors the `model:` front matter; `worker.turn_limit` mirrors `maxTurns` |

Policy keys that today have no hard-coded counterpart in a hook (`lambda`, `restart_overhead_K`, `price_ratios`, `lead.continuity`,
`cost_model`) are read by the cost model and the lead hand-off, which come in later leaves.
