# Review counting

**Goal**: Find a request counted twice, missed or repriced, or a stored file misread, before the reference is deleted.
**Pre-conditions**:
- [ ] `rust_hook` is merged into the release branch
**Success Gates**:
- ⬜ Local transcripts replayed through both hooks, whole and in pieces; every difference is explained
- ⬜ The reviewer accepts on correctness: double or missed requests, resume after damage, agent state across the upgrade, unreadable values
- ⬜ The reviewer accepts on fit: duplicates, leftovers, unused code, a simpler shape, tests that are not guards
**References**: [R01 §8](../../../../__reports__/usage_metering/00-architecture_v1.md) — replay as a one-off; [design](../../design_and_baseline.md) — delegated cases

## Step 1: Replay and attack
**Goal**: An independent verdict by an agent that wrote none of it.
**Implementation Logic**:
Start from `__instrumenta__/hook_replay_equiv.py` in a scratch folder. Only totals are written down: no transcript, path or excerpt enters the repository. Findings go back to the implementer; the reviewer checks the fix. The verdict and the totals are noted here.
**Deliverables**: this file (verdict and replay totals)
**Consistency Checks**: `python3 -I scripts/golden_hooks.py --check` (expected: PASS)
**Commit**: `rdm(usage_metering_b): record the counting review`
