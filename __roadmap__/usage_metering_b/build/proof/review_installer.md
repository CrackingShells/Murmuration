# Review installer

**Goal**: Find a way to install a wrong binary, to lose budgets silently, or to break an older session.
**Pre-conditions**:
- [x] `installer` is merged into the release branch
**Success Gates**:
- ✅ The reviewer accepts on correctness: 0.4.5 and new version installing in turn, wrong binary that passes the check, damaged or missing files, a binary that cannot start, a held file on Windows
- ✅ The reviewer accepts on fit: duplicates, leftovers, unused code, a simpler shape, tests that are not guards
**References**: [R01 §6](../../../../__reports__/usage_metering/00-architecture_v1.md) — new name, no fallback; [design](../../design_and_baseline.md) — installer

## Step 1: Attack the installation
**Goal**: An independent verdict by an agent that wrote none of it.
**Implementation Logic**:
In a scratch data folder, never the real one. Findings go back to the implementer; the reviewer checks the fix. The verdict is noted here.
**Deliverables**: this file (verdict)
**Consistency Checks**: `python3 -I plugins/murmuration-research/scripts/install_binary.py --selftest` (expected: PASS)
**Commit**: `rdm(usage_metering_b): record the installer review`

Verdict: refused twice, then accepted on correctness and fit.
- First refusal: the user never saw the message, a hanging binary was killed without one, and a missing `handback.py` gave a traceback. Fixed.
- Second refusal: where the old file cannot be replaced, the message promised budgets that a kept launcher does not enforce. Fixed.
- Left as they are: a stamp that cannot be written costs a good binary (true message); a hang of `--version` alone costs the binary until the next session; on Windows a hanging binary that started a child is killed at 10 s without a message.
- Not covered: how a live session shows `systemMessage`, x86-64 Linux, a full disk.
