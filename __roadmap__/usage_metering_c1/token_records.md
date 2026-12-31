# Token records per request

**Goal**: Store each completed request of a budgeted agent once, with tokens, model, time and endpoint, in a file that outlives the transcript.
**Pre-conditions**:
- [x] This roadmap is committed and valid
- [x] Before step 3: the results of steps 1 and 2 are written below
**Success Gates**:
- ✅ `[run]` `cargo test --manifest-path core/rust/Cargo.toml` passes with guard G1, which was seen failing on each injected bug
- ✅ `[run]` `python3 -I scripts/golden_hooks.py --check` passes
- ✅ `[static]` Every budgeted agent, short or still running, can be found from the store; record rows hold no USD
- ✅ `[static]` Attacked before the merge by an agent that did not write it
**References**: [R03 §3 decisions 1, 5, 6; §4 C1; §5](../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Find out why the last line is late
**Goal**: The design rests on a known cause instead of an inferred one.
**Implementation Logic**:
Probe. In a live session on 0.5.0, let an agent stop, and record at the moment of its stop hook whether the last request's line is in the transcript, and when it appears. The design assumes that the host writes the line after the stop hook has read the file. If the cause is another one, correct the design note before step 3.

Result 1: the design's cause holds on 2.1.316, and newer hosts do not show the loss. The host writes transcript lines after they are created, without waiting for the hooks; the stop hook reads before the last line is on disk.

- Live, `claude -p` 2.1.316, the 0.5.0 plugin and a second hook watching the file: agents ending in text lost their last request at 9 of 9 stops with an end record (6 foreground on defaults, 3 with `CLAUDE_CODE_EAGER_FLUSH=1`); hand-backs under the auto permission mode lost it at 3 of 8 (one background, two foreground).
- A text line reached the file 57 to 69 ms after the watching hook started, also while that hook held the host for 3 s. From its own time stamp a line took 106 to 135 ms in 20 of 28 cases, 373 to 1,749 ms in the others. A hand-back is lost when the tool call and the hooks before the stop take less than that.
- The hand-back need not complete first: with its `PreToolUse` hook held for 3 s, the line appeared during the hold, and none of those 3 stops lost it.
- The reader drops nothing: no partial line was seen, and 27 of 29 end records count the requests in the file as the watcher saw it; in the other 2 the line arrived between the two reads.
- 2.1.358 `claude -p`: 0 of 9 stops lost it (6 text, 3 hand-back).
- Local records, read only: the 469 end records and 79 misses of the design are reproduced. All 79 are from 2.1.321 and 2.1.325 (104 records); none of the 365 from 2.1.355 and 2.1.358.
- Not settled: on 2.1.321 and 2.1.325 the missing hand-back line was stamped 0.7 to 3.2 s before the end record, longer than the delay above, and the stop hook ran before the tool result was stamped. That the host wrote the line only then is inferred; those versions are not installed.
**Deliverables**: this file, the result above; design note §2 if it differs
**Consistency Checks**: `! grep -q '^Result 1: pending' __roadmap__/usage_metering_c1/token_records.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): note why the last request's line is late`

## Step 2: Time the 0.5.0 hook
**Goal**: The final comparison has a baseline and a method that can be repeated.
**Implementation Logic**:
Probe. Budget hook of the 0.5.0 release binary on a long real transcript, cold (no resume point) and resumed (a few new lines), at least 20 runs each, median and spread. A run counts as resumed only if a resume point was on disk before it. Write down the exact command and how the transcript is made or chosen, without its content.

Result 2: `budget` on `PostToolUse`, 0.5.0 release binary (`bin/aarch64-apple-darwin/murmuration`), 2026-12-31. Transcript: the largest subagent transcript then under `~/.claude/projects`, 18,912,958 bytes, 982 requests. 40 runs each after 5 warm-up rounds; Apple M3 Pro, 12 cores, load average (1 min) 5.6 to 5.8 from other work.

| ms | min | q1 | median | q3 | max |
|:--|--:|--:|--:|--:|--:|
| `--version` (process start) | 6.2 | 11.8 | 12.3 | 13.3 | 14.7 |
| cold | 93.0 | 94.5 | 95.6 | 97.7 | 119.7 |
| resumed | 12.1 | 14.7 | 15.9 | 17.0 | 22.7 |

Method:

- Command: the binary with the argument `budget`, the event on stdin, timed around the process. Environment: `PATH`, `HOME`, `CLAUDE_PLUGIN_ROOT` (a folder holding the plugin's `profile.json`), `CLAUDE_PROJECT_DIR` (the lab).
- Lab: `lab/__statera__/` and a copy of the transcript at `lab/session/subagents/agent-t1.jsonl`.
- Event: `{"hook_event_name": "PostToolUse", "session_id": "session", "cwd": "<lab>", "transcript_path": "<lab>/session.jsonl", "agent_transcript_path": "<the copy>", "agent_id": "t1", "agent_type": "murmuration-research:explorer", "permission_mode": "default", "tool_name": "Bash", "tool_input": {"command": "true"}, "tool_response": {"stdout": "", "stderr": ""}}`. The same without the three tool keys, as `SubagentStart`, is sent once first, so that spend counts from there and no note is printed.
- Each round runs `--version`, cold, then resumed. Cold: `t1.scan.json` and `t1.scan.bin` deleted before. Resumed: one synthetic request appended to the copy (an assistant line with `requestId` and `usage`, about 0.3 KB, and a tool result of 1 KB), and a marker put in the resume point's `skipped` list. A run counts only if the marker is still there afterwards (a read from the start drops it) and `off` equals the file size.
- Script and transcript copy, kept outside the repository for the final comparison: `/private/tmp/claude-501/s/124686892573/scratchpad/timing/`, run as `python3 -I time_hook.py <binary> 40`.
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

Result 3: `golden_hooks.py --check` passed with no scenario edited (0 differences) and `cargo test` passed (16 tests), so USD and notes are unchanged. On the release build, a transcript with untimed lines gave each request its own time or that of the timed line before it. `ANTHROPIC_BASE_URL` with a user part, port, path and query left the host name alone; an IPv6 address gave its host; a URL without a scheme (after the attack below), a `/` inside a password, an empty host, a space, and Bedrock or Vertex switched on gave no endpoint; nothing set gave `api.anthropic.com`. The provider switches read are those Claude Code 2.1.316 names: Bedrock, Vertex, Foundry, Mantle, Claude on AWS and on Google Cloud; its gateway switch gives no endpoint when no base URL is set.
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
Result 4: in `.harness/usage/<session>/`, `<agent>.jsonl` holds the records (`metering/records.rs`), `<agent>.resume` and `<agent>.rows` the resume point. G1 passes and was seen failing: with the write at stop skipped (`stop: "q196" is not recorded`), with the record file emptied before the cold read (the requests of the old file are gone), and with the length check below removed (`a line twice`).

- Crash between the two writes: records are written first, and the resume point notes the record file's length. A length that differs means a cold read, merged into the file by request id.
- Shorter or replaced transcript: the read starts again; every recorded request stays, those still present are written as the transcript now gives them, at the endpoint first noted. Budgets still show what the transcript now holds.
- A request that changes after a stop gets a second line; the last one counts.
- Lock: both files are written under the agent's existing lock.
- Every agent keeps the two files now, so `SCAN_MIN` is gone. `<agent>.scan.*` files of 0.5.0 are left where they are and not read.
- The first line names the parent from the transcript's `.meta.json` (`parentAgentId`, or the main thread at `spawnDepth` 1) and holds `null` without it; the hook event names none. Rows repeat neither host, session nor agent.
- Golden snapshots leave `usage/` out, so no recorded scenario changed; `token_records` and `token_records_running` are new and pin the record files.

**Deliverables**: `core/rust/src/metering/resume.rs`, `mod.rs`; extended test in the metering module; new scenarios in `scripts/golden_hooks.py`
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(metering): store the tokens of each request per agent`

## Step 5: Read the compaction log as a second source
**Goal**: Compaction calls count against the agent that caused them, once.
**Implementation Logic**:
- `<session>/subagents/model-calls/calls.jsonl.record`, from its own offset. A `sent` attachment names model and agent (`from.runs[].agentId`), a `came` attachment the request id and usage. An unanswered `sent` stays in the resume point; the offset does not wait for it. A call without an agent is the main thread's and is left out here.
- Probe first: field shapes on real local logs. Result noted here, code deleted.

Guard G1 also covers any growth order of the two files, and `sent` and `came` in different reads. Injected bug: the offset moves past an unanswered `sent` without keeping it.
Result 5: probe of 86 local logs (617 calls). Every line is stamped `agentId: model-calls`. A `sent` attachment (source `compact`) has `model` and two `from.runs`: the compaction prompt's (`model-calls`) and the conversation's, with an `agentId` for a subagent (257) and without for the main thread (360). The `came` attachment is not the `sent` line's child: a `user` line stands between them in 616 of 617, so they are paired along `parentUuid`; 18 times two calls were open at once. 587 answers have `requestId` and `usage`, the other 30 none. None of their request ids is in a transcript. G1 passes and was seen failing with the open calls dropped at the end of a read (resumed and cold reads differ at `a log line`). Only calls of source `compact` are counted. A missing log leaves what was read, a shorter one is read from its start; calls already read stay and still count. `token_records_compaction` pins the spend and the records.

Attack after step 5 (500 random growth and lone-CR orders, 120 crash sequences, 70 parallel hooks, 500 local transcripts): no wrong count. Fixed afterwards: a shorter compaction log dropped the calls already read, so spend fell (now in G1, seen failing with them dropped); the resume point held the text of the open requests (now a hash per block and the character count); the agent's files were readable by others (now 0600 on unix); a base URL without a scheme was stored as a host; a call naming several agents now counts for the last one only.

Hook times after the fixes, method of step 2 with 40 runs per pass, 0.5.0 and new in turn, three passes under load 7 to 11: in the quietest pair (pass 3) resumed 7.6 and 8.4 ms, cold 93.4 and 104.9 ms (medians). Cold is about 12 % slower, within the gate. In pass 1 the cold medians were 94.6 and 118.0 ms, the new one with a wide spread (103 to 330 ms); in pass 2 the old one was the noisy one (122.1 and 108.1 ms).

**Deliverables**: `core/rust/src/metering/transcript.rs`, `resume.rs`; extended G1
**Consistency Checks**: `cargo test --manifest-path core/rust/Cargo.toml` and `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `feat(metering): count compaction calls against the agent's budget`
