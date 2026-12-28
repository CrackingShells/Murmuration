# Usage metering: architecture, v0

Date: 2026-12-28. Code read at `6450d9d`. Status: for review, nothing implemented.

## 1. Summary

**Problem.** Murmuration turns token counts into USD as it reads them, then discards the tokens. A cost cannot be repriced, a model without a built-in price is charged as Opus 5.5, and four pieces of code parse transcripts in their own way.

**Proposal.** One metering module inside Murmuration that counts tokens per request and per agent, and prices them only when someone asks. The rest of Murmuration reaches it through six functions, so an external library can replace it later.

**Principles**

1. Tokens are the data. USD is derived, and always carries its price source.
2. Missing is unknown, never zero.
3. Final session totals win over live counts. Without one, the live count stands and is marked `live`.
4. Best effort on current host versions. A 1% error is acceptable, and no outlier gets special code.

**Not in scope:** OpenTelemetry, a separate repository or plugin, support for other agent systems (only the boundary for it), generalised budgets, network access from a budget hook.

**Main risks:** Python and Rust drifting apart, a changed state format under running agents, and undocumented host files changing (section 9).

**Decisions needed from Eliott:** section 11.

## 2. Current state

```mermaid
flowchart LR
  T[Agent transcripts] --> B["Budget hook<br/>Python and Rust"]
  T --> L["lab_status<br/>own parser, own prices"]
  C[Final session totals] --> L
  M[Compaction log] -.->|not read| X((lost))
  B -->|USD only| H[harness.jsonl and agent state]
  H --> S[status]
  H --> G[Ledger: actual cost]
  U[Prices typed by the caller] --> P[Ledger: predicted cost]
  P --> D[Predicted against actual]
  G --> D
```

| # | Finding | Where | Consequence |
|:--|:--|:--|:--|
| F1 | A finished request is stored as 24 bytes: key hash, USD, recorded USD | `core/python/budget.py:175,250` | No tokens or model left to reprice |
| F2 | USD is also stored in the agent state (`base`) and the ledger | `budget.py:897`, `ledger.py:127` | A price change mixes old and new prices in one agent's figure |
| F3 | Unknown models are charged as Opus 5.5. The count of such requests is only logged | `budget.py:115,132` | Sonnet 5.6 is charged double and Fable 5.2 about half; Opus 5.6 is right by luck |
| F4 | Three price tables | `budget.py:108`, `budget.rs:24`, `lab_status.py:620` | Each price is edited three times |
| F5 | Predictions use prices typed by the caller; actuals use the built-in table | `cost_model/predict.py:68`, `ledger.py:349` | Reported drift can be a price difference |
| F6 | A rise in `used` is charged to the next run; a fall is dropped | `ledger.py:436` | Repricing during a run distorts the actual cost |
| F7 | No record holds a session or parent id | `registry.py:157`, `budget.py:885` | The agent tree cannot be rebuilt from our records |
| F8 | Only agents with the plugin's prefix are metered | `budget.py:459` | Explore and general-purpose agents are absent from the ledger |
| F9 | The compaction log is not read | whole code base | Compaction calls are missing |
| F10 | A session with any final total is treated as ended | `lab_status.py:763,952` | A resumed session can show an old total as exact |
| F11 | `lab_status` reads changed transcripts whole | `lab_status.py:782-831` | Cost grows with history |

Parsing, estimating, pricing and budget rules are interleaved in `scan_from`, `_read_line`, `scan_load` and `scan_save`. Those four functions are where the module has to be cut out.

## 3. Proposed state

```mermaid
flowchart LR
  subgraph HOST["Host files (Claude Code)"]
    T[Transcripts]
    M[Compaction log]
    C[Final session totals]
    A[Agent metadata: parent id]
  end
  subgraph MET["Metering module"]
    R[Host reader]
    K[(Token records<br/>per request)]
    F[(Final totals<br/>per session)]
    Q[Queries]
    P[Price book]
  end
  subgraph PRICES["Prices"]
    U[prices.json, local then global]
    W[Looked-up prices, cached]
    D[Shipped table]
  end
  subgraph MUR["Rest of Murmuration"]
    B[Budgets and hand-off]
    G[Ledger and predictions]
    S["status and /lab-status"]
  end
  T --> R
  M --> R
  A --> R
  C --> R
  R --> K --> Q
  R --> F --> Q
  U --> P
  W --> P
  D --> P
  P --> Q
  Q ==>|the only boundary| B
  Q ==> G
  Q ==> S
```

| Metering owns | Murmuration keeps |
|:--|:--|
| Host file formats, request merging, output estimate | `Budget:` and `Time:` lines, roles, limits, raises |
| Token records, resume points, final totals | Agent state, notices, stops, active minutes |
| Agent tree: id, parent, session | Leaf, role and task name (the registry) |
| `prices.json`, price lookup and cache | `policy.json`, break-even rules, cost model |
| Size of the main context | Hand-off threshold and notice |

`calls_of` in the ledger reads transcripts to count steps, not usage. It stays where it is.

## 4. Key flows

### Live check

```mermaid
sequenceDiagram
  participant H as Budget hook
  participant Q as Metering
  participant F as Host files
  participant P as Local price files
  H->>Q: agent_usage(agent)
  Q->>F: read new bytes only
  Q-->>H: tokens by model, neutral messages
  H->>Q: price(tokens, endpoint)
  Q->>P: read local files, no network
  Q-->>H: USD, source, fallback flag
  H->>H: apply raises and limits, then notice or stop
```

The reader keeps subtotals per model, so a price change needs only a few multiplications, not a new read of the transcript.

### Price lookup

The first source that knows the endpoint and model wins:

1. local `prices.json`
2. global `prices.json`
3. cached gateway price
4. cached public price, for known public endpoints only
5. shipped table, for known public endpoints only
6. otherwise unknown: reports show tokens without USD, and the budget uses the fallback price and says so once

An asynchronous Python hook at session start refreshes the cache: the gateway's `/v1/model/info` if one is configured, and the public LiteLLM price file. Claude Code documents that hooks inherit its environment, so the gateway address and key are normally visible. They are not if the key comes from a helper command or `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` is set. The refresh then skips the gateway, and `prices.json` remains the way to supply prices. This has not been tested in a live hook.

## 5. Contracts

### 5.1 The boundary

| Function | Returns | Used by |
|:--|:--|:--|
| `sessions(roots)` | sessions, with `final` or `live` | `/lab-status` |
| `agents(session)` | id, parent, type, name | ledger, status, tree views |
| `agent_usage(agent)` | live tokens, plus neutral messages with the usage before each | budget hook |
| `usage(filter, group_by)` | token totals by session, agent or model, with a time filter | ledger, status, `/lab-status` |
| `context_size(session)` | latest prompt size, or unknown | hand-off notice |
| `price(tokens, endpoint)` | USD or unknown, source, date, fallback flag | everyone; also gives predictions their prices |

Arguments and results are plain JSON values. No caller receives a path, a transcript record or a price table.

### 5.2 Token record

One record per request, appended when the request is complete.

| Field | Type | Note |
|:--|:--|:--|
| `v` | int | format version |
| `host`, `session`, `agent`, `parent` | string | `agent` is `main` for the main thread; `parent` is null for it |
| `request`, `ts` | string, time | the request id is the merge key |
| `endpoint`, `model` | string | `endpoint` is a host name, or null when unknown |
| `kind` | `turn`, `compaction` | |
| `input`, `cache_read`, `cache_write_5m`, `cache_write_1h`, `output` | int or null | as recorded |
| `cache_write_unsplit` | int or null | when the host gives no 5-minute / 1-hour split |
| `output_estimate` | int or null | kept beside the recorded value, never replacing it |
| `speed` | string or null | fast mode has its own price |

**Final totals** are a separate record per session and model: the same token fields, web searches, and the host's own USD. They are never split among agents.

**Endpoint.** Transcripts do not record it. The hook can note it live, but past sessions stay unknown unless the user states one.

### 5.3 Storage

| File, under `<store>/.harness/usage/` | Role | If lost |
|:--|:--|:--|
| `<session>/<agent>.jsonl` | token records | rebuilt while the host still has the transcript |
| `<session>/final.jsonl` | final totals | same |
| `<session>/<agent>.resume` | read position, open requests, subtotals, request hashes | rebuilt |

- Records are append-only, and the resume point is disposable. The records must outlive transcripts, which the host deletes after its retention period.
- Budgeted agents are recorded by their hook. Main threads and other agents are recorded when `status`, the ledger or `/lab-status` asks, through the same incremental reader.
- Subtotals are kept per model, speed and prompt-size band, because some prices change with prompt size (Haiku 5.5 above 100,000). If a new price uses another threshold, the subtotals are rebuilt from the records.

### 5.4 `prices.json`

Locations: `~/.config/murmuration/prices.json` and `.murmuration/prices.json`. Local wins per endpoint and model. Both are normally absent, so the usual cost is an existence check.

| Field | Meaning |
|:--|:--|
| `endpoint` | host name, or `*` |
| `model` | exact name as the host reports it |
| `input`, `output`, `cache_read`, `cache_write_5m`, `cache_write_1h` | USD per million tokens; an absent one is unknown |
| `above` | optional: a prompt-size threshold and its prices |
| `source`, `date` | where the price comes from |

`policy.json` gains the same global layer. `policy_show` names the file behind each value.

### 5.5 Errors

| Situation | Hook | Tools and `/lab-status` |
|:--|:--|:--|
| Broken `prices.json` or `policy.json` | skip that file, continue | name the file and the error |
| Unknown price | fallback price, announced once per agent | tokens, no USD |
| Price cache missing or old | next source; date shown | same |
| Damaged resume point | read from the start | same |
| Unreadable transcript | no notice, as today | reported as unknown |
| Host file format changed | count what is recognised | report the unrecognised part |

### 5.6 Invariants

1. A request is counted once, across resumes and copied sessions.
2. Changing a price never changes a token record.
3. An agent's usage can only grow.
4. An agent's budget baseline is stored in tokens, so both ends of the subtraction use the same prices.
5. A session total is final only if no request follows its last final record.
6. A credential is sent only to the endpoint it belongs to, and never written.
7. Budget hooks make no network call.
8. Code outside metering never opens a host usage file or names a price.

## 6. Making it replaceable

The external version you mention would most likely be a library. That suits this code base:

| Way to connect | Assessment |
|:--|:--|
| **Library, linked at build time** | **Recommended.** One binary, no extra process, nothing for the user to install |
| Separate program | Adds about 14-16 ms per hook call; build, installer and checks all assume one binary |
| Files written by another plugin | Counts are stale when a hook fires, unless the hook also triggers the write |
| Plugin `dependencies` | Ruled out by the [family architecture](../murmuration_family/00-architecture_v0.md), section 2. A build-time library does not need them |

A linked library does break today's zero-dependency rule for the Rust crate and the standard-library rule for Python. That decision belongs to the day of the swap, not to this work.

What makes the swap possible is built now:

- **One entry point per language:** `core/python/metering/` and `core/rust/src/metering/`. Neither imports budget, ledger or hand-back code.
- **A conformance set:** small synthetic host files with the expected records, totals and prices. Any replacement must pass it, and it also keeps Python and Rust equal.
- **A boundary check in CI:** it fails if code outside metering names a host usage file or a price.

There is no provider setting or plug-in loader. With one implementation it would be unused machinery.

### Python and Rust

An [earlier plan](../../__roadmap__/windows_install/README.md) to remove the Python hooks is postponed. This design does not depend on it:

| Part | Python | Rust |
|:--|:--:|:--:|
| Read one agent, live | yes | yes |
| Price from local files | yes | yes |
| Main context size | yes | yes |
| Sessions, tree, final totals, grouped queries | yes | no |
| Price refresh over the network | yes | no |

The MCP tools and `/lab-status` are Python, so the Python module stays even if the Python hooks go. Rust carries only the live part.

## 7. Boundaries of the refactoring

| Area | Change |
|:--|:--|
| `budget.py`, `budget.rs` | Reading, estimating and pricing move out. Budget lines are parsed from neutral messages. The baseline becomes tokens |
| `lab_status.py` | Parser and prices removed; uses the boundary |
| `ledger.py`, `mcp_tools/ledger_close.py` | Actuals come from a time-filtered usage query. Records gain tokens, basis and price source, and may hold an unknown USD |
| `cost_predict`, `ledger_predict` | Prices default to the price book; typed prices still allowed |
| `mcp_tools/status.py` | Adds tokens, basis, unknown prices |
| `profile.py`, both `lead_policy` readers, `policy_show`, `mcp_server.py` | Global layer; origin of each value |
| `build_manifest.py`, `install_binary.py` | The new Python module and price data join the hashed files |
| `hooks/hooks.json` (both plugins) | One asynchronous session-start row |
| Documentation | `murmuration-guide`, `lab-status`, `research-loop` and `build-loop` skills; the READMEs; `CONTRIBUTING.md` persisted contracts |

**Unchanged:** the cost model's equations, notice schedule, dispatch and naming, registry, hand-back, git guard. Metering must stay outside `core/python/cost_model/`: that folder is hashed into `model_version`, and changing it would leave open predictions without attribution.

**`price_ratios`** stays one value per project for now. It is checked against Sonnet only, while cache writes on some gateways cost about a tenth of input instead of 1.25 times. Break-even rules per model need cost-model work of their own.

### Compatibility

| Data | Handling |
|:--|:--|
| Agent state from an older version | The agent finishes under the old USD baseline; new agents use tokens |
| Old resume points | Ignored and rebuilt |
| Closed ledger records | Never rewritten; readable, marked as having no tokens |
| `harness.jsonl` | Existing fields stay; new ones are added |

Rust accepts the agent state only with its exact list of keys, so both languages must change in the same release.

## 8. Tests

| Question | Test | Life |
|:--|:--|:--|
| Did moving the code change behaviour? | Existing golden files, unedited, in both languages | keep |
| Do Python and Rust count alike? | Conformance set | keep |
| Is a request counted once after a resume, a copy or a rewrite? | Conformance cases | keep |
| Do current model prices reproduce the host's own USD? | Final totals against the shipped table | keep |
| Is the live count close to the final total? | Replay on local sessions; the last run gave 1.6% of USD missing | one-off per release that changes the reader |
| Does the live check stay fast? | Timing on a large transcript; today about 2-4 ms per check | one-off |
| Does the refresh see the gateway in a real hook? | Live probe | one-off, before milestone 5 |

Two gaps to close first:

- **CI does not run the golden files.** They are a manual step before a pull request. This refactoring depends on them, so they should run in CI.
- **The test environment inherits the home folder** (`scripts/golden_hooks.py:497`). A developer's global `prices.json` would change results, so tests need their own configuration folder.

## 9. Risks

| Risk | Likelihood | Effect | Mitigation |
|:--|:--|:--|:--|
| Python and Rust drift | medium | wrong budgets on some machines | conformance set and goldens in CI |
| Upgrade while agents run | medium | lost or restarted budget | old baseline kept until the agent ends |
| Host changes its files (compaction log, metadata and final totals are undocumented) | medium | incomplete counts | one reader; unrecognised parts reported |
| Budgets shift once compaction calls and right prices count | high | agents reach limits earlier or later | announce in release notes; review role budgets |
| Fallback price far from the real one | high on gateways | early or late stops | announced; user sets `prices.json` |
| Wrong public price for a similarly named model | low | wrong USD | public prices only for known public endpoints |
| Shared cache written by both plugins | low | damaged cache | atomic replacement; skipped if unreadable |

## 10. Milestones

Each one can be released alone.

| # | Milestone | Done when |
|:--|:--|:--|
| 0 | **Correct the prices.** Add the 5.6 models and Fable 5.2 to the three tables; run the goldens in CI | current models are priced as themselves |
| 1 | **Cut the module out**, no behaviour change | goldens pass unedited; boundary check passes |
| 2 | **Prices as data:** one shipped file, `prices.json`, global layer, announced fallback | one table remains |
| 3 | **Tokens as data:** token records, token baselines, compaction log, parent ids | any recorded agent can be repriced without its transcript |
| 4 | **Move the readers:** ledger, status, `/lab-status`; final totals over live | no second parser remains |
| 5 | **Price refresh** at session start | a gateway model is priced with no user action |
| 6 | **Trial swap:** replace the module with a stub library that passes the conformance set | nothing outside metering changes |

Milestone 0 fixes a live error and does not depend on the design. Milestones 2 and 3 are independent of each other after 1. The order above fixes prices sooner.

## 11. Decisions needed

| # | Question | Recommendation |
|:--|:--|:--|
| 1 | Release milestone 0 on its own, now? | Yes |
| 2 | Keep token records after a session, in the git-ignored store? | Yes; a repriced history is the point of the design |
| 3 | Count compaction calls against an agent's budget? | Yes; they are real spend, and budgets may need a small raise |
| 4 | With an unknown price, keep enforcing the budget with a fallback? | Yes, announced. The alternative is no budget at all |
| 5 | Meter agents outside the plugin's roles? | Yes in reports, but without a budget |

## 12. Alternatives rejected

| Alternative | Reason |
|:--|:--|
| Store USD and correct it later | Tokens and model are gone; that is today's problem |
| One database for everything | The Rust hook has no dependencies, and per-agent files avoid lock contention |
| Final totals only | Not available live, and not per agent |
| OpenTelemetry | Requires setup by each user |
| `ccusage` as the engine | Not per agent; no compaction log found |
| Separate plugin now | Murmuration comes first; the boundary keeps the option open |
