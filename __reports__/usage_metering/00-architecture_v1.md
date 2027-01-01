# Usage metering: architecture, v1

Date: 2026-12-28. Code read at `6450d9d`. Status: approved by Eliott, nothing implemented.

Replaces [v0](00-architecture_v0.md). Changes: metering is written in Rust only, an unknown price has no fallback, the open questions are settled (section 11), and the work is four releases, each done in its own session (section 10).

## 1. Summary

**Problem.** Murmuration turns token counts into USD as it reads them, then discards the tokens. A cost cannot be repriced, a model without a built-in price is charged as Opus 5.5, and four pieces of code parse transcripts in their own way.

**Proposal.** One metering module inside Murmuration, written in Rust only, that counts tokens per request and per agent, and prices them only when someone asks. The rest of Murmuration reaches it through six functions, so an external library can replace it later.

**Principles**

1. Tokens are the data. USD is derived, and always carries its price source.
2. Missing is unknown, never zero.
3. Final session totals win over live counts. Without one, the live count stands and is marked `live`.
4. Best effort on current host versions. A 1% error is acceptable, and no outlier gets special code.

**Not in scope:** OpenTelemetry, a separate repository or plugin, support for other agent systems (only the boundary for it), generalised budgets, network access from a budget hook.

**Main risks:** silent loss of budgets where no binary can run, a changed state format under running agents, and undocumented host files changing (section 9).

**Settled decisions:** section 11. **Release briefs:** section 10.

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
  subgraph MET["Metering module (Rust)"]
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
  Q ==>|murmuration usage, JSON| G
  Q ==>|murmuration usage, JSON| S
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
  Q-->>H: USD or unknown, source, date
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
6. otherwise unknown: tokens are reported without USD, and the cost can be derived later

**Budgets with an unknown price.** The time limit applies as usual. The USD limit applies only to the part of the spend that has a price. That part is a lower bound, so crossing the limit on it is a real crossing. Notes show the tokens and say the cost is unknown. Today's fallback, the Opus 5.5 price, is removed from the hook. `/lab-status` never had it: it already shows such a model as unpriced.

An asynchronous hook at session start refreshes the cache. It is a small standard-library Python script that only downloads and saves, because the Rust crate has no dependencies and so no HTTPS; Rust reads the result. It fetches the gateway's `/v1/model/info` if one is configured, and the public LiteLLM price file. Claude Code documents that hooks inherit its environment, so the gateway address and key are normally visible. They are not if the key comes from a helper command or `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` is set. The refresh then skips the gateway, and `prices.json` remains the way to supply prices. This has not been tested in a live hook.

## 5. Contracts

### 5.1 The boundary

| Function | Returns | Used by |
|:--|:--|:--|
| `sessions(roots)` | sessions, with `final` or `live` | `/lab-status` |
| `agents(session)` | id, parent, type, name | ledger, status, tree views |
| `agent_usage(agent)` | live tokens, plus neutral messages with the usage before each | budget hook |
| `usage(filter, group_by)` | token totals by session, agent or model, with a time filter | ledger, status, `/lab-status` |
| `context_size(session)` | latest prompt size, or unknown | hand-off notice |
| `price(tokens, endpoint)` | USD or unknown, source, date | everyone; also gives predictions their prices |

Inside the binary these are Rust functions. The Python tools reach the same functions through `murmuration usage`, which prints JSON. Arguments and results are plain values. No caller receives a path, a transcript record or a price table.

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
| Unknown price | tokens in the notes, no USD limit on that part, time limit kept | tokens, no USD |
| No usable binary | budgets off, agents run; the session start message says so and why | usage reported as unavailable |
| Price cache missing or old | next source; date shown | same |
| Damaged resume point | read from the start | same |
| Unreadable transcript | no notice, as today | reported as unknown |
| Host file format changed | count what is recognised | report the unrecognised part |

### 5.6 Invariants

1. A request is counted once, across resumes and copied sessions.
2. Changing a price never changes a token record.
3. An agent's usage can only grow.
4. An agent's budget baseline is stored in tokens, so both ends of the subtraction use the same prices.
5. A session total is final only if its last final record covers the transcript requests counted for the session: no such request is newer, none of the session's is counted in another session, and the record has at least their input, cache read and cache write tokens. A call of the compaction log enters none of this (13 local sessions, 184 USD together, have one 5 s to 55 min after the record).
6. A credential is sent only to the endpoint it belongs to, and never written.
7. Budget hooks make no network call.
8. Code outside metering never opens a host usage file or names a price.

## 6. Making it replaceable

An external version would most likely be a library. That suits this code base:

| Way to connect | Assessment |
|:--|:--|
| **Library, linked at build time** | **Recommended.** One binary, no extra process, nothing for the user to install |
| Separate program | Adds about 14-16 ms per hook call; build, installer and checks all assume one binary |
| Files written by another plugin | Counts are stale when a hook fires, unless the hook also triggers the write |
| Plugin `dependencies` | Ruled out by the [family architecture](../murmuration_family/00-architecture_v0.md), section 2. A build-time library does not need them |

A linked library breaks today's zero-dependency rule for the Rust crate. That decision belongs to the day of the swap, not to this work.

What makes the swap possible is built now:

- **One entry point:** `core/rust/src/metering/`. It uses no budget, ledger or hand-back code.
- **A conformance set:** small synthetic host files with the expected records, totals and prices, summed independently. Any replacement must pass it.
- **A boundary check in CI:** it fails if code outside metering names a host usage file or a price.

There is no provider setting or plug-in loader. With one implementation it would be unused machinery.

### Rust only

The Python budget hook is removed, which carries out the [earlier decision](../../__roadmap__/windows_install/README.md) to retire it once the Windows binary passes its self-test on Windows. CI's `install_smoke` job now shows that it does.

| Part | After this work |
|:--|:--|
| Metering and the budget hook | Rust only; `budget.py` is deleted |
| `handback.py` | Stays: nine other Python scripts import it. Its Rust version keeps Python as a fallback |
| Ledger, status, MCP server, `/lab-status` | Stay in Python; get usage as JSON from the binary |
| Price download | Small Python script |

Consequences:

- **No fallback for budgets.** Where no binary can run, agents work without budgets and the session start message says so. Transcripts remain and can be counted later.
- **Every case needs a result in Rust.** About 25 places in `budget.rs` hand unusual input to Python today (`Stop::Delegate`). An unreadable value is skipped and logged; it never fails the agent.
- **The guards move first.** `budget.py --selftest` holds about 730 lines of checks that vanish with the file, and `budget.rs` has three tests. Before the file goes, each check is sorted: one that names a future mistake it would catch becomes a Rust test or a scenario; one that only confirms the code works is run a last time against the binary, then dropped.
- **The installed binary needs a new name.** All plugin versions share one data folder, so an older session could put back a binary that calls the deleted `budget.py`.
- **Python tools run the binary shipped in their own plugin,** `bin/<target>/`, so its version matches theirs. In a development checkout that binary can be older than the Rust sources, so an override is needed.

## 7. Boundaries of the refactoring

| Area | Change |
|:--|:--|
| `budget.py` | Deleted, with every reference: `run_hook.py`, the script lists of `install_binary.py` and `build_manifest.py`, `profile.py` (`compare_research`), `scripts/vendor_core.py` (`check_hook_rows`), `scripts/golden_hooks.py`, `scripts/e2e_handoff.py`, the CI self-test list, READMEs |
| `budget.rs` | Reading, estimating and pricing move out. Budget lines are parsed from neutral messages. The baseline becomes tokens |
| `lab_status.py` | Parser and prices removed; uses the boundary |
| `ledger.py`, `mcp_tools/ledger_close.py` | Actuals come from a time-filtered usage query. Records gain tokens, basis and price source, and may hold an unknown USD |
| `cost_predict`, `ledger_predict` | Prices default to the price book; typed prices still allowed |
| `mcp_tools/status.py` | Adds tokens, basis, unknown prices |
| `profile.py`, both `lead_policy` readers, `policy_show`, `mcp_server.py` | Global layer; origin of each value |
| `build_manifest.py` | The shipped price data joins the hashed files; Rust subfolders are already hashed |
| `install_binary.py` | Self-test compares with fixed expected results instead of Python; new binary name; budgets-off message |
| `hooks/hooks.json` (both plugins) | One asynchronous session-start row |
| Documentation | `murmuration-guide`, `lab-status`, `research-loop` and `build-loop` skills; the READMEs; `CONTRIBUTING.md` persisted contracts |

**Unchanged:** the cost model's equations, notice schedule, dispatch and naming, registry, hand-back, git guard. Metering must stay outside `core/python/cost_model/`: that folder is hashed into `model_version`, and changing it would leave open predictions without attribution.

**`price_ratios`** stays one value per project for now. It is checked against Sonnet only, while cache writes on some gateways cost about a tenth of input instead of 1.25 times. Break-even rules per model need cost-model work of their own.

### Compatibility

| Data | Handling |
|:--|:--|
| Agent state from an older version | Limits, raises and timers are kept; a non-zero USD baseline stays as an offset; new agents use tokens |
| Old resume points | Ignored and rebuilt |
| Closed ledger records | Never rewritten; readable, marked as having no tokens |
| `harness.jsonl` | Existing fields stay; new ones are added |

Rust accepts the agent state only with its exact list of keys, so the new state carries a version number.

## 8. Tests

| Question | Test | Life |
|:--|:--|:--|
| Did moving the code change behaviour? | Recorded golden scenarios, unedited, replayed on the binary | through release B, then reviewed |
| Do Python and Rust agree on real transcripts before Python goes? | Replay of local transcripts through both; every difference explained | one-off, release B |
| Does reading in pieces equal one full read, also after a truncated, replaced or damaged file? | Rust tests | keep |
| Do parallel calls send one stop? | Test against the built binary | keep |
| Is an unknown price ever guessed or shown as zero? | Golden scenario | keep |
| Does an old agent state survive the upgrade? | Golden scenario | keep |
| Without a binary, do agents run and does the message appear? | Installer self-test and `install_smoke` | keep |
| Is a request counted once after a resume, a copy or a rewrite? | Conformance cases | keep |
| Do current model prices reproduce the host's own USD? | Final totals against the shipped table | one-off, when prices change |
| Is the live count close to the final total? | Replay on local sessions; the last run gave 1.6% of USD missing | one-off per release that changes the reader |
| Does the live check stay fast? | Timing on a large transcript; today about 2-4 ms per check | one-off |
| Does the refresh see the gateway in a real hook? | Live probe | one-off, release D |

A test is kept only if it names a future mistake it would catch. A check that only confirms new code is run once, its result noted, and not committed. Each lasting test must be seen failing on an injected bug. `golden_hooks.py` never rewrites a recorded scenario: a result that changes on purpose gets a new named scenario, listed in the pull request.

Two gaps named here at first are closed since release A: CI runs the recorded scenarios, and each scenario has an empty home folder, so a developer's global files change no result.

## 9. Risks

| Risk | Likelihood | Effect | Mitigation |
|:--|:--|:--|:--|
| No binary can run on a machine | low | no budgets there | the session start message says so; `install_smoke` on three systems |
| A former Python-only case is handled wrongly in Rust | medium | wrong or missing notice | golden scenarios; one-off replay through both hooks |
| An older plugin version replaces the installed binary | medium | budgets silently lost | new binary name |
| Upgrade while agents run | medium | lost or restarted budget | old baseline kept until the agent ends |
| Host changes its files (compaction log, metadata and final totals are undocumented) | medium | incomplete counts | one reader; unrecognised parts reported |
| Budgets shift once compaction calls and right prices count | high | agents reach limits earlier or later | announce in release notes; review role budgets |
| No price for a gateway model | high on gateways | no USD limit | time limit still applies; the notes say so; the user sets `prices.json` |
| Wrong public price for a similarly named model | low | wrong USD | public prices only for known public endpoints |
| Shared cache written by both plugins | low | damaged cache | atomic replacement; skipped if unreadable |

## 10. Releases

Four releases, in order, because they edit the same files. Each is done in its own session, which:

1. reads this report and its brief, and runs its probe first if it has one;
2. writes its own plan and gets Eliott's approval before implementing;
3. authors its own roadmap, `__roadmap__/usage_metering_<release>/`;
4. asks before each push, pull request and merge to `main`;
5. ends with a short knowledge-transfer note in this folder: what differed from the brief, and what the next release needs to know.

There is no umbrella roadmap.

### A. Correct prices

- **Goal:** current models are charged correctly.
- **Scope:** the three price tables that must agree (`core/python/budget.py`, `core/rust/src/budget.rs`, `plugins/murmuration-research/scripts/lab_status.py`), and `scripts/golden_hooks.py --check` run in CI.
- **Prices to add**, USD per million tokens. Existing rows stay, so recorded scenarios remain valid.

| Model | Input | Output | Cache read | 5-minute write | 1-hour write |
|:--|--:|--:|--:|--:|--:|
| Opus 5.6 | 4 | 20 | 0.20 | 5 | 8 |
| Sonnet 5.6 | 2 | 10 | 0.10 | 2.5 | 4 |
| Fable 5.2 | 8 | 40 | 0.20 | 10 | 16 |

- **Not here:** the unknown-model fallback stays until release C, which introduces unknown costs.
- **Done when:** the new models give hand-computed costs in a one-off run, and the old scenarios are unchanged. (Corrected after the release: this first asked for recorded price scenarios, since removed.)

### B. Budget hook in Rust only

Read [release A's hand-over note](01-knowledge_transfer_v0.md) first.

- **Goal:** same behaviour, one implementation.
- **Scope:** sort the self-test's checks and move only the guards (section 6); cut `core/rust/src/metering/` out of `budget.rs`; give every delegated case a result; add `murmuration usage`; adapt the installer; delete `budget.py` (section 6, "Rust only", and section 7).
- **Guards to move before `budget.py` goes:** its self-test is the only check that the hook and `/lab-status` use the same prices, and CI runs it only on Windows. No recorded scenario covers the resume point of large transcripts.
- **Not here:** an agent's end record can miss its last request (USD 0.0409 recorded, 0.0440 in the transcript). The suspected cause is that the stop hook reads the transcript before the final message is written. B keeps this behaviour, so the replay must not count it as a new difference; release C fixes it.
- **Probe:** can the MCP server and `/lab-status` run the plugin's shipped binary on macOS, Linux and Windows?
- **Done when:** recorded scenarios are unchanged, the replay through both hooks has no unexplained difference, and `install_smoke` passes on all three systems, with one live check on Windows. Then, as the last step, the recorded budget scenarios are reviewed by the same rule and the ones that only confirm are removed.

### C. Tokens as data, prices afterwards

Read [release B's hand-over note](02-knowledge_transfer_v0.md) first. Sections 2 and 6 describe the code before release B: `budget.py` is gone, and counting is in `core/rust/src/metering/`.

- **Goal:** store tokens and derive costs from price files.
- **Scope:** token records with the agent tree and the compaction log; versioned agent state; price lookup and `prices.json`; the global `policy.json` layer; ledger, status and `/lab-status` moved to `murmuration usage`; the six-function boundary with its CI check and conformance set (sections 4, 5 and 7).
- **Token counts are untested.** Of what `murmuration usage` prints, only the USD is checked. Test the tokens, by kind and by model, before a tool or a record relies on them.
- **Late last request:** a finished agent's record must include the request that the stop hook missed (see release B). Confirm the cause first.
- **To settle in the plan:** a cost derived later would silently change when a price changes. Either each price has a start date, or a cost keeps the price it used. The session proposes one to Eliott.
- **Stored formats:** raise the resume file's format number when the stored counts change; old files are then rebuilt. An agent resumed across the upgrade must not have its spend priced partly at old and partly at new prices.
- **Without a usable binary** (Alpine, for example), the ledger, status and `/lab-status` cannot read usage. They say so, and show no zero.
- **After a later update and `/reload-plugins`,** the previous version's binary stays until the next session start, so new Python scripts and hook rows can meet the 0.5.0 binary. Either install the newer binary at the next prompt, or make each caller notice an older one and say so. Test an update from 0.5.0 inside a running session early, on macOS and on Windows, where release B did not run it live.
- **Scenario prices:** give the recorded scenarios a price file of their own in their temporary home, so that a price change breaks none.
- **Remove with the second price table:** the price comparison in `lab_status.py --selftest`.
- **Probe:** does the compaction log give the model and all token counts, for subagents too?
- **Done when:** a live session with nested agents matches its transcripts, a model without a price shows tokens and an unknown cost, an agent running through the upgrade keeps its budget, and an update from 0.5.0 inside a running session leaves budgets and the git guard on.
- This is the largest release. It is split in two, C1 and C2: see the [design note](03-design_release_c_v0.md).

### D. Price refresh and swap trial

- **Goal:** prices stay current, and the module is shown to be replaceable.
- **Scope:** the background download at session start; then, on a throwaway branch, `metering/` replaced by a stub.
- **Probe:** are the gateway address and key visible inside a live hook? If not, gateway prices come from `prices.json`.
- **Done when:** a missing or slow network changes nothing but how recent the prices are, and the stub works with no edit outside its folder.

### Checks before every pull request

1. `cargo test --manifest-path core/rust/Cargo.toml`
2. `python3 -I scripts/golden_hooks.py --check`
3. `python3 -I scripts/vendor_core.py --check`, and `--selftest` on the Python scripts
4. A live session with a development copy of the plugin

CI must then be green on all five build targets.

## 11. Settled decisions

| Topic | Decision (Eliott, 2026-12-28) |
|:--|:--|
| Language | Rust only for metering and the budget hook; `handback.py` and the Python tools stay |
| No usable binary | Budgets off, agents run, the session start message says so |
| Price correction | Released first, on its own |
| Unknown price | No fallback price. Report the tokens and derive the cost later |
| Token records | Kept after a session, in the git-ignored store |
| Compaction calls | Count against the agent's budget |
| Agents outside the plugin's roles | Reported, without a budget |
| Totals | Final counts win over live counts; without a final total the live count stays, marked. About 1% error is fine |
| Place | Inside Murmuration for now, easy to replace by an external library |

## 12. Alternatives rejected

| Alternative | Reason |
|:--|:--|
| Store USD and correct it later | Tokens and model are gone; that is today's problem |
| One database for everything | The Rust hook has no dependencies, and per-agent files avoid lock contention |
| Final totals only | Not available live, and not per agent |
| OpenTelemetry | Requires setup by each user |
| `ccusage` as the engine | Not per agent; no compaction log found |
| Separate plugin now | Murmuration comes first; the boundary keeps the option open |
| Python metering module with a live-only Rust part (v0) | Two implementations to keep equal, and Python code to remove later |
| Fallback price for unknown models (v0) | It presents a guess as a cost; tokens can be priced later |
