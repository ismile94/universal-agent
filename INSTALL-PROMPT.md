Install or upgrade Universal Agent V5.1 in the current repository using the official package files from https://github.com/ismile94/universal-agent.git (never regenerate, paraphrase, or rewrite any file in scripts/ with AI).

Non-Negotiable Safety Rules:
- Never read, print, log, commit, or transmit secrets (.env files, keys, certificates, vaults, databases, credentials).
- Never run git init, git commit, git push, git reset, git stash, or modify unrelated application code.
- Never write any file before showing me the --dry-run plan and receiving my explicit approval.
- Existing AGENTS.md, CLAUDE.md, .claude/settings.json, .gemini/settings.json, .aider.conf.yml, and .gitignore must be merged, never overwritten.

Step 0 — Environment & Workspace Audit (Read-Only):
1. Detect the operating system and find a working Python >= 3.9 command:
   - On Windows, test `py -3`, `python`, and `python3`, skipping any `WindowsApps` Microsoft Store stub. Prefer `py -3` when available.
   - On macOS or Linux, test `python3` first, then `python`.
   - Verify the chosen Python command passes `import sys; assert sys.version_info >= (3, 9)`. If Python >= 3.9 is missing, stop and report that requirement.
2. Inspect the current directory without modifying anything:
   - Note whether `.git` exists (Universal Agent works identically in Git and non-Git workspaces; never run `git init`).
   - Check for existing `AGENTS.md` (including whether a legacy `# Universal Agent Rules V4` section is present), `CLAUDE.md`, `.claude/settings.json`, `.gemini/settings.json`, `.aider.conf.yml`, `.agents/hooks.json`, `.github/copilot-instructions.md`, and `.agent/STATE.md`.

Step 1 — Acquire the Package Externally:
- If I already specified a local package folder in this conversation that contains `scripts/ua_install.py`, use that folder.
- Otherwise, clone `https://github.com/ismile94/universal-agent.git` into a temporary folder strictly outside this repository (remove any stale temp folder of the same name first):
  - Windows PowerShell: `git clone --depth 1 https://github.com/ismile94/universal-agent.git "$env:TEMP\universal-agent-pkg"`
  - macOS / Linux: `git clone --depth 1 https://github.com/ismile94/universal-agent.git "${TMPDIR:-/tmp}/universal-agent-pkg"`
- If GitHub is unreachable and no local package folder was provided, stop and ask me for a local checkout path.

Step 2 — Profile & Agent Selection:
- Use `--profile standard --agents all` by default unless I explicitly requested `minimal`, `strict`, `--with-tests`, or specific agents in my message:
  - `minimal`: scripts + `AGENTS.md` block + per-agent pointers (no hooks; nothing runs automatically).
  - `standard` (default): + portable Claude Code `SessionStart` hook (syncs index & prints `.agent/STATE.md` / `.agent/PITFALLS.md`) + read-only `ua-explorer` subagent.
  - `strict`: + opt-in `read-guard` (blocks whole-file Reads > 40 KB without `offset`/`limit`) + `permissions.deny` for secrets/lockfiles/generated code.
- Only include `copilot-chat` in `--agents` (for example `--agents all,copilot-chat`) if I specifically asked for VS Code Copilot Chat (note that Zed reads `.github/copilot-instructions.md` before `AGENTS.md`).

Step 3 — Dry-Run & Mandatory Approval Gate:
1. Using the detected Python command and the external package path, run:
   `ua_install.py install --target . --profile standard --agents all --dry-run`
   (substituting any profile, agent list, or `--with-tests` flag I requested).
2. Show me:
   - Detected OS, Python command, and workspace mode (`git` or `filesystem`).
   - The full `--dry-run` output (every file to be created or merged/updated).
   - Explicitly warn me if a legacy V4-to-V5 upgrade was detected (`replacing the legacy "Universal Agent Rules V4" section`), or if `ua_install.py` skipped invalid JSON or an existing `.aider.conf.yml` `read:` key for manual handling.
3. STOP and wait for my explicit approval before writing anything.

Step 4 — Apply, Index, Baseline & Verify (After Approval):
1. Run the exact approved `ua_install.py install` command without `--dry-run`.
2. Run these four commands in order using the newly installed `scripts/` and the same Python command:
   - `scripts/project_index.py rebuild`
   - `scripts/project_index.py checkpoint`
   - `scripts/ua_install.py doctor`
   - `scripts/ab_measure.py microbench --format markdown`
   (If `doctor` warns about an unused agent config such as Gemini CLI or Aider that is not relevant here, note it clearly without treating it as a failure.)
3. Delete the temporary clone folder created in Step 1.

Step 5 — Final Report:
Summarize the result concisely:
1. Capability status (`PASS`, `FIXED`, `WARN`, `FAILED`, `UNTESTED`, or `LIMITATION`) for: Python/OS detection, installer merge/upgrade, `project_index.py` file and symbol counts, `doctor` check, `microbench` baseline (include the Markdown table), hooks/adapters, and secrets/traversal exclusion.
2. Every file created or modified in this repository.
3. Confirmation that nothing was committed, pushed, or altered outside the approved plan.
