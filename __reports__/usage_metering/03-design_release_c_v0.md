# Release C: design and module map, v0

Date: 2026-12-31. Code read at `cfac02e` (0.5.0). For the two sessions that build release C, their implementers and their reviewers. The brief is [architecture v1](00-architecture_v1.md), section 10.C; this note says how it lands in the code that exists.

**You are not alone. Others build on what you leave: the next implementer, the reviewers, release D and Eliott. Look for what exists before you write anything. Prefer changing or deleting code to adding it. If an attempt fails, remove it completely before you try another.**

If this map is wrong somewhere, report it with the evidence. Do not work around it.

## 1. Two releases

| | C1, expected 0.6.0 | C2, expected 0.7.0, starts from the released C1 |
|:--|:--|:--|
| Content | Token records, compaction calls, dated prices, budgets on tokens, update inside a session, `murmuration usage`, status and ledger | Final session totals, `/lab-status`, global `policy.json`, CI boundary check |
| Until then | `/lab-status` keeps its own reader and price table, and `lab_status.py --selftest` keeps comparing the two tables | |

Status and the ledger move together with the prices: `ledger.actuals` skips a missing `used`, so an unknown price would read as USD 0 there.

## 2. What the host's files hold

Measured read-only on local sessions, Claude Code 2.1.345 to 2.1.358.

| Question | Answer |
|:--|:--|
| Compaction log | `<session>/subagents/model-calls/calls.jsonl.record`. A call is a `sent` attachment (model, and in `from.runs[].agentId` the agent) and a `came` attachment (`requestId`, `usage` with the 5-minute / 1-hour split). 598 calls, 569 with usage, 29 unanswered |
| Since which version? | 2.1.345. Of about 460 local transcripts with a compaction up to 2.1.337, one session has the log; from 2.1.345 on, 182 of 191 do. A live nested agent under 2.1.316 compacted four times without any. Older hosts are supported, and their compaction calls stay uncounted |
| Whose call is it? | 250 name their agent, 348 name none and are the main thread's; all agree with the transcripts. The line's own `agentId` is `model-calls`, the log itself |
| Counted twice? | No: none of the 598 request ids is in a transcript |
| Size | Median 20 KB, largest 1.2 MB. It also holds large `user` lines, which are not needed |
| Requests per agent | At most 982 in the five largest transcripts |
| Request times | In 410 transcripts, all 19,866 requests have a time and none is out of order. For all 282 coordinator messages, "requests before it" is the same by time and by position |
| Late last request | 79 of 469 end records miss exactly one request, 74 of them the final `SubagentHandback` call: all under 2.1.321 and 2.1.325, none of 365 under 2.1.355 and 2.1.358. Confirmed live on 2.1.316: the host writes a line about 110 ms after its time stamp and does not wait for the stop hook, which reads first (9 of 9 text endings, 3 of 8 hand-backs). The reader drops nothing. 2.1.358 lost none of 9. Details in the C1 leaf `token_records`, step 1 |
| Live count against final totals | 1.8% of USD missing over 134 sessions (28 December: 1.6%), median session 0.6%. Measured with recorded output counts only, on 2.1.347 and later, compaction log included. The rule of 0.6.0 (the larger of the recorded count and characters / 1.3) gave 5.7% too much there; C2 keeps it for unfinished replies only and charges a finished one its recorded count (Eliott, 2027-01-01). A live figure is no lower bound; the table is in the C2 leaf `final_totals`, Result 4. Four sessions whose total starts over an hour before their transcript are left out, as settled: they cannot be covered, and get no special code |

## 3. Decisions

1. **A stored request keeps its tokens, its model and its time. Cost is computed row by row on each call.** `load_resume` already reads every row on every call, and there are under 1,000. So the subtotals per model, speed and prompt-size band of architecture 5.3 are not built: they would have to be split again by price date.
2. **The baseline is a point in the transcript, not an amount.** The state keeps how many requests preceded the start, and when it was. Raises already work this way (`Picked.n`). Compaction calls have no position in the transcript, so they compare by time. Both ends of the subtraction then always use the same prices (architecture 5.6, invariant 4).
3. **A ledger run is a time window.** The runs that began at or after `since` are all of an agent's work from the first of them on. One start time per agent is enough; the binary does not need to know about runs.
4. **Prices have a start date.** A `prices.json` row may carry `from`. A request takes the newest row whose `from` is not after its time. A row without `from` applies where no dated row does. No row that applies means an unknown cost. Costs are always recomputed, except in closed ledger records, which keep their USD and gain tokens and the price source.
   The file format, with every optional key:

   ```json
   {"prices": [
     {"endpoint": "gateway.example.org", "model": "claude-sonnet-5-5",
      "input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_write_5m": 3.75, "cache_write_1h": 6.0,
      "above": {"tokens": 200000, "input": 6.0, "output": 22.5, "cache_read": 0.6, "cache_write_5m": 7.5, "cache_write_1h": 12.0},
      "from": "2027-01-01", "source": "gateway price list", "date": "2026-12-31"}
   ]}
   ```

   `endpoint` and `model` are required. A rate that is left out is unknown: a request that used such tokens has an unknown cost, and `above` gives all its own rates (prompt size = input + cache read + cache write). A fast request costs twice the row's price. A row with an unknown key or a bad value is skipped, so that a mistyped `from` cannot make a dated price an undated one. The nearest file that has a row that applies decides (local, global, shipped), so a file that only holds a later dated row leaves earlier requests to the next one. Within a file, a row for the host comes before a `*` row, and a row for the exact model name before one for the name without its date suffix.

5. **An end record is provisional.** The hook does not wait. `murmuration usage` reads the new end of the transcript when status or the ledger asks.
6. **Two files per agent, written by the same step.** The record file is durable and append-only; the resume point is disposable. When the transcript must be read from its start, the record file is replaced only after that read has succeeded. If the transcript is gone, the records stand, with the open requests and compaction calls of the resume point; without a resume point that fits them, the cost of an agent that did not stop is unknown.

## 4. Module map

One parser, one price function, one place in Python that calls the binary. A second one is a defect, even if it works.

### C1

| Part | Reuse | Change | Delete |
|:--|:--|:--|:--|
| `metering/transcript.rs` | `Req` (holds every count), `scan_from` and its merge rule, `requests` | Keep each request's first time; read the compaction log as a second source from its own offset; the output estimate moves here from `price.rs`, because it is counting | `figures_of` calls while reading |
| `metering/resume.rs` | Safe opens, open-request window, checksums, atomic replacement | Rows hold tokens, time and a model index; raise `SCAN_FORMAT`; write the record file in the same step; store the transcript's path, so `usage` can find it | Cost columns; prices in `scan_sig` |
| `metering/price.rs` | The shipped table, `price_row`, `cache_write_5m` | `price(tokens, endpoint, time)` returns USD or unknown, with source and date; `LONG_HAIKU` becomes an ordinary `above` row; `prices.json`, local then global | The Opus 5.5 fallback |
| `budget.rs` | `St`, `parse_state`, `handle_locked`, `fields`, the notice schedule | State carries a version and the baseline of decision 2; notes show tokens and "cost unknown"; the USD limit applies to the priced part | USD baseline, except as the offset of a 0.5.0 state |
| `main.rs` | `print_usage`, `usage_json`, `parse_state`, `plain_open` | One query of a store with a start time, output format 2: which agents exist, their names, roles, leaves, limits, runs, tokens and cost; a read-only switch for status | Format 1, once nothing reads it |
| `ledger.py`, `mcp_tools/status.py`, `mcp_tools/ledger_close.py` | `build_manifest.host_binary` | One shared function calls the binary once per tool call; USD may be unknown; totals say what they leave out | `read_log`, `role_of`, `leaves_of`, `actuals` of the ledger; `read_states`, `read_log` of status |
| `install_binary.py` | `untried`, `put_binary` and its stamp, `--if-missing` | The next prompt also installs when the plugin ships a newer binary | nothing |

### C2

Updated on 2027-01-01 from the released 0.6.0 (`5beb988`). Section 8 gives the decisions behind it.

| Part | Reuse | Change | Delete |
|:--|:--|:--|:--|
| Endpoint of the main thread | The budget hook, which already runs on the main thread at `PostToolBatch`; `endpoint()`; the first line of a record file (`records::create`) | The hook notes the main thread's endpoint at the first tool batch of a session, and again when it changes | nothing |
| Final totals | The host's `cost-state` record; `load_sessions`' rule that a copied record belongs to the session it names | Moves to Rust, with architecture 5.6, invariant 5 | nothing |
| Main threads and other agents | `transcript.rs`, `resume.rs` and `records.rs` as they are; the once-per-request-id rule of `usage.rs` | `murmuration usage` answers for the sessions of some folders, read incrementally | nothing |
| `lab_status.py` | Its report layout; `git_worktrees` | Reads `murmuration usage` through `ledger.query_usage`, which gains the new question | `PRICES`, `LONG_HAIKU`, `message_usd`, `merge_usage`, `parse_transcript`, `Cache`, `read_transcript`, `load_sessions`, `agent_label`, `prices_match_the_hook`, `lab_roots`; `find_sessions` and `first_cwd` if Rust finds the sessions |
| `profile.py --selftest` | `compare_research` for roles and turns | It imports `lab_status.PRICES` to check `price_ratios`. That check moves to where the shipped table is, or goes if it names no future mistake | The import |
| Policy layer | `profile.merge_policy`, which takes several layers; `budget.lead_policy`; the home folder rule of `price.rs` | A global file below the local one; `policy_show` names the file behind each value | nothing |
| Module boundary | | `usage.rs` stops knowing the folder layout of the records; the plain file helpers of `resume.rs` (`plain_open`, `plain_file`, `replace`) move out of `metering/`, since they know nothing of usage | nothing |
| CI | `scripts/check_core_generic.py` (its scan, its exemption of tests); the `vendored` job | Fails when code outside `metering/` names a host usage file or a price | nothing |

## 5. Traps

- **Time of an untimed request.** The host always writes one, but recorded scenarios do not, and those are never rewritten. Such a request takes the time of the timed line before it and keeps its position.
- **A `sent` without its `came`.** The two can fall in different reads, and 29 calls were never answered. Keep the pending ones in the resume point; do not hold the offset back for them.
- **Resumed and cold reads must agree,** compaction calls included, whatever the order in which the two files grew.
- **Open requests at the end.** The last `SCAN_KEEP` requests stay open. When an agent stops they must reach the record file too, since the transcript may be deleted later.
- **Locks.** `murmuration usage` writes the same files as the hook, so it takes the same agent lock.
- **Endpoint.** The transcript does not name it. The hook notes the host name only, on each request and in the record file's first line from the agent's first call: never a path, a user part or a key. A query takes it from there, never from its own process, and writes nothing when the records name none. Unset in the environment means the public endpoint; another cloud provider means unknown. A request whose endpoint is unknown is priced only by a `*` row.
- **0.5.0 state.** `parse_state` accepts an exact list of keys. A state without a version keeps its limits, raises, timers and USD offset until the agent ends.
- **0.5.0 put back.** A 0.5.0 session that starts again restores its binary until the next prompt of a newer session, and 0.5.0 is silent about a state it cannot read (probed). So the new state has a file of its own and the old one stays: 0.5.0 then goes on from its own state, or from brief and transcript. The new state wins where both exist.
- **Agents that ended before the upgrade** have no records. Status and the ledger show the USD that `harness.jsonl` holds, marked as such, with tokens unknown.
- **Compaction calls from before the update.** 0.5.0 never counted them. The first call of the new binary reads the whole log, so an agent that has compacted would be charged for all of them at once and could be stopped (seen: 0 to 132 % without new work). For an agent with a 0.5.0 state, only calls after the update count.
- **Copied sessions.** A resumed or forked session can copy an agent's transcript into a second session folder, so the same request can stand in two record files (77 agent ids on one machine, none of them ours). Whoever sums a store counts each request id once over the whole store, not per session.
- **Limits accepted for C1,** because they need a host that rewrites files it only appends to, or two losses at once: a compaction log replaced by one of equal or greater length is read on from the old place; a transcript cut in the middle of a request lowers that request; with the log and the resume point both gone, the records keep the compaction calls but the budget no longer sees them.
- **Agents below `subagents/workflows/`** name their transcript only in `SubagentStop` (seen live on 2.1.358). At other events the hook derives a path that does not exist, so their spend is counted at the stop, and correctly, but no USD limit acts before. 0.5.0 does the same.
- **No price behind another endpoint.** 0.5.0 charged every endpoint at the public prices. From C1 on, an agent behind a gateway without a price file has an unknown cost, also one that 0.5.0 started: its USD limit stays in the state but nothing reaches it, and only the time limit stops the agent. This follows from "no fallback price" and belongs in the release notes.
- **An offset of 0.5.0 with a fallback price in it** hides later spend until the priced part exceeds it. Only an agent that was continued under 0.5.0 after using an unpriced model has one, and it goes when the agent ends.
- **Endpoint of a backlog.** Requests read for the first time get the endpoint of the process that reads them. This is right within a session. It can be wrong for the last request before an agent is continued under another endpoint, for an agent whose record file was deleted, and for the open requests when a cold read follows a change of endpoint.
- **`finite(None)`** in `ledger.py` turns a missing figure into nothing, and a sum then into 0. Every sum over costs needs an explicit "unknown" result.
- **No usable binary** (Alpine, for example): the tools say so and show no zero.
- **`core/python/cost_model/` is not touched.** It is hashed into `model_version`.
- **Public files say "an institute gateway",** without its name, address or models.

## 6. How it is checked

- **Speed.** Time the budget hook on a long transcript, cold and resumed, on 0.5.0 before any change, and again before the pull request. It runs after every tool call and may not get noticeably slower.
- **Size.** Each leaf reports lines added and removed, and what it deleted. A new helper names the existing ones that could not serve, and why.
- **Reviewers** are not the implementers. One attacks the counts and stored formats; one reads the whole branch for duplicates, leftovers of failed attempts, unused code and work repeated on each hook call.
- **Tests** are kept only if they name a future mistake and were seen failing on an injected bug. Other checks are run once and noted.

## 7. Differences from architecture v1

| Architecture | Here | Why |
|:--|:--|:--|
| 5.3: subtotals per model, speed and prompt-size band | Rows priced one by one | Few rows; prices now also depend on the date |
| 5.6, invariant 4: baseline stored in tokens | Baseline stored as a point in the transcript | Same guarantee, smaller state, and what raises already do |
| 5.1: `price(tokens, endpoint)` | Also takes the time | Dated prices |
| 11: ledger and status read usage as JSON and keep their own readers of the hook's log and state | The binary also works out agents, names and runs; the Python readers go | Eliott, 2026-12-31: later work removes the Python layers, so C1 moves to Rust what it touches and adds no Python logic. The hook writes these files, so it should read them too |

## 8. Decisions for C2

Measured read-only on the 900 latest local sessions, 2027-01-01: 673 have a final total and 227 have none. 230 have several final records, and the total never falls from one to the next. 17 files hold a final record copied from another session. In 10 sessions, requests follow the last final record. No final record names an endpoint.

1. **Endpoint of a main thread: recorded from C2 on, never guessed before.** The hook notes it at the first tool batch of a session, and again when it changes, in the store of the folder the session is in then; a query reads the notes of the stores of all its folders. An older session without a final total keeps an unknown endpoint, so it shows its tokens and an unknown cost, unless the user has a `*` row in `prices.json`. Today `/lab-status` prices those sessions at public prices. This visible change follows from "no fallback price" and belongs in the release notes.
2. **Which figure a session shows.**

   | Session | Tokens | USD |
   |:--|:--|:--|
   | Final, endpoint public or unknown | Final record | Claude Code's own figure, named as such |
   | Final, another endpoint on record | Final record | Live count at the prices of `prices.json`, else unknown. Claude Code's figure uses public prices there |
   | Final record with `hasUnknownModelCost` | Final record | As the row above: the host says that its figure is incomplete |
   | No final record, or one that does not stand for the session | Live count, marked `live` | Live count, or unknown |

   A final record stands only while it covers the transcript requests counted for its session: none of them is newer than the record, none of the session's requests is counted in another session (the record of a fork holds its parent's cost), and the record has at least their input, cache read and cache write tokens (a record can cover only a later run). A record above the transcript is normal and stands. Output is not compared, as a transcript may give only an estimate of it. A compaction call of the log enters none of the three: on the local data 13 sessions, 184 USD together by their final records, have one 5 s to 55 min after the record; whether their totals hold it is not known.

   Of sessions that share requests, the parent counts them: the one whose first prompt was queued first (a fork queues its own after all it copied), then the one with fewer records naming another session, then one with a final record.

   A final record counts for the session it names, whichever file holds it. No local record has `hasUnknownModelCost` set, so what the host writes there is not known.
3. **Final totals are never split among agents.** The agent table stays a live count, and the report says so.
4. **What the boundary check forbids outside `metering/`:** the compaction log, `cost-state`, the host's usage field names, a table of prices. **What it allows:** an agent's `.meta.json` and transcript where they are read for a name, a brief or a number of steps (`handback`, `hook.rs`, `calls_of`), and the `cwd`, `sessionId`, `agent-setting` and time of the first `queue-operation` of a transcript where they find, name and order a session (`usage/sessions.rs`), because that is not usage; prices a caller gives to the cost model; tests and recorded data. An exemption names the function, not the file.
5. **Policy order:** profile, global `policy`, global `plugins.<name>.policy`, local `policy`, local `plugins.<name>.policy`. A hook skips a broken file and goes on. A tool names the file and the error.

Traps:

- **Self-tests and a developer's own files.** Once a global `policy.json` counts, a test that leaves the real home folder in place can fail on one machine only. `HOME` and `USERPROFILE` point to an empty folder in every such test, as in the recorded scenarios.
- **`main` is not an agent.** A record file named `main.jsonl` in a store would be listed by `murmuration usage --store` as an agent, and `status` and the ledger would then count the lead's own session. Their figures must not change.
- **`kept_requests` expects a transcript below `subagents/`.** A main thread's is not there.
- **Several stores.** A session that ran in another worktree has its records in that worktree's store, and a removed worktree takes them with it. What is then missing is unknown, not zero.
- **No lab.** `--spend` also works in a folder without a store. Nothing is written there.
- **First run.** The first `/lab-status` after the update reads every transcript of the project once. Measure it, and the later runs, against 0.6.0.
- **The speed of the hook** counts for the endpoint note too: it runs after every tool batch.
