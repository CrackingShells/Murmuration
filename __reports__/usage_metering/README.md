# Usage metering

Counting tokens per request and per agent, and pricing them afterwards.

| Document | Version | Content |
|:--|:--|:--|
| [00-architecture_v1.md](00-architecture_v1.md) | v1, latest | Rust-only metering module: boundary, contracts, risks, settled decisions and the briefs of the four releases |
| [01-knowledge_transfer_v0.md](01-knowledge_transfer_v0.md) | v0 | Release A: results, differences from the brief, what release B needs to know |
| [02-knowledge_transfer_v0.md](02-knowledge_transfer_v0.md) | v0 | Release B: results, differences from the brief, what release C needs to know |
| [03-design_release_c_v0.md](03-design_release_c_v0.md) | v0 | Release C: how it lands in the existing code (reuse, change, delete), in two parts C1 and C2 |
| [04-knowledge_transfer_v0.md](04-knowledge_transfer_v0.md) | v0 | Release C1: results, where the map was left, limits, what C2 and release D need to know |
| [05-knowledge_transfer_v0.md](05-knowledge_transfer_v0.md) | v0 | Release C2: results, where the map was left, limits, an open question on the output estimate, what release D needs to know |
| [00-architecture_v0.md](00-architecture_v0.md) | v0, replaced | First proposal, with a Python and a Rust part |

**Status (2027-01-01):** release A (prices, recorded scenarios in CI) is out as 0.4.5. Its price scenarios were removed afterwards, because they only pinned the price table (see the knowledge transfer). Release B (budget hook in Rust only) is out as 0.5.0. Release C (tokens as data) is built in two parts, C1 then C2, each with its own session, roadmap and pull request. C1 is out as 0.6.0. C2 is built on `feat/usage-metering-c2` and not merged. Release D (price refresh, swap trial) follows C2 and starts from note 05.
