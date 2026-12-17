# Hand-off procedure

Read this when `lead.continuity` is `handoff` and the budget hook's notice arrives.

The hook sends one notice per session when your context reaches `lead.handoff_at`. When it comes:

1. Park the step in hand: finish it, or leave it at a state you can describe in one line.
2. Write the note: `python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/handoff.py" write --goal ... --decision ...
   --constraint ... --done ... --find "<query> | <path>"` (each option repeats). Name the roadmap as one
   more pointer, by its folder or by a query, e.g. `--find "the roadmap of this project | docs/roadmap"`. It adds the
   open leaves, open reviews and the agent registry from the files, and says what does not exist yet. Follow `brief-contract`:
   colgrep pointers instead of file lists; `--artefact` and `--contract` name the only files it may
   mention; a note that names others is refused, not written.
   The decisions of the latest earlier note are carried forward under "Carried from <note>", once each;
   `--no-carry` drops them. When the registry is too long to read whole, the note says so: its open reviews
   are then unknown, never "none". The file rule applies to what you type, not to names read from state.
3. Print the start command: `handoff.py start`. It prints the first message and, per host, the command
   or the link that starts a new session from the note, and runs nothing. Give it to the person. Do not
   delete this session's worktrees, registry or reviews: the successor needs them.
4. Stop dispatching. Tell the person the note's path and wait; the new lead takes over.

Log lines in `<store>/harness.jsonl`, stable for the ledger:

| event | written by | fields |
|:--|:--|:--|
| `handoff` | the budget hook | `session_id`, `context_tokens` (the lead's latest context size), `handoff_at`, `continuity` (`"handoff"`), `t` |
| `handoff_misconfigured` | the budget hook | `session_id`, `continuity` (`"handoff"`), `missing` (`"lead.handoff_at"`); once per session, when hand-off is asked for with no valid threshold: no notice comes, and this line says why |
| `restart` | `handoff.py start` | `host` (`claude`, `codex`, `kiro`, `desktop`, `vscode` or `unknown`), `note` (project-relative), `brief_tokens` (characters / 4), `brief_files` (files the note names), `started` (true only after `--run`), `t` |

`handoff.py start --run` starts the new session only with the argv the person set in
`MURMURATION_HANDOFF_COMMAND` (a JSON list, `{message}` replaced by the first message). Nothing else runs.

If the context is compacted before you hand off, the SessionStart `compact` brief reloads the open leaves, open
reviews and registry, and names the latest note under `<store>/handoffs/` with its pointers, the roadmap among them, when there is one. Decisions are
recorded in that note; a compaction before any note keeps them only in the compaction summary.
