# Release B, budget hook in Rust only: knowledge transfer, v0

Date: 2026-12-30. Brief: [architecture v1](00-architecture_v1.md), section 10.B. For the session that does release C.

## Result

`budget.py` is gone. The budget hook exists only in Rust, and counting and pricing are a module of their own, `core/rust/src/metering/`, which knows nothing of budgets. Budgets, notes and stops are those of 0.4.5.

| Check | Result |
|:--|:--|
| Replay of local transcripts, old binary against new | 4,822 files, 48,220 events: no difference |
| Replay, Python hook against new binary | 2 files differ, in how the same number is printed |
| `murmuration usage` against the hook's own total | 4 files differ in the last bits of the number |
| Live sessions with budgets, macOS and Windows | Start note, budget notes, one stop at 150%, then the agent hands back |
| Live sessions without a usable binary, macOS and Windows | Agents finish; the start message says budgets are off and why |
| Update from 0.4.5 inside a running session, macOS | Failed at first, fixed (see below). Not run on Windows |

**The probe:** Python can run the binary shipped in the plugin on macOS (Apple silicon), Windows and Debian arm64. On Alpine (musl) the binary cannot start at all. A Python tool of release C therefore needs a path for "no usable binary" and must say so.

## What differed from the brief

| Brief | Found |
|:--|:--|
| A new installed name protects older sessions | It also broke newer ones: after an update and `/reload-plugins`, the hook rows named a file that nothing had installed yet. The next prompt now installs it |
| Every `Stop::Delegate` in `budget.rs` needs a result | Done with an error type that cannot delegate, so the compiler finds a forgotten case. `handback`, `git_guard` and `registry` still delegate to Python |
| Metering reads transcripts only | `metering/transcript.rs` also recognises a coordinator message, because a raise counts from the spend at that moment. It returns the text; `budget.rs` interprets it |
| Recorded scenarios stay as they are until the last step | 35 of 59 scenarios with budget steps then went: another scenario or a unit test already failed on the same bugs |

## What release C needs to know

**Before changing the counting**

- `murmuration usage` prints token fields, but only its USD is checked by a test. Test the tokens when a tool starts to rely on them.
- The resume file has a format number: raise it when the stored counts change. Old files are ignored and rebuilt.
- An agent's end record can miss its last request (USD 0.0409 recorded, 0.0440 real), because the hook runs before that line is written. B keeps this on purpose.
- The recorded budget scenarios spend at the real Sonnet 5.5 price. Once prices come from files, give the scenarios a price file of their own.
- The price comparison in `lab_status.py --selftest` expires when `/lab-status` reads its costs from `murmuration usage`. Remove it with the second price table.

**Installing**

- Only the first install under the new name is covered after `/reload-plugins`. After a later update, the earlier version's binary stays until the next session start. A hook row that needs a newer binary must not rely on it.
- Agents already in the background have no budget and no git guard from the reload until the next prompt.
- Between a merge and CI's binary commit, an install from `main` has no budgets.
- On Windows without a binary, hand-backs, the git guard and the registry are off too, as before B.
- A data folder shared by glibc and musl systems switches between binary and launcher at each session start.
- A data folder that cannot be written repeats the message at each prompt. A binary whose stamp cannot be written is not used.
- A binary that does not answer within 6 seconds is stopped and not used until the next session start; the message says so.

**Small things left as they are**

- A saved agent state edited by hand, with unexpected keys, makes the hook silent for that agent.
- Two similar JSON writers with sorted keys exist: `dump_sorted` in `hook.rs` and in `metering/transcript.rs`.
- No test fails if a dispatch record expires too early, if an agent type with an empty role is budgeted, or if a duplicate key in a policy file is accepted.

## What to do the same way, and what to change

- **Keep:** the replay through both implementations while both existed. It answered most questions about equality, and the code for it was never committed.
- **Keep:** injecting a bug before keeping a test. It showed which scenarios were redundant, and that one important case, a hand-back blocked at the ceiling, was covered by none.
- **Change:** test an update inside a running session early, not only a new install. That was the most serious defect of this release, and every other check had passed.
- **Change:** build test packages with `build_manifest.py`. Packages assembled by hand were refused by the installer, correctly, and cost several live runs.
- **CI:** macOS jobs often get no runner and are cancelled after a long wait. Relaunch only those jobs, and do not push meanwhile: a push cancels the run and loses the runners.

## Open questions

- Does the interactive screen show the "budgets are off" message? It was seen in the session's output, not on the screen.
- Does the update inside a session behave the same on Windows? CI runs the installing row there, but no live session did.
