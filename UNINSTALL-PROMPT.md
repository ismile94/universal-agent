Safely uninstall Universal Agent from the current repository with zero collateral damage to user code, custom rules, or unrelated configuration settings.

Autonomous Execution Directive:
- Execute every shell command (PowerShell, cmd, bash, or zsh) yourself using your terminal or command tool.
- Never tell me to run git, python, py -3, uninstall, or verification commands manually.
- Only stop to ask me if you have no command-execution tool, if Python >= 3.9 is missing, if an external download is needed while GitHub is unreachable, or at the single dry-run approval gate below.

Non-Negotiable Safety Guarantees:
- Never delete or overwrite user-authored text in AGENTS.md, CLAUDE.md, .claude/settings.json, .gemini/settings.json, .aider.conf.yml, .github/copilot-instructions.md, .agents/hooks.json, or .gitignore.
- Never run git reset, git checkout -- ., git clean, git commit, or git push.
- Never delete .agent/STATE.md, .agent/PITFALLS.md, .agent/DECISIONS.md, or .agent/PLAN.md unless I explicitly approve removing those notes.
- Never read or print secrets (.env files, keys, certificates, vaults, databases).
- Always show the --dry-run removal plan first and wait for my explicit approval before modifying or deleting anything (unless I already instructed you to proceed without waiting).

Step 0 — Removal Scope:
- Default to Full Package Removal (`uninstall --all`) unless I explicitly asked for one of the other modes:
  - Mode A (Rules & Hooks Only — `uninstall` without `--all`): removes the Universal Agent block from `AGENTS.md`, Universal Agent hooks/deny entries from `.claude/settings.json`, and managed `.claude/agents/ua-explorer.md`, while leaving `scripts/`, adapter pointers, and `.agent/` in place.
  - Mode B (Full Package Removal — `uninstall --all`, default): Mode A plus removes `@AGENTS.md` from `CLAUDE.md`, `AGENTS.md` from `.gemini/settings.json` `context.fileName`, `read: AGENTS.md` from `.aider.conf.yml`, the Universal Agent block from `.github/copilot-instructions.md`, `universal-v4-index` from `.agents/hooks.json`, and Universal Agent-managed files inside `scripts/` (never touching user scripts). Preserves `.agent/STATE.md`, `.agent/PITFALLS.md`, and `.gitignore`.
  - Mode C (Full Package + Runtime Cleanup, only if I ask for runtime/gitignore cleanup): Mode B plus deletes generated `.agent/index/`, `.agent/logs/`, and `.agent/metrics.jsonl`, removes only the `# Universal Agent runtime state` block from `.gitignore`, and removes now-empty directories (`scripts/`, `.claude/agents/`, `.claude/`, `.gemini/`, `.agents/`, `.github/`) only if completely empty. Ask separately before touching `.agent/STATE.md` or `.agent/PITFALLS.md`.

Step 1 — Pre-Flight Audit (Read-Only):
1. Detect a working Python >= 3.9 command yourself:
   - Windows: prefer `py -3`, or `python`/`python3` skipping any `WindowsApps` Microsoft Store stub.
   - macOS or Linux: prefer `python3`, then `python`.
2. Capture baseline state:
   - If `.git` exists, run `git status --short` and keep track of pre-existing modified or untracked files so they remain untouched.
3. Locate an up-to-date uninstaller:
   - Check whether `scripts/ua_install.py` exists locally and supports `--all` (`scripts/ua_install.py uninstall --help`).
   - If `scripts/ua_install.py` is missing or is an older version without `--all`, clone `https://github.com/ismile94/universal-agent.git` yourself into a temporary folder strictly outside this repository (`$env:TEMP\universal-agent-uninstall` on Windows PowerShell, `%TEMP%\universal-agent-uninstall` on Windows cmd, `${TMPDIR:-/tmp}/universal-agent-uninstall` on macOS/Linux) and run its `scripts/ua_install.py` against `--target .` (clean up that temporary folder in Step 3).
4. Check for edge cases:
   - Check whether `AGENTS.md` contains an unmarked legacy `# Universal Agent Rules V4` section (older installs without `universal-agent:begin/end` markers).
   - List any non-Universal-Agent files inside `scripts/` or `.agent/` so they are explicitly marked as preserved.

Step 2 — Dry-Run & Mandatory Approval Gate:
1. Run the uninstaller yourself with `--dry-run` against `--target .` (passing `--all` for Mode B or Mode C).
2. Show me a clear plan listing:
   - Every file or section to be deleted, updated (merged), or preserved.
   - Any additional Mode C runtime cleanup (`.agent/index/`, `.agent/logs/`, `.agent/metrics.jsonl`), `.gitignore` lines, or empty folders, plus explicit confirmation of whether `.agent/STATE.md` and `.agent/PITFALLS.md` stay preserved.
   - Exact line range of any unmarked legacy V4 section in `AGENTS.md` to be removed while keeping surrounding user rules.
3. STOP and ask only for my approval before modifying or deleting anything (never ask me to run commands manually).

Step 3 — Execute Approved Uninstall (Run Everything Yourself):
1. Run the exact approved `ua_install.py uninstall` command without `--dry-run`.
2. If removing an unmarked legacy V4 section in `AGENTS.md` was approved, remove only `# Universal Agent Rules V4` up to the next top-level `# ` heading (or EOF), and delete `AGENTS.md` only if empty afterward.
3. If Mode C was approved:
   - Delete `.agent/index/`, `.agent/logs/`, and `.agent/metrics.jsonl` (only if present and not symlinks).
   - Delete `.agent/STATE.md` or `.agent/PITFALLS.md` only if explicitly approved; otherwise preserve them. Delete `.agent/` only if completely empty.
   - In `.gitignore`, remove only `# Universal Agent runtime state` and its generated lines (`.agent/index/`, `.agent/logs/`, `.agent/metrics.jsonl`, `__pycache__/`, `*.pyc`), keeping all user `.gitignore` rules intact.
   - Delete `scripts/`, `.claude/agents/`, `.claude/`, `.gemini/`, `.agents/`, or `.github/` only if completely empty.
4. Delete any external temporary clone created in Step 1.

Step 4 — Post-Uninstall Integrity Verification (Run Everything Yourself):
1. Validate every surviving JSON configuration file (`.claude/settings.json`, `.gemini/settings.json`, `.agents/hooks.json`) using `python -m json.tool` (without printing sensitive contents) to confirm valid JSON syntax.
2. Confirm no leftover `ua_claude_hook.py`, `index_hook.py`, or `universal-agent:begin` markers remain in active configuration files.
3. If `.git` exists, run `git status --short` and `git diff --stat` to verify zero application code or unrelated files were modified.
4. Report the outcome (`REMOVED`, `UPDATED`, `PRESERVED`, `SKIPPED`, `WARN`) and confirm nothing was committed or pushed.
