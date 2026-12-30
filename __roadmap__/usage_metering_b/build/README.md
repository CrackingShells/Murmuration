# Build

## Context
Follows the design leaf. Two implementers work side by side on different files: one in `core/rust/`, one on the installer and what names the installed binary.

## Goal
The binary needs no Python for budgets, and an installer that puts it in place under its new name.

## Pre-conditions
- [ ] `design_and_baseline.md` is done: the interface, the delegated cases and the inventory are fixed

## Success Gates
- ✅ `cargo test --manifest-path core/rust/Cargo.toml` passes
- ✅ `python3 -I scripts/golden_hooks.py --check` reports 0 differences with unedited recorded files
- ✅ Both leaves are merged and I have read their joint diff as one change

## Status
```mermaid
graph TD
    rust_hook[Rust hook]:::inprogress
    installer[Installer]:::inprogress
    proof[Proof]:::planned
    classDef done       fill:#166534,color:#bbf7d0
    classDef inprogress fill:#854d0e,color:#fef08a
    classDef planned    fill:#374151,color:#e5e7eb
    classDef amendment  fill:#1e3a5f,color:#bfdbfe
    classDef blocked    fill:#7f1d1d,color:#fecaca
```

## Nodes
| Node | Type | Status |
|:-----|:-----|:-------|
| `rust_hook.md` | 📄 Leaf Task | 🔄 In Progress |
| `installer.md` | 📄 Leaf Task | 🔄 In Progress |
| `proof/` | 📁 Directory | ⬜ Planned |

## Amendment Log
| ID | Date | Source | Nodes Added | Rationale |
|:---|:-----|:-------|:------------|:----------|

## Progress
| Node | Branch | Commits | Notes |
|:-----|:-------|:--------|:------|
