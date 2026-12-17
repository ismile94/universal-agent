# Universal Agent — Safe, Damage-Free Uninstallation Prompt

Copy and paste everything below into any AI coding agent that can run shell commands in your repository to cleanly remove Universal Agent without harming your project files, custom rules, or config settings.

---

Safely uninstall **Universal Agent** from the current repository with **zero collateral damage** to user code, custom rules, or unrelated settings.

## Non-Negotiable Safety Guarantees
- **Never** delete or overwrite user-authored text in `AGENTS.md`, `CLAUDE.md`, `.claude/settings.json`, `.gemini/settings.json`, `.aider.conf.yml`, `.github/copilot-instructions.md`, `.agents/hooks.json`, or `.gitignore`.
- **Never** run `git reset`, `git checkout -- .`, `git clean`, `git commit`, or `git push`.
- **Never** delete `.agent/STATE.md`, `.agent/PITFALLS.md`, `.agent/DECISIONS.md`, or `.agent/PLAN.md` unless the user explicitly approves removing their personal/project notes.
- **Never** read or print secrets (`.env*`, keys, vaults, DBs).
- **Mandatory approval gate:** Always show the `--dry-run` removal plan first and wait for approval before modifying or deleting anything.

## Step 0 — Choose Removal Scope
If the user did not specify a scope, explain these three modes and ask which one they want (recommend **Mode B** for a normal full uninstall):
- **Mode A — Rules & Hooks Only (`uninstall`):** removes the Universal Agent block from `AGENTS.md`, Universal Agent hooks/deny entries from `.claude/settings.json`, and the managed `.claude/agents/ua-explorer.md`. Keeps `scripts/`, adapter pointers, and `.agent/`.
- **Mode B — Full Package Removal (`uninstall --all`, recommended):** everything in Mode A **plus** removes `@AGENTS.md` from `CLAUDE.md`, `AGENTS.md` from `.gemini/settings.json` `context.fileName`, `read: AGENTS.md` from `.aider.conf.yml`, the Universal Agent block from `.github/copilot-instructions.md`, `universal-v4-index` from `.agents/hooks.json`, and Universal Agent-managed files in `scripts/` (any user scripts in `scripts/` are untouched). Preserves `.agent/STATE.md`, `.agent/PITFALLS.md`, and `.gitignore`.
- **Mode C — Full Package + Runtime Cleanup (Mode B + optional cleanup):** everything in Mode B **plus** deletes generated runtime state (`.agent/index/`, `.agent/logs/`, `.agent/metrics.jsonl`), removes only the `# Universal Agent runtime state` lines from `.gitignore`, and removes now-empty directories (`scripts/`, `.claude/agents/`, `.claude/`, `.gemini/`, `.agents/`). **Ask separately** before touching `.agent/STATE.md` or `.agent/PITFALLS.md`.

## Step 1 — Pre-Flight Audit (Read-Only)
1. **Detect working Python >= 3.9 (`<PY>`):**
   - Windows: prefer `py -3`, or `python`/`python3` skipping `WindowsApps` Store stubs.
   - macOS/Linux: prefer `python3`, then `python`.
2. **Capture baseline state:**
   - If `.git` exists, run `git status --short` and save the list of pre-existing modified/untracked files so they are never touched.
3. **Locate an up-to-date uninstaller (`<INSTALLER>`):**
   - Check if `scripts/ua_install.py` exists and supports `--all` (`<PY> scripts/ua_install.py uninstall --help`).
   - If `scripts/ua_install.py` is missing or is an older V4/V5.0 version without `--all`, clone `https://github.com/ismile94/universal-agent.git` into an **external temporary folder** (`$env:TEMP\universal-agent-uninstall` on Windows, `${TMPDIR:-/tmp}/universal-agent-uninstall` on macOS/Linux) and set `<INSTALLER>` to `<TEMP_PKG>/scripts/ua_install.py` (clean up `<TEMP_PKG>` after Step 3).
4. **Check for edge cases:**
   - Check whether `AGENTS.md` contains an unmarked legacy `# Universal Agent Rules V4` section (which older installs wrote without `<!-- universal-agent:begin/end -->` markers).
   - List any non-Universal-Agent files in `scripts/` or `.agent/` so they are explicitly marked as **preserved**.

## Step 2 — Dry-Run & Mandatory Approval Gate
1. Run the uninstaller dry-run:
   - Mode A: `<PY> <INSTALLER> uninstall --target . --dry-run`
   - Mode B / Mode C: `<PY> <INSTALLER> uninstall --target . --all --dry-run`
2. Present a clear summary to the user:
   - Every file/section that will be **deleted** vs **updated (merged)** vs **preserved**.
   - If Mode C was chosen, explicitly list the runtime artifacts (`.agent/index/`, `.agent/logs/`, `.agent/metrics.jsonl`), `.gitignore` lines, and empty folders to be removed, plus whether `.agent/STATE.md` / `.agent/PITFALLS.md` will be kept or removed.
   - If an unmarked legacy V4 `AGENTS.md` section was found, show the exact line range to be removed while keeping the rest of `AGENTS.md`.
3. **STOP and wait for explicit user approval before modifying or deleting anything.**

## Step 3 — Execute Approved Uninstall
After approval:
1. Run the approved command without `--dry-run`:
   - Mode A: `<PY> <INSTALLER> uninstall --target .`
   - Mode B / Mode C: `<PY> <INSTALLER> uninstall --target . --all`
2. If an unmarked legacy V4 section in `AGENTS.md` was approved for removal, remove only `# Universal Agent Rules V4` up to the next top-level `# ` heading (or EOF), and delete `AGENTS.md` only if empty afterward.
3. If Mode C was approved:
   - Remove `.agent/index/`, `.agent/logs/`, `.agent/metrics.jsonl` (only if present and not symlinks).
   - Remove `.agent/STATE.md` / `.agent/PITFALLS.md` **only** if explicitly approved; otherwise keep them. Delete `.agent/` only if it is completely empty.
   - In `.gitignore`, remove only `# Universal Agent runtime state` and the exact generated lines (`.agent/index/`, `.agent/logs/`, `.agent/metrics.jsonl`, `__pycache__/`, `*.pyc`) if added by Universal Agent, preserving all user `.gitignore` rules.
   - Remove `scripts/`, `.claude/agents/`, `.claude/`, `.gemini/`, `.agents/`, `.github/` **only if completely empty**.
4. Delete any external temporary clone created in Step 1.

## Step 4 — Post-Uninstall Integrity Verification
1. Validate every surviving JSON file (`.claude/settings.json`, `.gemini/settings.json`, `.agents/hooks.json`) with `<PY> -m json.tool <file>` (without printing sensitive values) to verify valid JSON syntax.
2. Verify no leftover `ua_claude_hook.py`, `index_hook.py`, or `universal-agent:begin` markers remain in active config files.
3. If `.git` exists, run `git status --short` and `git diff --stat` to confirm no unrelated project code was modified.
4. Report a final summary table (`REMOVED / UPDATED / PRESERVED / SKIPPED / WARN`) and confirm nothing was committed or pushed.
