# Review counting

**Goal**: Find a request counted twice, missed or repriced, or a stored file misread, before the reference is deleted.
**Pre-conditions**:
- [x] `rust_hook` is merged into the release branch
**Success Gates**:
- ✅ Local transcripts replayed through both hooks, whole and in pieces; every difference is explained
- ✅ The reviewer accepts on correctness: double or missed requests, resume after damage, agent state across the upgrade, unreadable values
- ✅ The reviewer accepts on fit: duplicates, leftovers, unused code, a simpler shape, tests that are not guards
**References**: [R01 §8](../../../../__reports__/usage_metering/00-architecture_v1.md) — replay as a one-off; [design](../../design_and_baseline.md) — delegated cases

## Step 1: Replay and attack
**Goal**: An independent verdict by an agent that wrote none of it.
**Implementation Logic**:
Start from `__instrumenta__/hook_replay_equiv.py` in a scratch folder. Only totals are written down: no transcript, path or excerpt enters the repository. Findings go back to the implementer; the reviewer checks the fix. The verdict and the totals are noted here.
**Deliverables**: this file (verdict and replay totals)
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `rdm(usage_metering_b): record the counting review`

## Verdict: accepted at 45cc5d2, after one refusal for fit

Replay of all local transcripts of the day (4,822), totals only:

| Comparison | Files | Events | Differences |
|:--|--:|--:|:--|
| Whole file, old Rust and new | 4,822 | 48,220 | 0 |
| Whole file, Python and new | 4,822 | 48,220 | 2 files: a saved number printed differently, same value; the old Rust hook prints it as the new one does |
| `murmuration usage` and the hook | 4,822 | | 4 files in the last bits, order of summation over two models; 0 at 6 decimals |
| In growing pieces: Python, old, new, and a switch between old and new in either direction | 242 (456 MB) | 33,535 | 0 |

- No unreadable value in any of them. No fast mode either: the synthetic transcripts cover it (40 seeds, 0 differences).
- Cost for 18.9 MB, median of 31 runs, first read / same again / one more line: 100.3 / 21.0 / 15.1 ms before, 100.5 / 21.4 / 14.8 ms now.
- First verdict: correct, but ten injected bugs in prices, raises and old dispatch records passed every test that stays without `budget.py`. Two existing tests were extended, and the reviewer saw eight of the ten fail. A single wrong price is left to the comparison with `/lab-status` (next leaf), and the token fields of `murmuration usage` to release C, their first reader.
- After the acceptance: the long Haiku request became mostly cache, because a prompt length that ignored the cache still passed. Seen failing.
- Not guarded: a start slower than expected but still within `PENDING_TTL`.
- Not checked here: Windows, Linux, a live session.
