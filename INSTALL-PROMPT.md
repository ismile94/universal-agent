# Universal Agent V5.1 — Safe Installation & Upgrade Prompt

Copy and paste everything below into any AI coding agent that can run shell commands in your repository (Claude Code, Codex, Cursor, Windsurf, Cline, Gemini CLI, Antigravity, etc.).

---

Install or upgrade **Universal Agent V5.1** in the current repository using the supplied package files (never regenerate, paraphrase, or rewrite `scripts/*.py` with AI). The package lives at `<PACKAGE_PATH>` (if `<PACKAGE_PATH>` is not provided or is a GitHub URL, see Step 1).

## Non-Negotiable Safety Rules
- **Never** read, print, log, commit, or transmit secrets (`.env*`, keys, certificates, vaults, databases, credentials).
- **Never** run `git init`, `git commit`, `git push`, `git reset`, `git stash`, or modify unrelated application code.
- **Never** write any file before showing the `--dry-run` plan and receiving explicit user approval.
- Existing `AGENTS.md`, `CLAUDE.md`, `.claude/settings.json`, `.gemini/settings.json`, `.aider.conf.yml`, and `.gitignore` must be **merged**, never overwritten.

## Step 0 — Environment & Existing Setup Audit
1. **Detect OS and a working Python >= 3.9 launcher (`<PY>`):**
   - On Windows, test `py -3`, `python`, and `python3`, **skipping** any `WindowsApps` Microsoft Store stub. Prefer `py -3` when available.
   - On macOS/Linux, test `python3` first, then `python`.
   - Verify `<PY> -c "import sys; assert sys.version_info >= (3, 9)"`. If Python >= 3.9 is missing, stop and report the gap.
2. **Inspect the workspace (read-only):**
   - Check whether `.git` exists (works identically in Git and non-Git workspaces — never run `git init`).
   - Check for existing files: `AGENTS.md` (including whether a legacy `# Universal Agent Rules V4` section is present), `CLAUDE.md`, `.claude/settings.json`, `.gemini/settings.json`, `.aider.conf.yml`, `.agents/hooks.json`, `.github/copilot-instructions.md`, and `.agent/STATE.md`.

## Step 1 — Acquire Package Outside the Project
- If `<PACKAGE_PATH>` is already a local path containing `scripts/ua_install.py`, use it directly.
- Otherwise, clone `https://github.com/ismile94/universal-agent.git` into an **external temporary directory** (never inside the current repository):
  - Windows PowerShell: `git clone --depth 1 https://github.com/ismile94/universal-agent.git "$env:TEMP\universal-agent-pkg"`
  - macOS / Linux: `git clone --depth 1 https://github.com/ismile94/universal-agent.git "${TMPDIR:-/tmp}/universal-agent-pkg"`
- Set `<PACKAGE_PATH>` to that temporary folder and mark it for cleanup in Step 4.

## Step 2 — Profile & Agent Selection
- Use `--profile standard --agents all` by default unless the user requested otherwise:
  - `minimal`: scripts + `AGENTS.md` block + per-agent pointers (no hooks; nothing runs automatically).
  - `standard` *(default)*: + portable Claude Code `SessionStart` hook (syncs index & prints `.agent/STATE.md` / `.agent/PITFALLS.md`) + read-only `ua-explorer` subagent.
  - `strict`: + opt-in `read-guard` (blocks whole-file Reads > 40 KB without `offset`/`limit`) + `permissions.deny` for secrets/lockfiles/generated code.
- Only pass `copilot-chat` in `--agents` (e.g. `--agents all,copilot-chat`) if the user uses VS Code Copilot Chat (note: Zed reads `.github/copilot-instructions.md` before `AGENTS.md`).
- If the user's intent on profile or agents is ambiguous, ask before applying.

## Step 3 — Dry-Run & Mandatory Approval Gate
1. Run:
   ```text
   <PY> <PACKAGE_PATH>/scripts/ua_install.py install --target . --profile <PROFILE> --agents <AGENTS> --dry-run
   ```
   *(Add `--with-tests` only if the user wants the Universal Agent unit test suite copied into `scripts/`.)*
2. Present to the user:
   - Detected OS, `<PY>` command, and workspace mode (`git` or `filesystem`).
   - Exact `--dry-run` file plan (which files will be `create`d vs `update`d/merged).
   - Explicitly highlight if a legacy **V4 -> V5 upgrade** was detected (`replacing the legacy "Universal Agent Rules V4" section`), or if `ua_install.py` flagged invalid JSON or an existing `.aider.conf.yml` `read:` key for manual handling.
3. **STOP and wait for explicit user approval before writing anything.**

## Step 4 — Apply, Index, Baseline & Verify
After approval:
1. Run the exact approved command without `--dry-run`:
   ```text
   <PY> <PACKAGE_PATH>/scripts/ua_install.py install --target . --profile <PROFILE> --agents <AGENTS>
   ```
2. Initialize and verify using the newly installed project scripts:
   ```text
   <PY> scripts/project_index.py rebuild
   <PY> scripts/project_index.py checkpoint
   <PY> scripts/ua_install.py doctor
   <PY> scripts/ab_measure.py microbench --format markdown
   ```
   *(If `doctor` warns about an unused agent pointer like Gemini CLI or Aider that the user does not use, note it clearly without treating it as a failure.)*
3. If you cloned `<PACKAGE_PATH>` into a temporary directory in Step 1, delete that temporary directory now.

## Step 5 — Final Report
Report concisely:
1. Capability checklist (`PASS` / `FIXED` / `WARN` / `FAILED` / `UNTESTED` / `LIMITATION`):
   - `python` detection & OS compatibility
   - `install` (merge/upgrade idempotency)
   - `project_index.py` (`rebuild` + `checkpoint` file & symbol counts)
   - `ua_install.py doctor` status
   - `ab_measure.py microbench` offline structural compression baseline (include the Markdown summary)
   - Hooks / agent adapters (note any live-agent behavior not exercised)
   - Secrets & traversal exclusion check
2. Complete list of created or modified files in the target repository.
3. Confirmation that nothing was committed, pushed, or altered outside the plan.
