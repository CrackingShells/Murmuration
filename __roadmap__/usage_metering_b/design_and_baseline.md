# Design and baseline

**Goal**: Fix the shape of the release before anyone implements, and record what "same behaviour" is measured against.
**Pre-conditions**:
- [x] The plan is approved by Eliott (2026-12-30)
**Success Gates**:
- ✅ The probe is answered on macOS, Linux and Windows
- ✅ Baseline recorded: tests, scenarios, self-tests, time per check, binary size
- ✅ Interface, reuse list, delegated cases and test inventory are written below
**References**: [R01 §6, §10.B](../../__reports__/usage_metering/00-architecture_v1.md) — Rust only, the brief

## Step 1: Fix the design
**Goal**: Implementers fill in a shape instead of choosing one.
**Implementation Logic**:
Metering, `core/rust/src/metering/`: it moves out of `budget.rs` and knows nothing of budgets, ledgers or hand-backs. It cannot silence the hook: what it cannot read, it skips and reports. Three entry points, everything else private:

| Entry point | Gives | Used by |
|:--|:--|:--|
| `agent_usage(store folder, agent id, transcript, pick)` | `Usage`, or nothing when the transcript cannot be opened. Reads only new bytes; the caller holds the agent's lock | the budget hook |
| `transcript_usage(transcript)` | Totals per model for a whole file. Same reader, no resume point | `murmuration usage` |
| `context_size(transcript)` | Tokens in the main thread's context | the hand-off notice |

`Usage` holds the brief, USD, recorded USD, requests, requests without a price, the picked messages and the kinds of value skipped. `pick` is a function on the text of a coordinator message; each picked message carries its text, its time (absent when unreadable) and the USD before it. `budget.rs` picks messages with a budget or time line and interprets them. Price table and formula stay private: nothing outside needs them in this release.

Suggested files: `mod.rs` (entry points), `price.rs`, `transcript.rs`, `resume.rs`. The resume file stores picked messages instead of parsed raises, so its format number goes up to 3; older files are ignored and rebuilt. It also stores the kinds skipped so far, so that a later read still reports them. The agent state keeps its exact format.

Reuse, do not rewrite: JSON in `json.rs`; text, digits, paths in `text.rs`; time, rounding, logging, lab and store folders in `hook.rs`; the profile in `profile.rs`. In Python, the readers of `handback.py` and the names in `build_manifest.py` and `install_binary.py` (`TARGETS`). This is a move: functions keep their body unless a row below changes it.

Delegated cases: the budget code gets an error type without a delegate variant, so the compiler finds every case. `handback`, `registry` and `git_guard` keep their Python fallback, so helpers shared through `hook.rs` must serve both. One exception: `handback` no longer delegates an agent type with non-ASCII letters; the review found the same names and files on all cased letters.

| Unreadable value | Result |
|:--|:--|
| Budget or time figure in a brief | Line ignored, role default applies |
| Raise with an unreadable figure | Raise ignored |
| Raise with an unreadable time | As a raise without a time |
| Token count | That field counts as 0, the rest of the request counts |
| Content, or one content block | Adds nothing to the output estimate |
| Model name | Unknown model, today's fallback price |
| Request id | As a missing id |
| Whole line (also nested deeper than the JSON parser accepts, about 10,000 levels) | Skipped, as a line that is not JSON. Only lines the reader has to parse are reported |
| Tool input nested deeper than 40 levels | Counted like any other; the old limit is gone |
| Saved agent state, also an object without exactly the keys and types every release since 0.2.0 has written | File left as it is, hook silent, no limit reset. 0.4.5 went on through Python for such an object; only an edit by hand makes one |
| Pending dispatch record | Skipped, expires as usual. Logged at each start that meets it, so it can repeat |
| Event field | Counts as absent; without agent id, agent type or tool input the hook stays silent and logs nothing |
| Panic or no thread | No answer, exit 0; Rust's panic message stays on stderr, where it helps to find the cause |

Where it is logged: kinds skipped in a transcript: a `skipped` list on the agent's `end` record, left out when empty. It needs no extra write per call and no change to the agent state. The other rows: an `unreadable` record naming the value, written only by the dispatch, start and stop events, which happen once per run. This replaces the plan's "once per agent and kind", which would have needed a marker file or a new state key.

`murmuration usage --transcript <file>` prints JSON: format version, per model the requests, tokens by type and USD as the hook charges it, and the number of requests without a price. Exit 2 on wrong arguments, 1 with a message when the file cannot be read. Provisional: release C changes the arguments, so `CONTRIBUTING.md` does not list it as a contract.

Installer: installed name `murmuration-hooks.exe`, stamp `murmuration-hooks.exe.verified`. The old `murmuration.exe` is never touched. Names in `bin/<target>/` do not change. The self-test compares the binary with fixed expected results. Without a usable binary: on macOS and Linux the launcher ends `budget` with exit 0 after reading its input and runs the other hooks in Python; on Windows there is no file, as today.
**Deliverables**: this file
**Consistency Checks**: `test -f __roadmap__/usage_metering_b/design_and_baseline.md` (expected: PASS)
**Commit**: `rdm(usage_metering_b): plan release B`

## Step 2: Answer the probe and record the baseline
**Goal**: Know what works before the first edit.
**Implementation Logic**:
Probe, can Python run the binary shipped in the plugin? Yes, with a temporary tool in `mcp_server.py` and a temporary flag in `lab_status.py`, both on scratch copies of 0.4.5. Nothing of it is kept.

| System | From the MCP server | From `lab_status.py` |
|:--|:--|:--|
| macOS arm64 | 0.4.5, 0.36 s first run | 0.4.5 |
| Windows x86-64 | 0.4.5, 0.09 s | 0.4.5 |
| Linux arm64, Debian 12 container | 0.4.5, 0.01 s | 0.4.5 |
| Linux arm64, Alpine container | Does not start: no glibc loader | Does not start |

Baseline on `bfe3364`:

| Check | Result |
|:--|:--|
| Rust tests | 17 pass |
| Recorded scenarios | 0 differences |
| Vendoring check | 0 problems |
| Script self-tests | All pass (`budget.py` and `install_binary.py` only from a vendored plugin) |
| Budget check on an 18.9 MB transcript, macOS arm64, median | 113 ms for the first full read, 12.5 ms afterwards |
| Same on a 0.7 MB transcript | 13.9 ms and 11.3 ms |
| Same with an empty transcript, which is mostly process start | 10.6 ms |
| Shipped binary, macOS arm64 | 636,720 bytes |
**Deliverables**: this file
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `rdm(usage_metering_b): plan release B`

## Step 3: Sort the tests
**Goal**: One list of every test this release touches, kept up to date by each leaf.
**Implementation Logic**:
Only guards stay: a behaviour someone relies on, checked where they can see it, seen failing on a plausible bug. Order for each behaviour: an existing test already covers it; re-aim or extend one; a new test takes the place of one that goes. A test with nothing to replace needs Eliott's agreement. Each leaf fills in the last column: the injected bug and the message it gave. That edit is a commit of its own (`rdm`), because a research commit may not touch `core/`.

| Behaviour | Test and decision | Leaf | Seen failing on |
|:--|:--|:--|:--|
| Spend is the same read at once, in pieces, or after a truncated, replaced, rewritten or damaged file | Rust `a_transcript_read_in_pieces...`: keep, move with the code, damaged-field rows cut to one per distinct failure | rust_hook | Kept requests dropped on resume: "a partial last line", 192 requests, not 200. Tail checksum ignored: "rewritten in place: read whole", 0 bytes read, not 15400 |
| A streamed request counts once; only the coordinator's own message raises a budget | Same test: extend with a quoted budget line in a tool result and one total worked out by hand | rust_hook | Output summed over records: (1, 0.010014), not (1, 0.010004). Any origin picked: 2 messages, not 1 |
| An unreadable value never stops an agent | Same test, "lines that do not parse": extend. Scenario `unreadable_values` replaces `malformed_stdin_budget` and includes its case (golden group `budget`) | rust_hook | A bad line ends the read: no usage (`unwrap` on `None`). Token skip not noted: `tokens` missing from `skipped`. Unreadable state read as none: `u2.json` rewritten in `unreadable_values`. Event fields not logged: its `harness.jsonl` differs |
| The start note names the lab with the system's path separator | Rust `start_note_joins...`: keep | rust_hook | Not rerun: unchanged by this leaf |
| The hand-off notice uses the last main-thread record | Rust `context_size_is...`: keep, move with the code; compare with the `handoff` scenarios, drop if they already fail on the same bug | rust_hook | Sidechain record counted: Some(101), not Some(12). Both kept: with the first record taken instead of the last, the `handoff` scenarios still pass and this test fails, Some(12), not Some(22) |
| An agent started from `hooks.json` gets its budget; parallel calls at the ceiling send one stop | `install_smoke`, dispatch step: continue to the ceiling with parallel calls; the visible stop replaces the look into the pending file | installer | State lock removed from a scratch build: `8 calls at the ceiling must give one stop and exit 0`, two to eight stops in five of five runs |
| Without a usable binary agents run, and the message says budgets are off | Installer self-test: refusal cases also run `budget` through the launcher. `install_smoke`: install row once more with a damaged binary | installer | `budget` line removed from the launcher: self-test `AssertionError: sources`; `install_smoke` `without a binary the budget row must say nothing and exit 0` |
| After an update and `/reload-plugins` inside a session, the next prompt installs the binary, and a refusal is told once | `install_smoke`: the UserPromptSubmit row on an emptied data folder, before the damaged binary. Installer self-test: assertions in the control and Windows cases | landing | `--if-missing` that never installs: `after an update inside a session the next prompt does not install the binary`. `untried()` ignored: `the user is told again at each prompt that budgets are off` |
| A binary with wrong results is not installed | Installer self-test `stale_new`: keep, new expected reason | installer | `hook_selftest` accepts every binary: `AssertionError: ('stale_new', 'binary', None)` |
| The hook and `/lab-status` give the same cost | `lab_status.py --selftest`: the two hand-written price checks are replaced by a comparison with `murmuration usage`, required in CI: one request per model of the price table, with all five kinds of token, so that no single price can drift, plus a long Haiku prompt and a fast request. Expires in release C | remove_python_hook | One price of one row, the long-prompt limit, the fast factor changed in `lab_status.py`: `/lab-status and the budget hook price differently`, three times |
| The defaults without a profile equal the shipped research profile | `profile.py` `research_profile_matches_budget_tables`: re-aim at `handback.RESEARCH_FALLBACK` | remove_python_hook | Author budget 4.0 in the fallback: `the profile drifted from handback.RESEARCH_FALLBACK`. `rho` 0.06: `price_ratios drifted from lab_status.PRICES`. Now also runs from the vendored copies, so in CI |
| The same defaults in Rust, the ones the budgets use | `profile.rs` `every_state_without_a_readable_profile_is_the_research_defaults`: extended to every value, against the shipped `profile.json` | last fit review | Author budget 4.0 only in `RESEARCH_ROLES`: the two lists differ |
| A hand-back is the same in Python and Rust on every profile state | `golden_hooks.py --check`: replays each state without its budget steps through both; nothing new is recorded | last fit review | Old prefix dropped from the Python fallback: `profile_states/profile_missing: binary and python differ` |
| Hooks and Python tools read the same profile | `profile.py --selftest`: its examples also read through `handback.hook_profile` | remove_python_hook | Budget and time swapped in the hooks' reader: `the hooks read another profile`. Duplicate keys accepted: `the hooks accept the profile` |
| Hand-back text survives unchanged | `handback.py --selftest`, verbatim case: extend its text with the missing kinds of character | remove_python_hook | Input read as Latin-1, and a control character dropped: `verbatim, forged header inside, written once`, twice |
| A request costs what its price says: dated model name, fast mode, long Haiku prompt, 1-hour cache writes, cache writes of unsaid duration (every budgeted agent) | Rust `a_transcript_read_in_pieces...`, the total worked out by hand: extend to one request per rule. Found by `review_counting`: only `budget.py --selftest` covered it | rust_hook | Fast factor 1.0: 0.7345045, not 0.7585045; on output only: 0.7545045. No long-Haiku arm, or a prompt length without the cache: 0.7341041. `p[4]` as `p[3]`: 0.6085045. Unsaid-duration writes dropped: 0.4835045. Date not stripped: (7, 1) requests and unpriced, not (7, 0) |
| A raise reaches a running agent as a queued message, and gives an agent already over its budget the whole amount (the coordinator) | Scenario `dispatch_raise`: add steps at its end while Python can still confirm them | rust_hook | `queued_command` not recognized, and `st.b + x` for `st.b.max(used_at) + x`: `dispatch_raise` and its renamed copy differ (`b1.json`) |
| An old dispatch record gives no other agent its budget | Same scenario | rust_hook | `PENDING_TTL` 6e12: `dispatch_raise` and its renamed copy differ (`b2.json`) |
| Everything else in `budget.py --selftest` | Remove: covered above, or Python-only | remove_python_hook | not needed |
| Recorded budget scenarios | Reviewed one by one: 24 of 59 stay. Each stays because it alone catches a bug, named in its comment in `golden_hooks.py`. `notes_ceiling_halt` now sends the hand-back before the other call at the ceiling, because no scenario noticed a blocked hand-back | land_and_close | About 60 bugs injected one at a time, on the old and the trimmed set: what the old set caught is still caught, by a scenario or by a unit test (`every_state_without_a_readable_profile...`, `context_size_is...`). Never caught by either: a budget for an agent type with an empty role, a duplicate key accepted in a policy file |
| A profile with damaged aliases is refused by both readers | `profile.py --selftest`, list of refused profiles: extended, in place of the scenarios `profile_bad_aliases` and `profile_bad_alias_item` | land_and_close | Aliases not checked to be a list, and an alias of any type accepted: `the hooks accept the profile`, twice |

Tautological, not carried over: the profile against `budget.DEFAULT` (read from the same profile); a list of expected `hooks.json` rows; a stand-in binary that replays the expected results; prices or texts written out twice; `_renamed` scenarios beyond one.
**Deliverables**: this file
**Consistency Checks**: `test -f __roadmap__/usage_metering_b/design_and_baseline.md` (expected: PASS)
**Commit**: `rdm(usage_metering_b): plan release B`
