# Murmuration family: harness reach v0

Date: 2026-12-17. Leaf: [`harness_reach_probe`](../../__roadmap__/murmuration_family/harness_reach_probe.md).
Informs [architecture v0 §2](00-architecture_v0.md). Method: the `spawning-agent-plugins` skill (1.2.0)
for what was already known, then current public docs read on 2026-12-17, plus two local probes
(`claude --version` = 2.1.316 and `claude --help`; `codex --version` = 0.166.0 and `codex --help`,
`codex exec --help`). Nothing was installed or signed in. "Inference" labels a conclusion no page states.
"Not documented" means the pages read do not say; it does not mean the feature is absent.

## Findings

Three results decide the design:
1. **Codex runs plugin hooks, with caveats.** Bundled hooks load from `hooks/hooks.json`, or from
   `extensions["com.openai"].hooks` when set. They run only after the user reviews and trusts them in
   `/hooks`, and again after every change to the hook or its scripts. Only `command` and `mcp_tool` handlers run.
2. **Starting a new session from a note works headlessly on Claude Code, Codex and Kiro CLI, and by link on VS Code.**
   The Claude desktop app and the Claude Code `claude-cli://` link only prefill the prompt box; a human presses send.
3. **Subagent definitions from a plugin are documented for Claude Code, VS Code (`*.agent.md`) and Cursor.**
   Codex, Kiro and the Agent Plugins 1.0 spec do not document it for plugins.

## Table (host x capability)

Abbreviations: AP1 = Agent Plugins 1.0 spec, CC = Claude Code. Sources are numbered in the list below the table.

| Host | Plugin manifest and extension key | Hooks and event names | Subagents from a plugin | MCP config path | Project-root reads | New session from a note |
|:--|:--|:--|:--|:--|:--|:--|
| **Claude Code CLI** | `.claude-plugin/plugin.json`; no reverse-DNS extension key. Unknown top-level keys are stripped with a validate warning; it has its own `metadata` object that CC does not read [1] | Yes, plugin `hooks/hooks.json` plus files named by the manifest `hooks` field. 35 events, including `SessionStart`, `SessionEnd`, `SubagentStart`, `SubagentStop`, `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `PreCompact`, `Stop`, `WorktreeRemove` [1][2] | Yes, `agents/*.md` (namespaced `plugin:agent`) or manifest `agents` [1] | `.mcp.json` at plugin root, or manifest `mcpServers` (path or inline) [1]. Placeholder `${CLAUDE_PLUGIN_ROOT}` [1] | Yes. `${CLAUDE_PROJECT_DIR}` is the project root [1]. The CLI works in cwd (inference; the docs read do not state cwd reads directly) | Yes. `claude "<prompt>"` starts interactive with a first message; `-p` is headless; `--resume`, `--continue`, `--fork-session`, `--bg` exist [local `claude --help`]. `claude-cli://open` deep link only prefills [3] |
| **Claude desktop app** | Same plugin format as the CLI. Plugins are installable from the app; not in WSL sessions; user and local-scope plugins are unavailable in cloud sessions [4] | Plugins can carry hooks [4]. Configuring hooks in the app: not documented on that page | Plugins can add agents [4]; subagents run inside sessions [4] | Connectors (MCP with a GUI); manual servers via the MCP docs; `.mcp.json` shown read-only; also `claude_desktop_config.json` [4] | Session working directory is the folder chosen in the app; `+ Add folder` mid-session [4] | Prefill only: `claude://code/new?q=<text>&folder=<path>`; the user must send, and a folder from a link triggers a confirmation dialog [5]. No headless start documented |
| **Codex (CLI 0.166.0 and desktop)** | Root `plugin.json` (AP1) is portable; `.codex-plugin/plugin.json` is a fallback when root `extensions["com.openai"]` is absent. Extension key `extensions["com.openai"]` with `apps`, `hooks`, `onboardingSkill`, `interface` [6] | Yes. 14 events: `SessionStart`, `SessionEnd`, `SubagentStart`, `SubagentStop`, `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PreCompact`, `PostCompact`, `UserPromptSubmit`, `Stop`, `PreModelRequest`, `PostModelRequest`, `Interrupt`. Default `hooks/hooks.json`; the `hooks` key overrides discovery. Trust required per hash. `command` and `mcp_tool` handlers only. Documented as supported for manually installed desktop plugins and not eligible for the public plugin directory [6][7] | Not documented for plugins [6]. Codex has subagent events and a `spawn_agent` tool name [7], and a `Subagents` docs page exists but was not readable (404 on the URL tried) | Root `mcp.json` (portable, needs `type` per server); the Codex scaffold uses `.mcp.json` [6]. Per-user servers in `~/.codex/config.toml` (inference from the `-c` help text) | Not documented on the pages read. Hook commands get `PLUGIN_ROOT`, `PLUGIN_DATA` and `CLAUDE_PLUGIN_*` aliases [7] | Yes. `codex [PROMPT]` interactive; `codex exec [PROMPT]` headless; `codex resume`, `fork`, `queue` [local `codex --help`]. A `codex://` link: not documented [8] |
| **VS Code / Copilot** | Root `plugin.json` (AP1, Copilot) or `.claude-plugin/plugin.json` (Claude) or `.plugin/plugin.json` (legacy). Extension key `extensions["com.github.copilot"]`, with components in a top-level `com.github.copilot/` folder [9][10] | Yes. AP1: `com.github.copilot/hooks/hooks.json`; Claude format: `hooks/hooks.json`; Copilot format: root `hooks.json`. Only `preToolUse` is named on the pages read; full event list is in an external Copilot hooks reference (not read) [9][10] | Yes. Custom agents in `com.github.copilot/agents/*.agent.md` (AP1 and Copilot format). Claude-format agent location not specified [10] | AP1: root `mcp.json`; Claude: root `.mcp.json` with `mcpServers`. Copilot-format filename not stated [10] | Not documented on the pages read | Link only: `vscode://GitHub.Copilot-Chat/chat?prompt=<encoded>` [11]. Whether the user must press send: not documented. `code chat` CLI: not documented |
| **Cursor** | `.cursor-plugin/plugin.json`; AP1 root `plugin.json` also accepted. No reverse-DNS key documented [12]. The Cursor docs URLs redirect to `docs.grok.com`; the page names the product "Grok Build" (see Open issues) | Plugins can ship command hooks only, in `hooks/hooks.json` or inline in the manifest. Events camelCase: `sessionStart`, `sessionEnd`, `preToolUse`, `postToolUse`, `postToolUseFailure`, `subagentStart`, `subagentStop`, `beforeShellExecution`, `afterShellExecution`, `beforeMCPExecution`, `afterMCPExecution`, `beforeReadFile`, `afterFileEdit`, `beforeSubmitPrompt`, `preCompact`, `stop`, `afterAgentResponse`, `afterAgentThought`, plus Tab events and `workspaceOpen`. It can also load Claude Code hooks via a third-party page, not read [12][13] | Yes, `agents/` in the plugin [12] | `mcp.json` at plugin root [12] | Project hooks file `<project-root>/.cursor/hooks.json`; project-root reads for rules: not documented on the pages read [13] | Not documented on the pages read |
| **Kiro** | No plugin concept on the Kiro docs index; "Powers" is the nearest feature [14]. The AP1 skill lists Kiro as a client; the Kiro docs contradict or are silent. Treat as unverified | `.kiro/hooks/<id>.json` (project) and `~/.kiro/hooks/` (global), `"version": "v1"`, triggers PascalCase including `PostFileSave`, `PreToolUse`, `PostToolUse`, `Stop` (full list on a page not read). Plugin or power delivery: not documented [15] | Custom agents and subagents in `.kiro/agents/`; shipping in a bundle: not documented [16] | Workspace `.kiro/settings/mcp.json`; user `~/.kiro/settings/mcp.json` [17] | `.kiro/` config is shared across surfaces [14]; project-root reads otherwise not documented | CLI yes: `kiro-cli chat --no-interactive "<prompt>"`, `--resume`, `--resume-id`, `--agent` [18]. IDE: not documented |

### Sources

[1] https://code.claude.com/docs/en/plugins-reference  [2] https://code.claude.com/docs/en/hooks  [3] https://code.claude.com/docs/en/deep-links (surfaced by search; page not read, summary from search result)
[4] https://code.claude.com/docs/en/desktop  [5] https://support.claude.com/en/articles/14729294-open-claude-desktop-with-a-link (search result summary; page not read)
[6] https://developers.openai.com/codex/plugins/build  [7] https://developers.openai.com/codex/hooks (redirects to learn.chatgpt.com/docs/hooks)
[8] https://learn.chatgpt.com/docs/plugins  [9] https://code.visualstudio.com/docs/copilot/customization/agent-plugins
[10] https://code.visualstudio.com/docs/agents/reference/agent-plugin-reference  [11] https://code.visualstudio.com/docs/copilot/chat/chat-sessions
[12] https://docs.grok.com/build/agents-window/reference/plugins  [13] https://docs.grok.com/build/agents-window/hooks
[14] https://kiro.dev/docs/  [15] https://kiro.dev/docs/hooks/  [16] https://kiro.dev/docs/custom-agents/subagents/
[17] https://kiro.dev/docs/mcp/configuration/  [18] https://kiro.dev/docs/cli/headless/
Also: https://agent-plugins.org/specification; the `spawning-agent-plugins` references `manifests.md` and `hooks.md`.

## Open issues for the lead

- **The AP1 whitelist read today differs from the decision.** The spec page now lists `$schema, name, displayName,
  version, description, author, homepage, repository, license, privacyPolicyUrl, termsOfServiceUrl, keywords,
  extensions`, requires `$schema`, says unknown top-level fields are "reported and ignored, not fatal", and names
  `hooks.json` beside `skills/` and `mcp.json` as component files. The decided whitelist (no `displayName`, no policy
  URLs, skills and MCP only) is a strict subset, so emitting it stays valid. The page was truncated at 100 000 of
  about 122 000 characters; re-read before relying on the hooks reading.
- **Cursor's docs now sit on `docs.grok.com`.** The redirect is server-supplied. The content matches Cursor's
  known plugin shape except the manifest path `.cursor-plugin/plugin.json`, but the product naming changed. Treat the
  Cursor row as medium confidence.
- **Contradiction on Cursor and Claude Code hooks.** The `spawning-agent-plugins` skill says Cursor imports hooks from
  `settings.json` files only, never from a plugin. The current page says plugins can ship command hooks. Prefer the
  page; the skill needs a correction.
- **Codex hook status is mixed.** The skill says Codex's own reference rejects the `hooks` key in validation; the
  current docs list `extensions["com.openai"].hooks` as a supported key. The restriction that remains is the
  desktop-only and directory-ineligible note [6].

## Consequences

**`software_scaffold`.** Emit three manifests from one spec, as the skill does: `.claude-plugin/plugin.json`
(Claude Code; may add `agents`, and `hooks` naming only per-event files) and the root `plugin.json` restricted to the
decided whitelist, with `extensions["com.openai"].hooks = "./hooks/hooks.json"` for Codex. Add `mcp.json` (AP1,
Codex) and `.claude-plugin/mcp.json` (placeholders only there). Put agents in `agents/*.md` for Claude Code only;
VS Code would need a duplicate `com.github.copilot/agents/*.agent.md`, which is deferred (inference: the role skill
is the portable fallback, as architecture §2 already says). Do not emit a `com.github.copilot` key until a VS Code
adapter leaf exists. Cursor reads root `mcp.json` and `hooks/hooks.json` and `agents/`; since those paths are shared
with the others, no extra file is needed (inference), but the Cursor manifest path `.cursor-plugin/plugin.json`
would be a fourth manifest and is not worth it for v0.

**`lead_handoff`.** A hand-off note can start a new lead session without a human on Claude Code
(`claude "<note>"` or `claude -p`), Codex (`codex "<note>"` or `codex exec`) and Kiro CLI (`kiro-cli chat --no-interactive`).
The desktop apps and the VS Code link only prefill (VS Code: whether sending is automatic is not documented), so for
those the hand-off ends with a note file plus a prefilled link the user sends. Write the note to a file in the project
and pass a short first message that names the file, which also works on every host that reads project-root files.
Prefer `--resume`/`resume` over a note when the same host continues (Claude Code, Codex, Kiro all document it).

**`mcp_server`.** One stdio server, pinned by a published artifact (no placeholders in `args`). Register it at the
plugin root as `mcp.json` (AP1, Codex portable format, VS Code, Cursor) and `.claude-plugin/mcp.json` (Claude Code).
Kiro reads `.kiro/settings/mcp.json`, outside any plugin, so a Kiro user must copy a snippet by hand (Kiro plugin
support is unverified). Since the server is the only layer every host reaches, the ledger, registry and cost model
must live there. Hooks need a host adapter on Claude Code (primary, 35 events) and Codex (second, the 14-event
subset: `SessionStart`, `SubagentStart/Stop`, `PreToolUse`, `PostToolUse`, `Stop`, `PreCompact`, with the trust
review as the install step the README must state). The hook binary reads the same JSON on both. Cursor and VS Code
hooks are optional later adapters; Kiro hooks are a separate file format and out of scope.
