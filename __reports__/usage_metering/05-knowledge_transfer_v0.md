# Release C2, final totals, `/lab-status` and one policy for all projects: knowledge transfer, v0

Date: 2027-01-01. Contract: [design of release C](03-design_release_c_v0.md), sections 4 and 8. For the session that does release D.

## Result

`/lab-status` shows Claude Code's final record of a session where it stands, and a live count elsewhere, each marked. Both come from `murmuration usage --folder`; the script's own parser, prices and cache are gone. A global `~/.config/murmuration/policy.json` applies below the project's, and `policy_show` names the file behind each value. CI fails when code outside `metering/` names a host usage file or a price. The branch is `feat/usage-metering-c2`; nothing is pushed.

| Check | Result |
|:--|:--|
| Independent count, 3343 local sessions, before the review fixes | All 2994 final ones equal; of the live ones 24 differ, 23 of them by a fault since fixed |
| Update from 0.6.0 in a running session, macOS and Windows | Budgets and git guard stay on; a 0.6.0 agent keeps limits and spend |
| `/lab-status` against 0.6.0, 78 sessions of two projects | 68 equal, 10 explained |
| `status`, ledger close | No differing field on four stores |
| Hook time, 0.6.0 and C2 | Agent resumed 16.1 and 15.4 ms; main thread 5.8 and 5.5 ms, measured twice |
| `/lab-status`, 421 MB of transcripts, 0.6.0 and C2 | First run 1.1 s, 49 MB and 1.6 s, 218 MB; later 0.14 s and 0.29 s |
| Lines, without vendored copies | `core/rust` +1061 −138, `core/python` +104 −43, `lab_status.py` +149 −637, `scripts` +120 −18 |

The evidence is in the leaves of `__roadmap__/usage_metering_c2/`.

## Where the map was left

The design note is corrected in each case.

| Map | Built | Why |
|:--|:--|:--|
| A final record counts for the session it names | It stands only while it covers the session's transcripts | A fork's record holds its parent's cost, so both were added; some records cover only a later run and showed 0.00 USD. 0.6.0 has both faults |
| The main thread's endpoint is noted once per session | Again when it changes, and read from the stores of all folders | A session can move to another worktree or endpoint |
| `lab_roots` is reused | Gone | It had one caller left |
| A live count misses a little (1.8 % of USD) | It can be above or below | 1.8 % was measured on recorded output counts. The estimate of 0.6.0 gave 5.7 % too much on the same hosts, and C2 no longer uses it for finished replies |
| The boundary check skips tests | Only the test items themselves | A test-only import at the top had exempted the whole file |

## What release D needs to know

**Interface of `metering/`.** A stub has to give these names, as nothing else is used outside the folder:

| Used by | Names |
|:--|:--|
| `budget.rs` | `agent_usage`, `context_size`, `note_main_endpoint`, `Agent`, `Prices`, `Spend`, `Start`, `Usage` |
| `usage.rs` | `transcript_usage`, `kept_requests`, `record_files`, `Kept`, `Sum`, `Whole` |
| `usage/sessions.rs` | `thread_requests`, `figure`, `Facts`, `MAIN_THREAD`, and the above |

`Kept` and `Facts` are the widest: `usage.rs` removes repeated request ids itself, per store and per session. Moving that rule behind the interface would narrow it most.

**Prices.** All prices are read in `Prices::read`, in `metering/price.rs`: local, global, shipped. A downloaded file is one more source there, in the `prices.json` format. A new reader in Python would fail the boundary check. `murmuration usage` prints source and date of each price used.

**Boundary check.** `EXEMPT` in `scripts/check_core_generic.py` is empty on purpose. An entry names one function. The price download names prices, so it may be the first.

**Endpoint.** The hook sees `ANTHROPIC_BASE_URL` in its environment; only the host name is kept. Whether a key is visible there was not looked at: that is D's probe.

**Forks.** The parent of a fork is found by the time of its first queued prompt. Newer hosts write a `requestSessionId`, which may be a better sign; it was seen and not studied.

**Endpoint not on record: assume public prices** (Eliott, 2027-01-01). Today only a `*` row prices such a request. On 3343 local sessions, 380 have an unknown cost for this reason or for a model without a price. At public prices they come to about 2,600 USD, 18 % of the total that can be priced, and every USD cell of the agent table is `unknown`. Release D does this together with the price download:

- A request whose endpoint was never recorded takes the public price, and the report marks it as assumed. This replaces "past sessions stay unknown" in section 5.2 of the [architecture](00-architecture_v1.md) and decision 1 in section 8 of the [C2 design](03-design_release_c_v0.md).
- The download does not do this by itself: in the lookup order of section 4, public prices hold for known public endpoints only.
- Unchanged: a request on record at another endpoint, without a price for it, has an unknown cost. So has a model without a public price. Of the 380 sessions, 318 use at least one model that the shipped table lacks, mostly older ones, which the downloaded price file may cover.

## Decided: how the output tokens of a reply are counted

For each reply, Claude Code writes the number of output tokens in the transcript. A reply whose `stop_reason` is set is finished, and its number is final: it is charged as it is (Eliott, 2027-01-01). Without a `stop_reason` the number can be a first count, so the larger of it and an estimate from the text, one token per 1.3 characters, is charged. 0.6.0 did that for every reply and charged long finished ones too much.

USD against Claude Code's own final total, over 2870 sessions. A plus means that we count too much.

| Rule | Claude Code 2.1.347 and later, 126 sessions: sum, median session | Older, 2744 sessions: sum, median session |
|:--|:--|:--|
| 0.6.0: always the larger number | +5.7 %, +3.8 % | +1.6 %, 0 |
| Now: Claude Code's number for finished replies, the larger one for others | −1.9 %, −0.2 % | −5.8 %, 0 |
| For comparison: always Claude Code's number | −1.9 %, −0.2 % | −7.7 %, 0 |

The table comes from a script. The built program was then compared on 99 recent sessions: output tokens −0.9 % in sum, −0.05 % for the median session; USD −1.2 % and −0.2 % over the 87 sessions with a cost on both sides.

- An agent works a little longer before its budget stops it: 7.4 % less is counted over 136 budgeted agents.
- About 500 of 260,719 finished replies have a number that is plainly too low, mostly from older versions, about 1 % of output tokens. No code handles them.
- The record of a finished reply has `output_estimate` null. Resume points of 0.6.0 are read once more from the start, so the spend of an agent that is running during the update can drop. Its limits, raises and timers stay.
- The `basis` text in `harness.jsonl` still describes the 0.6.0 rule. Recorded golden scenarios hold that text, and they are never rewritten. Correct it when those scenarios change for another reason.

## Limits

- **Older sessions without a final record** show tokens and an unknown cost, unless a `*` row prices them. The release notes must say so.
- **Older final sessions behind another endpoint** show Claude Code's own USD, which is at public prices and not what was paid. Their endpoint is not on record, so the report cannot tell them apart.
- **A fork whose parent's transcript is deleted,** or outside the asked folders, keeps the shared requests.
- **Sessions of a removed worktree** are not listed.
- **Compactions after a final record** may be missing from it, and the log exists only from Claude Code 2.1.345 on.
- **A final session on another endpoint** is priced from its transcripts, so its USD can cover less than its tokens.
- **The agent table** of `/lab-status` is a live count, so for older sessions its USD column reads `unknown`, also where the session is final.
- **First run of `/lab-status`:** it reads every transcript of the project folder and of its repository's existing worktrees, not of other projects. For a lab of 421 MB that took 1.6 s and 218 MB of memory. The largest folder tried, 1.1 GB and not a lab, took 5 s and 590 MB. Later runs read what the lab's store kept and take under 0.6 s. With `--spend` on a folder that is not a lab nothing is kept, so each run is a first run.
- **Windows paths:** `murmuration usage --folder` by hand finds no session when drive letter or folder names are spelled otherwise than Claude Code spelled them. `/lab-status` passes real paths.
- **Web search fees** are only in Claude Code's own figure.
- **`hasUnknownModelCost`** was never seen in a real record.

## Python that remains

The table of the [C1 note](04-knowledge_transfer_v0.md) holds, except `lab_status.py`: it no longer counts or prices, and what blocks its removal is the report itself and its readers of claims and puzzles. `registry_list.py` is still the next candidate.

## Not verified

- CI, including the new boundary check there, and the suite on Linux. On Windows only `cargo test` and the live update ran.
- A live compaction of a main thread: it needs a sign-in for a separate configuration folder.
- A real session behind another endpoint; only synthetic ones were used.
- The public marketplace, the `/plugin` screen, a restarted session, the global policy inside a live session.

## Same way, and differently

- **Keep:** a reviewer who writes a counter before reading the code. The double count of forks is also in 0.6.0 and had passed every test.
- **Keep:** measuring a new rule on all local sessions, before and after, with the cause of each change. It showed that no threshold was needed.
- **Change:** ask what a host's record covers before trusting it. The name "final" hid that it can hold less, or more, than the session.
