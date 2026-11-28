# Universal Agent Local Index & Wrapper Contract (V4)

Read this file only when installing, modifying, or debugging `scripts/`. Normal coding tasks only need the commands in `AGENTS.md`.

## 1. `scripts/project_index.py`
Commands: `python scripts/project_index.py sync|check|rebuild|query|checkpoint|changed|summary [arguments]` (use `py -3` on Windows if needed).

- **Offline & zero-dependency:** Python 3.9+ standard library only. Works in Git repositories (`git ls-files`) and non-Git workspaces (safe `os.walk` honoring root `.gitignore`, never calling `git init`).
- **Security exclusions (before `stat`, read, or hashing):** Excludes `.env`, `*.env`, vaults/encrypted files, databases (`.sqlite`, `.db`, ...), credentials, keystores, certificates, private keys, sensitive personal documents, lockfiles, generated code (`*.g.dart`, `*.freezed.dart`, ...), build/cache directories, `.agent/`, and symlinks or path traversals escaping the workspace. Never stores raw file bodies or secret values.
- **Line-indexed symbols (`VERSION = 3`):** Extracts heuristic `symbols` and first-definition `symbol_lines` (`Name:line`), plus `imports`, up to 300 entries per bounded source file (`<= 2 MB`).
- **Incremental & atomic:** Only re-parses files whose SHA-256 changed; acquires OS advisory lock (`.agent/index/index.lock`); atomically replaces `.agent/index/INDEX.json`, `PROJECT_MAP.md`, `DEPENDENCIES.json`, and `CHECKPOINT.json`.
- **Non-Git change tracking:** `checkpoint` snapshots current file fingerprints to `CHECKPOINT.json`; `changed` prints bounded (`--limit`, default 30) `+` / `~` / `-` changes since the last checkpoint or index.
- **Compact overview:** `summary` prints `<= 20` lines covering mode, file count, top directories, extensions, and most recently modified files.

## 2. `scripts/quiet_run.py`
Command: `python scripts/quiet_run.py [--cwd DIR] [--label NAME] [--max-fail-lines 40] -- <command...>`

- Writes full ANSI-stripped UTF-8 output (`stdout` + `stderr`) to `.agent/logs/<timestamp>-<label>.log` and `.agent/logs/last.log`.
- Strips dependency-resolution/progress noise and prints a 2–6 line `[PASS]` summary on exit code `0`, or `[FAIL exit=N]` with bounded error/traceback excerpts (`<= max-fail-lines`) on failure. Preserves the wrapped command's exact exit code and never hides failures.

## 3. Lifecycle Hooks & Local Metrics
- **Antigravity hook (`.agents/hooks.json` -> `scripts/index_hook.py`):** CWD-independent `SessionStart`/`Stop` runner that executes `project_index.py sync`, writes `.agent/index/last_hook.status`, and keeps standard `{"injectSteps": []}` / `{}` responses. Other harnesses run `sync`/`check` explicitly.
- **Metrics (`scripts/metrics_report.py`):** Reads local `.agent/metrics.jsonl` (appended by `project_index.py`, `quiet_run.py`, `index_hook.py`) and `.agent/index/last_hook.status` to report raw vs shown bytes, estimated tokens saved (`saved_bytes / 4`, estimate only), and index/hook activity. Use `--reset` to clear.
