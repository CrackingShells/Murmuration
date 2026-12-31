# Release C1, stored tokens and dated prices: knowledge transfer, v0

Date: 2026-12-31. Contract: [design of release C](03-design_release_c_v0.md). For the sessions that do C2 and release D.

## Result

Every request of a budgeted agent is stored with its tokens, model, time and endpoint. A cost is computed when it is asked for, from prices with a start date. A request without a price shows its tokens and "cost unknown". Compaction calls count against the agent's budget. The branch is `feat/usage-metering-c1`; nothing is pushed.

| Check | Result |
|:--|:--|
| Live count, 6 agents, one nested with 4 compactions | Requests, input and cache tokens equal an independent count. USD 0.2 to 2.8 % higher per agent, because output is charged at the estimate where that is larger |
| Same count against Claude Code's total (2.1.358) | +0.5 % |
| Model without a price, live | Tokens and unknown cost in note, log, `usage`, `status` and ledger; the time limit still stops the agent |
| `claude plugin update` from 0.5.0 in a running session, macOS and Windows | Budgets and git guard stay on at each moment; the 0.5.0 agent keeps limits, raise and spend |
| Hook time, 0.5.0 and C1, median of 8 passes | Resumed 16.2 and 16.7 ms; cold 95.9 and 107.8 ms |
| Lines, without vendored copies | `core/rust` +2155 −493, `core/python` +271 −285, `scripts` +145 −22 |

The evidence is in the leaves of `__roadmap__/usage_metering_c1/`.

## Where the map was left

The design note is corrected in each case.

| Map | Built | Why |
|:--|:--|:--|
| Ledger and status keep their readers of the hook's log and state | `murmuration usage --store` works out agents, runs and names; six Python functions are gone | Later releases remove the Python layers |
| The store query sits in `main.rs` | It has a file of its own, `usage.rs`; the record file has `metering/records.rs` | `main.rs` only chooses the command |
| State keeps its file and gains a version | New state in `.harness/state/<agent>.json`; the 0.5.0 file is only read | A 0.5.0 session that starts again puts its binary back, and 0.5.0 is silent about a state it cannot read. Each version now goes on from its own file |
| The endpoint is on each request | Also in the record file's first line | A query before the first stored request would otherwise leave requests without a price for good |
| Transcript gone: the records stand | Only if the resume point fits or the agent stopped; else the cost is unknown | A part of the cost was shown as the whole |

## What C2 needs to know

- `core/python/ledger.py` `query_usage` is the only Python function that calls the binary for usage. `/lab-status` should use it.
- `lab_status.py` still has a parser and price table of its own. Its self-test compares them with the binary and goes when they do.
- Sums: a request id counts once over the whole store, since copied sessions repeat records. An unknown cost makes a sum unknown; the priced part and the tokens stand beside it.
- Main threads have no recorded endpoint. Compactions of the main thread are read but left out.
- Until CI has built the binaries, the committed ones do not know `--store`: `status` says "unavailable" and `ledger_close` refuses. Set `MURMURATION_EXE` to a local build.
- Two self-tests were added to `guard-binaries.yml`. They have not run in CI yet.

## What release D needs to know

- The layout of a record and the file helpers of `metering/resume.rs` are known outside `metering/`, and the state counts requests in the parser's order. A replacement library has to give both, or D narrows the interface first.
- A downloaded price file can use the `prices.json` format as it is: `from`, `source` and `date` are there.
- `murmuration usage` prints the source of each price used.

## Python that remains, and what blocks its removal

| Python | Blocked by |
|:--|:--|
| `install_binary.py`, `run_hook.py` | They run before a binary exists |
| `handback.py`, `git_guard.py`, `registry.py` | Hosts without a binary, and events the Rust side does not model |
| `resume_brief.py`, `user_words.py`, `report_check.py`, `record_guard.py` | Not ported |
| `mcp_server.py`, `mcp_tools/`, `ledger.py` | No MCP server in Rust; the cost model is Python |
| `profile.py`, `verdict.py`, `leaf.py` | Imported by the above |
| `lab_status.py` | C2 |
| `registry_list.py` | Nothing: the next candidate |

## Limits

- **Behind a gateway without a price file** an agent has no working USD limit after the update; only time stops it. 0.5.0 charged public prices there. This must be in the release notes.
- **Claude Code before 2.1.345** practically never logs compactions, so they stay uncounted there.
- **2.1.316 to 2.1.325** can write an agent's last request after the stop hook. `usage` adds it later, unless the transcript is deleted first.
- **After `/reload-plugins`** a running session keeps the MCP server of 0.5.0, whose `status` shows agents started under C1 without role and limits. A new session is right.
- **0.5.0 back in place:** an agent continued under 0.5.0 gets its whole budget again. The next prompt of a newer session repairs the binary.
- **A 0.5.0 session that shares a ledger** cannot read a close with an unknown cost, and closes that level again. The newer reader keeps the first close.
- **Agents below `subagents/workflows/`** are counted only at their stop, as in 0.5.0.
- **Windows:** a hook running at that instant blocks the replacement of the binary until the next prompt.

Rarer cases are in section 5 of the design note and in the leaves.

## Not verified

- CI, and the test suite on Windows and Linux.
- The interactive `/plugin` screen, the update at start-up, the real GitHub source.
- The live count on Windows, and a compaction of a main thread.
- The `parent` fix (`ceb5e19`) came after the update test. It was confirmed live on macOS only.

## Same way, and differently

- **Keep:** reviewers who write their own counter. Two of their findings, an unknown cost that stayed for good and a query that could empty a file outside the store, had passed every test.
- **Keep:** a live count at the end. It found the missing parent, which no check looked at.
- **Keep:** each check labelled probe, confirm or guard. Eight guards stay; no probe or confirm code is in the branch.
- **Change:** say the oldest supported host version early and probe on it. The missing compaction log on 2.1.316 was found last.
- **Change:** time old and new in turn, several times. One pass alone would have failed the gate, and another would have shown C1 faster.
- **Seen, not part of C1:** a start note can show the default limit when the brief is not in the transcript yet. 0.5.0 does the same.
