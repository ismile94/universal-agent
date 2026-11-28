# Universal Agent Rules V4

**Lean, local, zero-dependency rules & scripts to cut AI coding-agent token waste without sacrificing correctness or security.**

Works out of the box with **Google Antigravity**, **Claude Code**, **OpenAI Codex**, **OpenCode**, and **Cursor** across **Windows, macOS, and Linux** — in both **Git** repositories and **non-Git** folders. Requires **Python 3.9+ stdlib only** (no `pip install`, no network calls, no external LLM calls).

---

## Why V4? (What Actually Saves Tokens)

Real multi-phase projects burn tokens in four places:
1. **Prompt bloat:** Large rule files re-sent on every single turn.
2. **Whole-file reading & blind search:** Reading 1,500-line files just to find a class or function.
3. **Verbose build/test logs:** Dumping 50–200 KB of `flutter test`, `pytest`, `cargo`, or `npm` progress output straight into the LLM context window.
4. **Infinite sessions & repeated mistakes:** Keeping one giant conversation open across 4 phases instead of handing off cleanly, and rediscovering the same environment quirks twice.

Universal Agent V4 fixes all four locally using lightweight deterministic scripts:

| Component | Purpose | Token / Speed Impact |
|---|---|---|
| **[AGENTS.md](AGENTS.md)** (~34 lines) | Two-tier lean rules loaded every turn; indexer details moved to [INDEX_CONTRACT.md](scripts/INDEX_CONTRACT.md) | **>55% smaller** instruction prefix on every message |
| **[scripts/project_index.py](scripts/project_index.py)** | Incremental offline index (`INDEX.json`, `PROJECT_MAP.md`, `DEPENDENCIES.json`) with **`Symbol:line`**, **`summary`**, **`checkpoint`**, and **`changed`** | Jump directly to exact line ranges; track changes even without Git |
| **[scripts/quiet_run.py](scripts/quiet_run.py)** | Runs noisy test/build/lint commands cleanly: writes full logs to `.agent/logs/` and prints a 2–6 line `[PASS]` summary or bounded `[FAIL]` excerpt | Prevents 50–200 KB build/test logs from flooding context while keeping every error |
| **.agent/STATE.md & PITFALLS.md** | `STATE.md` (≤40 lines) enables clean **new-chat handoffs per phase**; `PITFALLS.md` (≤20 lines) stores recurring test/shell traps | Cuts multi-turn retry loops and lets you reset context safely per phase |
| **[scripts/index_hook.py](scripts/index_hook.py)** + [.agents/hooks.json](.agents/hooks.json) | CWD-independent `SessionStart` / `Stop` lifecycle sync with `.agent/index/last_hook.status` proof | Verifiable automatic index updates |
| **[scripts/metrics_report.py](scripts/metrics_report.py)** | Reads local `.agent/metrics.jsonl` to show wrapped command savings (`raw` vs `shown` bytes & estimated tokens) | Concrete local visibility into what was trimmed |

---

## Architecture Flow

```text
SessionStart / New Chat
   ├─► Read compact .agent/STATE.md (<=40 lines) + .agent/PITFALLS.md (<=20 lines)
   ├─► Hook / manual: python scripts/project_index.py sync
   │
Work Loop
   ├─► Locate exact files/lines: project_index.py query Auth --kind symbol   ──► file.dart | Auth:142
   ├─► Read exact <=150 line ranges (never whole giant files or lockfiles)
   ├─► Edit & run checks via:    quiet_run.py --label tests -- pytest ...   ──► [PASS] -94% log bytes (full log in .agent/logs/)
   │
Phase Boundary
   └─► sync + checkpoint ─► update .agent/STATE.md ─► start a fresh chat for the next phase!
```

---

## Quick Start

### Option A — 1-Prompt Safe Install (Recommended)
1. Clone or download this folder **outside** your project (e.g. `D:\AI\Universal-V3-Ready` or `~/tools/universal-agent`).
2. Open your target repository in Antigravity, Claude Code, Codex, OpenCode, or Cursor.
3. Paste the contents of [INSTALL-PROMPT.md](INSTALL-PROMPT.md) and give the local path to this folder. Your existing project-specific `AGENTS.md` rules and `.gitignore` entries are preserved.

### Option B — Manual Install
1. Copy into your repository root:
   - `scripts/project_index.py`
   - `scripts/quiet_run.py`
   - `scripts/index_hook.py`
   - `scripts/metrics_report.py`
   - `scripts/test_project_index.py`
   - `scripts/INDEX_CONTRACT.md`
   - `.agents/hooks.json`
   - `CLAUDE.md` (`@AGENTS.md`, for Claude Code compatibility)
   - Merge `AGENTS.md` into your repo's `AGENTS.md` (keep project-specific rules at the bottom).
   - Seed `.agent/PITFALLS.md` and `.agent/STATE.md` if missing.
2. Add to `.gitignore`:
   ```gitignore
   .agent/index/
   .agent/logs/
   .agent/metrics.jsonl
   ```
3. Run verification (use `py -3` on Windows if `python` is not Python 3):
   ```bash
   python scripts/test_project_index.py
   python scripts/project_index.py sync
   python scripts/project_index.py checkpoint
   python scripts/project_index.py check
   ```

---

## Command Cheat Sheet

| Task | Command | Notes |
|---|---|---|
| Build / update index | `python scripts/project_index.py sync` | Incremental SHA-256 update |
| Verify index freshness | `python scripts/project_index.py check` | Exit `0` = fresh, `1` = stale |
| Full clean rebuild | `python scripts/project_index.py rebuild` | Recreates v3 index from scratch |
| Find files & `Symbol:line` | `python scripts/project_index.py query PairedDesktop --kind symbol --limit 15` | Kinds: `all`, `path`, `symbol`, `dependency` |
| Compact repo overview | `python scripts/project_index.py summary` | Top dirs, extensions, 8 newest files |
| Save baseline snapshot | `python scripts/project_index.py checkpoint` | Great for non-Git folders |
| List changes since checkpoint | `python scripts/project_index.py changed` | Shows `+ added`, `~ modified`, `- removed` |
| Run noisy command quietly | `python scripts/quiet_run.py --label tests -- flutter test` | Saves raw log to `.agent/logs/`, prints summary or failure excerpt |
| View local savings report | `python scripts/metrics_report.py` | Shows byte reduction, ~est. tokens saved, hook status |

---

## Security & Privacy Guarantees

- **Zero network / zero LLM calls:** Everything in `scripts/` uses offline Python 3.9+ standard library only.
- **Pre-stat secret exclusions:** `.env`, `*.env`, `.vault`, `.kdbx`, `.sqlite` / `.db`, `.pem`, `.key`, `.pfx`, `.jks`, `key.properties`, `local.properties`, `.npmrc`, private SSH keys, `secrets/`, `credentials/`, lockfiles, generated code (`*.g.dart`, `*.freezed.dart`, `*.min.js`), and symlinks / path traversals escaping the repo root are skipped **before** reading or hashing.
- **No raw file bodies cached:** `.agent/index/INDEX.json` stores sizes, timestamps, SHA-256 hashes, heuristic symbol names + line numbers, and import paths — never file contents or secrets.

---

## Honest Limitations

- **Token estimates vs. billing:** `metrics_report.py` computes bytes trimmed from wrapped commands and estimates tokens at `saved_bytes / 4`. Check your actual API/provider dashboard for exact billing impact.
- **Heuristic symbols, not an LSP:** `project_index.py` uses regex across common languages (`py`, `dart`, `ts`, `js`, `go`, `rs`, `kt`, `swift`, `java`, `c/cpp`, `cs`, etc.) on files `<= 2 MB`. It finds definitions fast, not resolved compiler call graphs.
- **Budget & model rules are advisory:** Markdown files cannot force model routing or spending limits by themselves — set real spending caps in your provider console, and **start a new chat after each major milestone** using `.agent/STATE.md` to avoid paying for stale conversation history.

---

## Türkçe Özet (Kısaca Ne Yapar?)

**Universal Agent Rules V4**, AI kodlama asistanlarının (Antigravity, Claude Code, Codex, OpenCode, Cursor) büyük projelerde gereksiz yere dosya okuması ve dev test çıktıları yüzünden token tüketmesini azaltmak için hazırlanmış **sıfır bağımlılıklı yerel bir kural + Python betik paketidir**.

- **Kısa `AGENTS.md`:** Her mesajda tekrar gönderilen kural metnini %55'ten fazla küçültür.
- **`project_index.py` (`v3`):** Dosya ağacını, sembolleri **satır numaralarıyla (`SınıfAdı:142`)**, `summary` özetini ve Git olmayan projelerde bile çalışan `checkpoint` / `changed` takibini sıfır LLM token'ı ile üretir. Gizli anahtarları (`.env`, `.jks`, veritabanları, sertifikalar) taramadan dışlar.
- **`quiet_run.py`:** `flutter test`, `pytest`, `npm test` gibi gürültülü komutların tam çıktısını `.agent/logs/` altına yazar; AI'a ise yalnızca 2–4 satırlık `[PASS]` özeti veya hata olduğunda kırpılmış `[FAIL]` kesiti verir.
- **`STATE.md` + `PITFALLS.md`:** Her büyük aşama sonunda `STATE.md` (≤40 satır) ve `PITFALLS.md` (≤20 satır) güncellenir; bir sonraki aşama için **temiz yeni sohbet** açarak eski sohbet geçmişine boşuna token ödemekten kurtulursunuz.
- **`metrics_report.py`:** Kırpılan log boyutunu ve tahmini kazanılan token miktarını yerel `.agent/metrics.jsonl` kaydından raporlar.

---

## License

[MIT License](LICENSE)
