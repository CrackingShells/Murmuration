# Token records per request

**Goal**: Store each completed request of a budgeted agent once, with tokens, model, time and endpoint, in a file that outlives the transcript.
**Pre-conditions**:
- [ ] This roadmap is committed and valid
- [ ] Before step 3: the results of steps 1 and 2 are written below
**Success Gates**:
- ⬜ `[run]` `cargo test --manifest-path core/rust/Cargo.toml` passes with guard G1, which was seen failing on each injected bug
- ⬜ `[run]` `python3 -I scripts/golden_hooks.py --check` passes
- ⬜ `[static]` Every budgeted agent, short or still running, can be found from the store; record rows hold no USD
- ⬜ `[static]` Attacked before the merge by an agent that did not write it
**References**: [R03 §3 decisions 1, 5, 6; §4 C1; §5](../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Find out why the last line is late
**Goal**: The design rests on a known cause instead of an inferred one.
**Implementation Logic**:
Probe. In a live session on 0.5.0, let an agent stop, and record at the moment of its stop hook whether the last request's line is in the transcript, and when it appears. The design assumes that the host writes the line after the stop hook has read the file. If the cause is another one, correct the design note before step 3.

Result 1: pending.
**Deliverables**: this file, the result above; design note §2 if it differs
**Consistency Checks**: `! grep -q '^Result 1: pending' __roadmap__/usage_metering_c1/token_records.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): note why the last request's line is late`

## Step 2: Time the 0.5.0 hook
**Goal**: The final comparison has a baseline and a method that can be repeated.
**Implementation Logic**:
Probe. Budget hook of the 0.5.0 release binary on a long real transcript, cold (no resume point) and resumed (a few new lines), at least 20 runs each, median and spread. A run counts as resumed only if a resume point was on disk before it. Write down the exact command and how the transcript is made or chosen, without its content.

Result 2: pending.
**Deliverables**: this file, table of times and method above
**Consistency Checks**: `! grep -q '^Result 2: pending' __roadmap__/usage_metering_c1/token_records.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): record the 0.5.0 hook times`

## Step 3: Isolate the runners, extend the parser
**Goal**: A request carries all that later pricing needs, and no check depends on the machine it runs on.
**Implementation Logic**:
- Golden and e2e runners pass neither the user's endpoint nor home configuration on (`child_env` already isolates the rest).
- `Req` keeps the request's first time. A line without a time takes that of the timed line before it; if there is none, the request has no time.
- The hook notes the endpoint's host name only: never a path, user part or key. Unset means the public endpoint, another cloud provider means unknown.
- The output estimate moves from `price.rs` to `transcript.rs`: it is counting.

Reuses `Req`, `scan_from`, its merge rule. Confirm (existing): USD and notes are unchanged, so the goldens pass unedited.
**Deliverables**: `core/rust/src/metering/transcript.rs` (`Req` with time), `scripts/golden_hooks.py` (`child_env`), `scripts/e2e_*.py`
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` and `cargo test --manifest-path core/rust/Cargo.toml` (expected: PASS)
**Commit**: `refactor(metering): keep time and endpoint of each request`

## Step 4: Write records and resume point in one step
**Goal**: Counts survive a deleted transcript and never disagree with the resume point.
**Implementation Logic**:
- One record file per agent at `.harness/usage/<session>/<agent>.jsonl`, append-only. `<session>` is always the file name of the main transcript. The file is created at the agent's first hook call; its first line holds session, agent, parent and transcript path, so that `usage` finds short agents (under `SCAN_MIN`) that are still running.
- The resume point sits beside it and is disposable. Rows hold tokens, time, endpoint and a model index. Cost columns and prices in `scan_sig` go; `SCAN_FORMAT` goes up.
- A read from the start replaces the record file only after it has succeeded. If the transcript is gone, the records stand. State the rule for a transcript that became shorter.
- At a stop, the open requests (`SCAN_KEEP`) reach the record file too.

Reuses `load_resume`, `save_resume`, `plain_open`, `crc32_from`. Guard G1, extending `a_transcript_read_in_pieces_…`: resumed and cold reads disagree, or a request is lost or doubled. Injected bugs: the write at stop is skipped; the record file is truncated before the cold read has succeeded. Golden snapshots contain every lab file, so changed scenarios are replaced under new names here.
**Deliverables**: `core/rust/src/metering/resume.rs`, `mod.rs`; extended test in the metering module; new scenarios in `scripts/golden_hooks.py`
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(metering): store the tokens of each request per agent`

## Step 5: Read the compaction log as a second source
**Goal**: Compaction calls count against the agent that caused them, once.
**Implementation Logic**:
- `<session>/subagents/model-calls/calls.jsonl.record`, from its own offset. A `sent` attachment names model and agent (`from.runs[].agentId`), a `came` attachment the request id and usage. An unanswered `sent` stays in the resume point; the offset does not wait for it. A call without an agent is the main thread's and is left out here.
- Probe first: field shapes on real local logs. Result noted here, code deleted.

Guard G1 also covers any growth order of the two files, and `sent` and `came` in different reads. Injected bug: the offset moves past an unanswered `sent` without keeping it.
**Deliverables**: `core/rust/src/metering/transcript.rs`, `resume.rs`; extended G1
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(metering): count compaction calls against the agent's budget`
