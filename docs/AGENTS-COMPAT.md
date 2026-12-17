# Agent compatibility

Universal Agent keeps **one** rules file (`AGENTS.md`). Agents that read it natively need nothing else; the rest get a one-line pointer. Everything else (index, `quiet_run`, `outline`, `show`) is plain Python you or the agent run from the shell, so it works with any agent that can run commands.

Sources: vendor documentation and a community compatibility matrix last verified 2026-06-14. Agent behavior changes fast: run `python scripts/ua_install.py doctor` and open an issue if a row is stale.

| Agent | How it gets the rules | What `install` does | Notes |
|---|---|---|---|
| Claude Code | `CLAUDE.md` containing `@AGENTS.md` (no native `AGENTS.md` support) | writes/updates `CLAUDE.md`; profile `standard` adds a `SessionStart` hook and the `ua-explorer` subagent in `.claude/` | hooks live in `.claude/settings.json`; `strict` adds the Read guard and `permissions.deny` |
| OpenAI Codex | native `AGENTS.md` | nothing | merges `AGENTS.md` files root-to-cwd; 32 KiB default cap |
| Cursor | native `AGENTS.md` | nothing | also reads `.cursor/rules` |
| GitHub Copilot coding agent | native `AGENTS.md` | nothing | |
| GitHub Copilot chat (VS Code) | experimental opt-in setting, or `.github/copilot-instructions.md` | `--agents copilot-chat` writes a pointer file | Zed reads that file before `AGENTS.md` |
| Gemini CLI | `GEMINI.md` by default; `AGENTS.md` after a setting | merges `context.fileName` into `.gemini/settings.json` | |
| Windsurf / Devin | native `AGENTS.md` | nothing | ~6k chars per rule file; the rules block is ~3.4 KB |
| Aider | not auto-loaded | writes `read: AGENTS.md` into `.aider.conf.yml` (or tells you what to add) | |
| Google Antigravity | `AGENTS.md` | copies `.agents/hooks.json` (SessionStart/Stop sync) if absent | hook format as shipped in V4 |
| Cline, Roo Code, Zed, Amp, opencode, Jules, JetBrains Junie, Warp, Factory, Augment, Kilo, goose | native `AGENTS.md` | nothing | Zed takes the first match of `.rules`, `.cursorrules`, `.windsurfrules`, `.clinerules`, copilot file, `AGENT.md`, then `AGENTS.md`: a stray vendor file shadows `AGENTS.md` (`doctor` warns) |
| Anything else that can run a shell | paste `AGENTS.md` into its instructions | nothing | run `sync`/`checkpoint` by hand |

## What is verified and what is not
Verified by the test suite in a throwaway repo (across Ubuntu, macOS, and Windows in CI): file merging and idempotency, JSON merge preserving your keys, `uninstall --all`, Windows Store Python stub avoidance, portable Python-evaluated hook commands executing under the native OS shell, `BrokenPipeError` handling, the indexer and `show`/`outline`.

**Not verified against the live agents** (I could not run them): the exact `.claude/settings.json` hook and `permissions.deny` schema in your installed Claude Code version, that exit code 2 from the Read guard is surfaced to the model, the Antigravity hook payload format, and the project-level path `.gemini/settings.json`. If one of these misbehaves, use `--profile minimal`; the rules and scripts work without any hook.
