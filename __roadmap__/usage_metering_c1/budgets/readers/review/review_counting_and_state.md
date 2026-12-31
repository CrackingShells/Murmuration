# Attack counts and stored formats

**Goal**: Find an input for which counts, costs or stored state are wrong.
**Pre-conditions**:
- [x] All code leaves are integrated
- [x] The reviewer implemented none of them
**Success Gates**:
- ✅ `[static]` Each attack below has a result
- ✅ `[static]` Every finding is fixed or answered with a reason
**References**: [R03 §4, §5, §6](../../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Attack and close
**Goal**: Find an input for which counts, costs or stored state are wrong.
**Implementation Logic**:
Probe, with constructed cases on a local build: double or missing requests; compactions, also unanswered ones; late lines; resumed against cold reads in any growth order; a transcript that is deleted or becomes shorter; 0.5.0 state, with either key list; the 0.5.0 binary put back while agents with a new state run, for new, running and continued agents, and the return to the newer binary (old and new state side by side, log lines of both); spend below zero; an unknown cost shown or summed as zero; start dates of prices; endpoint strings with user part, path or key.

Findings (reviewer's probes on `ffcf7d1`, compared with a counter written for this review; every one reproduced before and after its fix).

| Attack | Result |
|:--|:--|
| Double or missing requests | Exact for multi-line requests, requests without an id and `--since`; copied sessions: F4 |
| Compactions | Exact in 270 random runs of hook and query |
| Late lines | Exact once an endpoint is on record; else F1 |
| Query that writes at a running agent | 12 concurrent runs exact; F1 |
| Resumed against cold, damaged, shortened, replaced files | No wrong number in 210 runs; deleted transcript: F3 |
| 0.5.0 put back and removed again | 40 runs exact; 16 of 40 unknown when a query wrote in between: F1 |
| Unknown cost shown or summed as zero | None found |
| Spend below zero or falling | None in 160 runs; one fall caused by F1 |
| Start dates of prices, endpoint strings | 8 and 12 cases, nothing wrong and nothing leaked |
| Ledger | As the accepted limit says; old closes unchanged |
| Special files | 33 cases: F2, F5 |

| Finding | Outcome |
|:--|:--|
| F1: a query before the first endpoint was on record stored the request without one, so the cost stayed unknown and the USD limit never acted | Fixed `8f74969`: the record file's first line names the endpoint; without one a query writes nothing. Guard G1 extended |
| F2: a crafted agent id or a symlinked lock made a query that writes empty files outside the store; a FIFO hung it | Fixed `0cd45f4`: ids pass `safe_id`, one lock function that empties and follows nothing. Guard G7 extended |
| F3: transcript of an agent that never stopped deleted: part of its cost shown as the whole | Fixed `fdc4404`: the resume point's open requests count; without one the cost is unknown. Guard G1 extended |
| F4: of two copies of a request the first folder won | Fixed `e529a09`: the fuller copy counts |
| F5: a session folder that is a symlink was skipped silently | Fixed `350e776`: counted in `skipped_files` |
| A close ignored `truncated` | Fixed `3befecd`: refused, the level stays open |
| The first line kept a derived transcript path when a later event named another | Fixed `88ae69e` |

Limits kept: a FIFO in place of an agent's lock leaves that agent without a budget (0.5.0 hung there). For an agent below `subagents/workflows/`, an event without `agent_transcript_path` derives a path that does not exist, so its spend is seen only at its stop, as in 0.5.0 (read in the code, not checked in the host).
**Deliverables**: this file, findings with evidence and outcome above
**Consistency Checks**: `! grep -q '^Findings: pending' __roadmap__/usage_metering_c1/budgets/readers/review/review_counting_and_state.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c1): close the review of counts and state`
