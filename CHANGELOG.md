# Changelog

## V5.0.1
- Fix: installing V5 over a V4 install duplicated the rules (old "Universal Agent Rules V4" section kept, V5 block appended). The legacy section is now replaced in place; the rest of `AGENTS.md` is preserved.
- Fix: an already-installed `scripts/test_project_index.py` is refreshed on install (the V4 copy failed against the V5 indexer).
- Fix: `ua_install.py doctor | head` no longer prints a BrokenPipe traceback.
- Tests: V4 -> V5 upgrade scenarios; installer tests are skipped inside installed copies (23 tests).
- Docs: how to ask an agent to install/update, and what an update changes.

## V5 (2026-12)
**Fixes**
- Source files whose names contain `token`, `password`, `patient`, `recovery`, `production`, `ssn`, ... (and `backups/`, `private/` directories) were silently dropped from the index. Filename heuristics now apply to non-source files only (`UA_STRICT_NAMES=1` restores the old behavior). Secret files, `.env*`, databases, keys, `secrets/`, etc. stay excluded.
- Symbol extraction only found `class`/`def`/`function`-style declarations. It now also finds members (`Class.method`, getters, arrow functions, `func`, `fn`, Go receivers) in Dart, TS/JS, Python, Ruby, Kotlin, Swift, Java/C#, Go, Rust, PHP, C/C++. On flutter/gallery: 629 -> 1,762 symbols.
- `PROJECT_MAP.md` listed every file including images, fonts and `.arb` files (23 KB on flutter/gallery); it is now a per-directory summary (8 KB) and assets are not indexed.
- Removed a leftover project-specific regex and the user-specific "USD 25 budget" line from the rules.
- `metrics_report.py` no longer presents counterfactual bytes as "tokens saved"; it says what the number is and points to real measurement.

**New**
- `project_index.py outline <file>`, `show <Class.member>`, `handoff`.
- `ua_install.py` (`install | doctor | uninstall`, profiles, `--dry-run`) with adapters for Claude Code, Gemini CLI, Aider, Antigravity, Copilot chat; all other agents read `AGENTS.md` natively.
- `ua_claude_hook.py`: Claude Code SessionStart hook and an opt-in Read guard; read-only `ua-explorer` subagent.
- `ab_measure.py`: real A/B measurement from `claude -p` JSON and from Claude Code transcripts.
- Docs: agent compatibility matrix and measuring guide; 20 unit tests.

**Changed**
- Rules (`AGENTS.md`) are no longer "ranges <= 150 lines always"; whole-file reads are fine when restructuring or when ranged reads would need many round trips.
- Index schema `VERSION 3 -> 4` (old indexes rebuild automatically).

## V4
Initial release: line-indexed symbols, `quiet_run`, pitfalls and metrics.
