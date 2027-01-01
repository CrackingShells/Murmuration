# Read for reuse and cost

**Goal**: The branch leaves no duplicate, no leftover and no repeated work.
**Pre-conditions**:
- [x] `lab_status_and_boundary` is merged
**Success Gates**:
- ✅ `[static]` Every finding is fixed or answered with evidence
**References**: [R03 §4 C2](../../../../__reports__/usage_metering/03-design_release_c_v0.md) — the contract

## Step 1: Read the whole branch
**Goal**: The next person builds on less code, not more.
**Implementation Logic**:
Duplicates, leftovers of failed attempts, unused code, work repeated on each hook call, new helpers where one existed, tests that name no future mistake, text that describes the old behaviour, the institute gateway's name or models in public files.

Result 1: done, at `73e4323`. Nothing that must be fixed. By reading, the hook opens no further file on an agent; on the main thread each tool batch adds a few stats and two small reads (the endpoint note, and the global policy file when there is one).

| Finding | Answer |
|:--|:--|
| `--since` with `--folder` has no caller and its own parser | Removed |
| Four fields per session that nothing reads | Removed |
| `lab_roots` has one caller and an unused default | Now an expression there |
| The hook tests the store folder twice on the main thread | Once |
| R03 said that the endpoint is noted once per session | Corrected: again when it changes |
| `EXEMPT` of the boundary check is empty | Kept: R03 section 8, decision 4 defines it |

A first query peaks at 159 MB on a project of this machine and a later one at 10 MB; not worth a change. Before the reviews, the boundary check was found to skip a whole file after a test-only import, and was fixed (`5a86556`).
**Deliverables**: this file
**Consistency Checks**: `! grep -q '^Result 1: pending' __roadmap__/usage_metering_c2/reports/review/review_reuse_and_cost.md` (expected: PASS)
**Commit**: `rdm(usage_metering_c2): record the review of reuse and cost`
