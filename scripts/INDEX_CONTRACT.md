# Universal Agent script contract (V5)

Read this only when installing, modifying, or debugging `scripts/`. Normal coding tasks need only the commands in `AGENTS.md`.

## `project_index.py` (Python 3.9+, stdlib only, offline)
`python scripts/project_index.py sync|check|rebuild|query|checkpoint|changed|summary|outline|show|handoff [--verify-hash]` (`py -3` on Windows).

- **Workspaces:** Git (`git ls-files`) and non-Git (`os.walk`, root `.gitignore` honored, never runs `git init`).
- **Security gate (before stat/read/hash):** skips `.env*`, vaults, databases, keystores, certificates, private keys, sensitive documents, lockfiles, generated code, build/cache dirs, `.agent/`, symlinks and path traversal. Filename heuristics (`token`, `password`, `patient`, ...) apply to non-source files only; source files are exempt because symbol names are not secrets and file bodies are never stored (`UA_STRICT_NAMES=1` restores the strict behavior). Binary/asset/l10n files (`.png`, `.ttf`, `.arb`, ...) are not indexed.
- **Stat cache & CRLF parity:** `sync` skips re-reading/re-hashing files whose `size` and `mtime_ns` match the previous index when older than 2s (`--verify-hash` and `rebuild` bypass the cache). Text is normalized to `\n` before extraction.
- **Index (`VERSION = 4`):** per file `size`, `mtime_ns`, `sha256`, `symbol_lines` (`Class.member -> first line`, up to 600), `imports` (up to 300). Extraction uses multiline comment/string masking + regex/indentation heuristics (`ua_symbols.py`): Dart, TS/JS/Vue/Svelte, Python, Ruby, Kotlin, Swift, Java/C#, Go, Rust, PHP, C/C++. It is not an LSP.
- **Commands:** `query <term> [--kind all|path|symbol|dependency] [--limit N]`; `outline <file>` lists the symbols of one file (refuses excluded or missing files); `show <Symbol|Class.member> [--file PATH] [--max-lines N]` prints one definition (default cap 150, max 400; exits 3 and lists candidates when ambiguous; says when it is a closest match); `handoff` writes script-generated facts between `<!-- ua:auto:begin/end -->` markers in `.agent/STATE.md` and never touches hand-written text.
- **Outputs:** `INDEX.json`, `PROJECT_MAP.md` (per-directory summary, <= ~250 lines), `DEPENDENCIES.json`, `CHECKPOINT.json`, all written atomically under an advisory retry lock.

## `quiet_run.py`
`python scripts/quiet_run.py [--cwd DIR] [--label NAME] [--max-fail-lines 40] [--keep-logs 50] -- <command...>`: full ANSI-stripped output goes to collision-free `.agent/logs/YYYYMMDD-HHMMSS-mmm-<label>.log` (and `last.log`); stdout shows a short `[PASS]` summary or a bounded `[FAIL exit=N]` excerpt across major test/lint ecosystems; the wrapped command's exit code is preserved.

## Hooks
- `ua_claude_hook.py session-start|read-guard` (Claude Code): `session-start` syncs the index and prints a compact orientation block; `read-guard` is opt-in (profile `strict`), blocks whole-file Reads of large text files (exit 2 + message), and records `kind: "guard"` metrics; an explicit `offset`/`limit` always passes.
- `index_hook.py` (`.agents/hooks.json`, Antigravity): runs `sync` at SessionStart/Stop.

## Measurement
- `metrics_report.py [--since all|7d|24h] [--format text|markdown|json] [--usd-per-mtok-input N] [--turns N]`: counterfactual bytes across `quiet_run`, `outline`, `show`, and `read-guard`, plus labeled multi-turn cache-compounding estimates.
- `ab_measure.py microbench|report|bench|compare`: deterministic repo compression benchmark (`microbench`), multi-agent transcript + compliance audit (`report`), and worktree A/B runner with bootstrap 95% CI and "loss without UA" (`bench`/`compare`). See `docs/MEASURING.md`.

## `ua_install.py`
`install | doctor | uninstall [--all]`, profiles `minimal | standard | strict`, `--agents`, `--dry-run`. Auto-detects working Python on Windows (avoiding Windows Store stubs) and macOS (`python3`), generates shell-portable hook commands, and merges idempotently into `AGENTS.md`, `CLAUDE.md`, `.claude/settings.json`, `.gemini/settings.json`, `.aider.conf.yml`, `.agents/hooks.json`, `.gitignore`.
