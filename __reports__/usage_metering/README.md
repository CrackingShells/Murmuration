# Usage metering

Counting tokens per request and per agent, and pricing them afterwards.

| Document | Version | Content |
|:--|:--|:--|
| [00-architecture_v1.md](00-architecture_v1.md) | v1, latest | Rust-only metering module: boundary, contracts, risks, settled decisions and the briefs of the four releases |
| [01-knowledge_transfer_v0.md](01-knowledge_transfer_v0.md) | v0 | Release A: results, differences from the brief, what release B needs to know |
| [02-knowledge_transfer_v0.md](02-knowledge_transfer_v0.md) | v0 | Release B: results, differences from the brief, what release C needs to know |
| [00-architecture_v0.md](00-architecture_v0.md) | v0, replaced | First proposal, with a Python and a Rust part |

**Status (2026-12-30):** release A (prices, recorded scenarios in CI) is out as 0.4.5. Its price scenarios were removed afterwards, because they only pinned the price table (see the knowledge transfer). Release B (budget hook in Rust only) is in review as [pull request 16](https://github.com/CrackingShells/Murmuration/pull/16). Releases C (tokens as data) and D (price refresh, swap trial) follow in that order, each in its own session with its own plan and roadmap.
