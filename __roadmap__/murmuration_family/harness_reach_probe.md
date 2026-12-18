# Harness reach probe

**Goal**: A findings report says, per host, what a Murmuration plugin can rely on: manifest keys, hooks, subagent definitions, MCP, and how a new lead session can be started from a hand-off note.
**Pre-conditions**:
- [x] Architecture v0 §2 layer table written
**Success Gates**:
- ⬜ [static] `__reports__/murmuration_family/01-harness_reach_v0.md` has one row per host (Claude Code CLI, Claude desktop app, Codex, VS Code/Copilot, Cursor, Kiro) and one column per capability: plugin manifest and its extension key, hooks and their event names, subagent definitions, MCP config path, project-root reads, starting a new session from a note
- ⬜ [static] Every cell cites a documentation URL or a local experiment with its command, or says "not documented"; nothing is inferred without being labelled as inference
- ⬜ [static] The report ends with the consequences for `software_scaffold`, `lead_handoff` and `mcp_server`: which manifest keys to emit and which host gets a hooks adapter
**References**: [R01 §2](../../__reports__/murmuration_family/00-architecture_v0.md) — the layer table this probe fills; the `spawning-agent-plugins` skill and its references — what is already known about Claude Code, Codex and Agent Plugins 1.0 manifests

## Step 1: Read the documentation and write the findings
**Goal**: The per-host table exists with sources.
**Implementation Logic**:
1. Start from what `spawning-agent-plugins` already records (Agent Plugins 1.0 manifest whitelist; Codex `extensions["com.openai"]`), then read each host's current public docs. Use WebFetch or WebSearch; prefer primary documentation over blog posts.
2. Questions that decide design: does Codex run plugin hooks and with which events; does any host besides Claude Code define subagents from a plugin; where each host reads a plugin's MCP config; can a host start a fresh session with a given first message (CLI `claude -p`/`--resume`, desktop app sessions, Codex), which `lead_handoff` needs.
3. A local experiment only where docs are silent and it is cheap and harmless (for example `claude --help` output). No installs, no accounts, no purchases.
4. Write the report with the `writing-reports` findings shape: table first, then one paragraph per consequence.
**Deliverables**: `__reports__/murmuration_family/01-harness_reach_v0.md` (host × capability table, sources, consequences)
**Consistency Checks**: `python3 -I -c "import re,sys; t=open('__reports__/murmuration_family/01-harness_reach_v0.md',encoding='utf-8').read(); hosts=['Claude Code','Codex','VS Code','Cursor','Kiro']; sys.exit(not all(h in t for h in hosts) or 'http' not in t)"` (expected: PASS)
**Commit**: `reports(murmuration_family): harness reach per host`
