# Release A, correct prices: knowledge transfer, v0

Date: 2026-12-28, updated 2026-12-29. Brief: [architecture v1](00-architecture_v1.md), section 10.A. For the session that does release B.

## Result

Opus 5.6, Sonnet 5.6 and Fable 5.2 have their own price in the budget hook (Python and Rust) and in `/lab-status`. CI replays the recorded hook scenarios on every event, and neither commits binaries nor releases while they fail.

| Model | Cost of one test request, by hand | From Python and Rust | Before |
|:--|--:|--:|--:|
| Opus 5.6 | 1.10 | 1.10 | 1.10, counted as unpriced |
| Sonnet 5.6 | 0.55 | 0.55 | 1.10 |
| Fable 5.2 | 2.14 | 2.14 | 1.10 |

- The brief's prices equal the public pricing page read on 2026-12-28.
- In a live session with one Sonnet 5.6 agent, these prices reproduce the host's own total to the last digit (USD 0.1016898).
- The three scenarios behind this table were removed after the release. See "Prices in tests" below.

## Prices in tests

The release first recorded one scenario per new model at its real price, and CI was shown to fail when Sonnet 5.6 output was set to 11. That proved only that the table and its recording differed. Such a test cannot tell whether a price is right, and it fails when a price genuinely changes. The brief asked for it, and the request was a mistake.

Both questions below are confirmations: run the check, note the result, keep no test.

| Question | Check |
|:--|:--|
| Is each token type multiplied by its own rate? | One request with a different count per type, computed by hand, run when the formula changes. Done for release A: the table above |
| Is a price right today? | A dated comparison with the published price or with the host's own cost, made when prices are refreshed |

- **Some older scenarios also depend on a real price:** they test budget notes and stops, but their spend uses the Sonnet 5.5 price, so a change to it would fail them. Once prices are read from files (release C), give those that remain a test price file in their temporary home.
- **To settle in release C:** costs derived later from tokens would silently reprice old work after a price change. Either a price has a start date, or a cost keeps the price it used.

## What differed from the brief

| Brief | Found |
|:--|:--|
| Three price tables | Rust also listed the models in `scan_sig`. It now walks the same table. `lab_status.py` also prints the price date in a heading, separate from the table |
| `/lab-status` has the Opus 5.5 fallback (section 4) | It never had it: a model without a price is shown as unpriced. Only the hook falls back |
| Nothing on the time of the last read | See the first point below |

## What release B needs to know

1. **The end record can miss an agent's last request.** In the live session the stop hook read the transcript before the final message was in it: it logged one request and USD 0.0409, where the transcript ends with two and USD 0.0440. The gap was one short message, but on a small run that is 7%. Release A did not change this. Expect it when comparing live counts with final totals.
2. **The check that the hook's and `/lab-status`'s prices agree lives in `budget.py --selftest`.** It disappears with that file, and the recorded scenarios do not cover `lab_status.py`. Move it before deleting. CI runs that self-test only on Windows.
3. **A scenario now has an empty home folder** (`run_scenario`, `child_env`). To test `~/.config/murmuration/`, write into that folder.
4. **No recorded scenario covers the resume point,** because it is kept only for transcripts over 64 KiB and holds device and inode numbers. That Python and Rust write the same signature was checked once, by hand.
5. **Adding a price invalidates saved resume points.** The next check reads the transcript whole and reprices it. An agent resumed across the upgrade keeps its starting cost at the old price (finding F2), until release C stores tokens.
6. **A live test of the Rust hook needs a matching manifest.** Copy the plugin, put the local binary in `bin/<target>/`, run `build_manifest.py --root <copy>`, and load it with `--plugin-dir`. Otherwise the installer sees changed sources and uses Python.
