# Universal Agent script contract (V5)

Read this only when installing, modifying, or debugging `scripts/`. Normal coding tasks need only the commands in `AGENTS.md`.

## `project_index.py` (Python 3.9+, stdlib only, offline)
`python scripts/project_index.py sync|check|rebuild|query|checkpoint|changed|summary|outline|show|handoff` (`py -3` on Windows).

- **Workspaces:** Git (`git ls-files`) and non-Git (`os.walk`, root `.gitignore` honored, never runs `git init`).
- **Security gate (before stat/read/hash):** skips `.env*`, vaults, databases, keystores, certificates, private keys, sensitive documents, lockfiles, generated code, build/cache dirs, `.agent/`, symlinks and path traversal. Filename heuristics (`token`, `password`, `patient`, ...) apply to non-source files only; source files are exempt because symbol names are not secrets and file bodies are never stored (`UA_STRICT_NAMES=1` restores the strict behavior). Binary/asset/l10n files (`.png`, `.ttf`, `.arb`, ...) are not indexed.
- **Index (`VERSION = 4`):** per file `size`, `mtime_ns`, `sha256`, `symbol_lines` (`Class.member -> first line`, up to 600), `imports` (up to 300). Extraction is regex + indentation heuristics (`ua_symbols.py`): Dart, TS/JS/Vue/Svelte, Python, Ruby, Kotlin, Swift, Java/C#, Go, Rust, PHP, C/C++. One-line members and unformatted code can be missed. It is not an LSP.
- **Commands:** `query <term> [--kind all|path|symbol|dependency] [--limit N]`; `outline <file>` lists the symbols of one file (refuses excluded or missing files); `show <Symbol|Class.member> [--file PATH] [--max-lines N]` prints one definition (default cap 150, max 400; exits 3 and lists candidates when ambiguous; says when it is a closest match); `handoff` writes script-generated facts between `<!-- ua:auto:begin/end -->` markers in `.agent/STATE.md` and never touches hand-written text.
- **Outputs:** `INDEX.json`, `PROJECT_MAP.md` (per-directory summary, <= ~250 lines), `DEPENDENCIES.json`, `CHECKPOINT.json`, all written atomically under an advisory lock.

## `quiet_run.py`
`python scripts/quiet_run.py [--cwd DIR] [--label NAME] [--max-fail-lines 40] -- <command...>`: full ANSI-stripped output goes to `.agent/logs/`; stdout shows a short `[PASS]` summary or a bounded `[FAIL exit=N]` excerpt; the wrapped command's exit code is preserved.

## Hooks
- `ua_claude_hook.py session-start|read-guard` (Claude Code): `session-start` syncs the index and prints a compact orientation block; `read-guard` is opt-in (profile `strict`) and blocks whole-file Reads of large text files (exit 2 + message); an explicit `offset`/`limit` always passes.
- `index_hook.py` (`.agents/hooks.json`, Antigravity as shipped in V4): runs `sync` at SessionStart/Stop.

## Measurement
- `metrics_report.py`: counterfactual bytes from `.agent/metrics.jsonl` (not billing).
- `ab_measure.py`: real usage from Claude Code transcripts or `claude -p` JSON; see `docs/MEASURING.md`.

## `ua_install.py`
`install | doctor | uninstall`, profiles `minimal | standard | strict`, `--agents`, `--dry-run`. Idempotent; merges into existing `AGENTS.md` (marker block), `CLAUDE.md`, `.claude/settings.json`, `.gemini/settings.json`, `.aider.conf.yml`, `.gitignore`; leaves invalid JSON untouched.
