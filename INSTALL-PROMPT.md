Install or upgrade Universal Agent V5.1 in the current repository using the official package files from https://github.com/ismile94/universal-agent.git (never regenerate, paraphrase, or rewrite any file in scripts/ with AI).

Autonomous Execution Directive:
- Execute every shell command (PowerShell, cmd, bash, or zsh) yourself using your terminal or command tool.
- Never tell me to run git, python, py -3, upgrade, index, or verification commands manually.
- Only stop to ask me if you have no command-execution tool, if Python >= 3.9 is missing, if GitHub is unreachable with no local folder provided, if a config file has invalid JSON that requires a decision, or at the single dry-run approval gate below (unless I explicitly told you to proceed without waiting).

Non-Negotiable Safety Rules:
- Never read, print, log, commit, or transmit secrets (.env files, keys, certificates, vaults, databases, credentials).
- Never run git init, git commit, git push, git reset, git stash, or modify unrelated application code.
- Never write any project file before showing me the --dry-run plan and receiving my approval (unless I already asked you to auto-approve).
- Existing AGENTS.md, CLAUDE.md, .claude/settings.json, .gemini/settings.json, .aider.conf.yml, .agents/hooks.json, and .gitignore must be merged or upgraded in place, never overwritten.

Step 0 — Environment & Existing Install Audit (Read-Only):
1. Detect the operating system and find a working Python >= 3.9 command yourself:
   - On Windows, test `py -3`, `python`, and `python3`, skipping any `WindowsApps` Microsoft Store stub. Prefer `py -3` when available.
   - On macOS or Linux, test `python3` first, then `python`.
   - Verify the chosen Python command passes `import sys; assert sys.version_info >= (3, 9)`. If Python >= 3.9 is missing, stop and report that requirement.
2. Inspect the current directory without modifying anything:
   - Note whether `.git` exists (Universal Agent works identically in Git and non-Git workspaces; never run `git init`).
   - Detect any existing V4, V5.0, or V5.0.1 installation: check `AGENTS.md` (including any legacy `# Universal Agent Rules V4` section or `universal-agent:begin` block), `scripts/project_index.py`, `CLAUDE.md`, `.claude/settings.json` (including legacy `$CLAUDE_PROJECT_DIR` hooks), `.gemini/settings.json`, `.aider.conf.yml`, `.agents/hooks.json`, `.github/copilot-instructions.md`, `.agent/index/INDEX.json` (e.g. legacy `version: 3`), and `.agent/STATE.md` / `.agent/PITFALLS.md`.

Step 1 — Acquire the Package Externally:
- If I already specified a local package folder in this conversation that contains `scripts/ua_install.py`, use that folder.
- Otherwise, clone `https://github.com/ismile94/universal-agent.git` yourself into a temporary folder strictly outside this repository (remove any stale temp folder of the same name first):
  - Windows PowerShell: `if (Test-Path "$env:TEMP\universal-agent-pkg") { Remove-Item -Recurse -Force "$env:TEMP\universal-agent-pkg" }; git clone --depth 1 https://github.com/ismile94/universal-agent.git "$env:TEMP\universal-agent-pkg"`
  - Windows cmd: `if exist "%TEMP%\universal-agent-pkg" rmdir /s /q "%TEMP%\universal-agent-pkg" && git clone --depth 1 https://github.com/ismile94/universal-agent.git "%TEMP%\universal-agent-pkg"`
  - macOS / Linux: `rm -rf "${TMPDIR:-/tmp}/universal-agent-pkg" && git clone --depth 1 https://github.com/ismile94/universal-agent.git "${TMPDIR:-/tmp}/universal-agent-pkg"`
- If GitHub is unreachable and no local package folder was provided, stop and ask me for a local checkout path.

Step 2 — Profile, Agent Selection & Automatic V4/V5 Upgrade Handling:
- Use `--profile standard --agents all` by default unless I explicitly requested `minimal`, `strict`, `--with-tests`, or specific agents in my message:
  - `minimal`: scripts + `AGENTS.md` block + per-agent pointers (no hooks; nothing runs automatically).
  - `standard` (default): + portable Claude Code `SessionStart` hook (syncs index & prints `.agent/STATE.md` / `.agent/PITFALLS.md`) + read-only `ua-explorer` subagent.
  - `strict`: + opt-in `read-guard` (blocks whole-file Reads > 40 KB without `offset`/`limit`) + `permissions.deny` for secrets/lockfiles/generated code.
- Only include `copilot-chat` in `--agents` (for example `--agents all,copilot-chat`) if I specifically asked for VS Code Copilot Chat (note that Zed reads `.github/copilot-instructions.md` before `AGENTS.md`).
- When an older V4, V5.0, or V5.0.1 installation is detected, let `ua_install.py install` upgrade everything automatically in place: it replaces the legacy `# Universal Agent Rules V4` section in `AGENTS.md` while keeping all user rules, refreshes all `scripts/` (and existing test files), upgrades Claude and Antigravity hooks to cross-platform portable syntax, and preserves `.agent/STATE.md` and `.agent/PITFALLS.md`.

Step 3 — Dry-Run & Single Approval Gate:
1. Using your detected Python command and the external package path, run:
   `ua_install.py install --target . --profile standard --agents all --dry-run`
   (substituting any profile, agent list, or `--with-tests` flag I requested).
2. Show me concisely:
   - Detected OS, Python command, workspace mode (`git` or `filesystem`), and whether this is a fresh install or an automatic upgrade (e.g. `V4 -> V5.1` or `V5.0 -> V5.1`).
   - Every file from the `--dry-run` output that will be created, upgraded, or merged.
   - Any warning if `ua_install.py` skipped invalid JSON or an existing `.aider.conf.yml` `read:` key.
3. STOP and ask only for my approval to apply (never ask me to run any command myself). If I already instructed you to apply without waiting, proceed straight to Step 4.

Step 4 — Apply, Rebuild Index, Baseline & Verify (Run Everything Yourself):
1. Run the exact approved `ua_install.py install` command without `--dry-run`.
2. Run all four commands yourself in order using the newly installed `scripts/` and the same Python command:
   - `scripts/project_index.py rebuild` (upgrades any legacy V3 index to V4 schema automatically)
   - `scripts/project_index.py checkpoint`
   - `scripts/ua_install.py doctor`
   - `scripts/ab_measure.py microbench --format markdown`
   (If `doctor` warns about an unused agent config such as Gemini CLI or Aider that is not relevant here, note it clearly without treating it as a failure.)
3. Delete the temporary clone folder created in Step 1.

Step 5 — Final Report:
Summarize the result concisely:
1. Capability status (`PASS`, `FIXED`, `WARN`, `FAILED`, `UNTESTED`, or `LIMITATION`) for: Python/OS detection, install or V4/V5 upgrade, `project_index.py` file and symbol counts, `doctor` check, `microbench` baseline (include the Markdown table), hooks/adapters, and secrets/traversal exclusion.
2. Every file created or updated in this repository, confirming `.agent/STATE.md`, `.agent/PITFALLS.md`, and existing user rules were preserved.
3. Confirmation that nothing was committed, pushed, or altered outside the approved plan.
