# Universal Agent

**Lean rules and small local tools that stop AI coding agents from wasting context.**
Works with Claude Code, Codex, Cursor, Copilot, Gemini CLI, Windsurf, Cline, Roo, Zed, Aider, Antigravity and any agent that reads `AGENTS.md` or can run a shell. Python 3.9+, standard library only, no network, no telemetry.

> Türkçe özet için: [Türkçe](#türkçe).

## The problem
Long agent sessions get expensive for two reasons you can fix:
1. The agent **reads whole files** to find one function.
2. It pastes **full test/build logs** into the conversation, and everything that enters the context is re-read on every later turn.

Universal Agent attacks exactly those two, plus the "start over cleanly" step, and gives you a way to **measure whether it helped** instead of trusting a percentage.

## What you get
| Piece | What it does |
|---|---|
| `AGENTS.md` (V5 rules, ~3.4 KB) | tells the agent to locate before reading, wrap noisy commands, protect secrets, hand off cleanly |
| `project_index.py` | local symbol index: `query` (where is it?), `outline <file>` (what's in it?), `show <Class.member>` (just that definition), `changed`, `checkpoint`, `handoff` |
| `quiet_run.py` | runs a command; the full log goes to `.agent/logs/`, the agent sees `[PASS]` + 2-6 lines or a bounded `[FAIL]` excerpt |
| `ua_install.py` | idempotent installer / `doctor` / `uninstall [--all]`, Windows + macOS Python detection, `--dry-run` first |
| `ua_claude_hook.py` + `ua-explorer` subagent | Claude Code only: portable orientation at session start; opt-in guard against whole-file reads of big files |
| `ab_measure.py` | `microbench` (offline repo compression), multi-agent `report` + compliance, multi-runner `bench` + `--auto-worktrees` + bootstrap CI |

## Quick start
```bash
git clone https://github.com/ismile94/universal-agent
cd your-project
python ../universal-agent/scripts/ua_install.py install --target . --dry-run   # see exactly what would change
python ../universal-agent/scripts/ua_install.py install --target .             # apply
python scripts/ua_install.py doctor                                            # verify
```
Windows: use `py -3` instead of `python`. Nothing is committed or pushed for you. Existing `AGENTS.md`, `CLAUDE.md`, `.claude/settings.json`, `.gitignore` are **merged, not overwritten**, and `uninstall` removes only what was added.

Prefer to let your agent do it? Both [`INSTALL-PROMPT.md`](INSTALL-PROMPT.md) and [`UNINSTALL-PROMPT.md`](UNINSTALL-PROMPT.md) are **pure copy-paste prompts** with no preamble and no placeholders to fill in — open the file, copy everything, and paste it directly into your coding agent (it clones the repo to a temp folder, shows `--dry-run` first, and waits for your approval):

- **Install / upgrade:** copy-paste [`INSTALL-PROMPT.md`](INSTALL-PROMPT.md) (optionally append *"use profile minimal"* or *"use profile strict"* or a local checkout path if offline).
- **Damage-free uninstall:** copy-paste [`UNINSTALL-PROMPT.md`](UNINSTALL-PROMPT.md) (defaults to full `--all` removal while preserving your notes and custom config; append *"Mode A"* to keep scripts, or *"Mode C"* to also clean `.agent/index/`, `.agent/logs/`, and `.gitignore` entries).

This needs an agent that can run shell commands and reach GitHub (or an offline local copy); a chat-only assistant cannot install or uninstall anything.

### Updating
Run the same `install` again from a fresh checkout (`git pull` first). It is idempotent: scripts and the rules block are refreshed, your own text in `AGENTS.md`, `CLAUDE.md` and settings files is kept. **V4 installs are upgraded in place**: the old "Universal Agent Rules V4" section is replaced by the V5 block (the rest of your `AGENTS.md` is untouched), and an already-installed `scripts/test_*.py` is refreshed too. Use `--dry-run` to see exactly what changes.

### Profiles
| Profile | Adds | Runs automatically? |
|---|---|---|
| `minimal` | scripts, `AGENTS.md` block, per-agent pointers | no |
| `standard` (default) | + Claude Code `SessionStart` hook (syncs index, prints `STATE.md`) + read-only `ua-explorer` subagent | one visible hook |
| `strict` | + Read guard (blocks whole-file reads of files > 40 KB without `offset`/`limit`) + `permissions.deny` for lockfiles/generated code | yes, intercepts `Read` |

## Daily use (what the agent runs)
```bash
python scripts/project_index.py sync                 # session start (fast, incremental)
python scripts/project_index.py query loadData       # -> lib/x.dart | symbols: Repo.loadData:42
python scripts/project_index.py outline lib/x.dart   # symbols of one file with line numbers
python scripts/project_index.py show Repo.loadData   # only that definition (<=150 lines)
python scripts/quiet_run.py --label tests -- flutter test
python scripts/project_index.py handoff              # end of a phase: writes facts into .agent/STATE.md
```
Symbols are qualified (`Class.member`) for Dart, TypeScript/JavaScript, Python, Ruby, Kotlin, Swift, Java/C#, Go, Rust, PHP and C/C++.

## Which agents, and how
Agents that read `AGENTS.md` natively (Codex, Cursor, Copilot coding agent, Windsurf/Devin, Cline, Roo Code, Zed, Amp, opencode, Jules, Junie, Warp, Factory, Augment, Kilo, goose) need **no extra file**. Claude Code gets `CLAUDE.md` -> `@AGENTS.md`; Gemini CLI gets a one-line setting; Aider gets `read: AGENTS.md`; Antigravity keeps its optional hook. Full table, caveats (for example Zed's first-match rule) and what is **not** verified live: [`docs/AGENTS-COMPAT.md`](docs/AGENTS-COMPAT.md).

## Does it actually save money? Measure it.
Four levels, honest about their limits ([`docs/MEASURING.md`](docs/MEASURING.md)):
1. `metrics_report.py`: counterfactual **bytes** kept out of context (`quiet_run`, `outline`, `show`, `read-guard`), plus a labeled multi-turn prompt-cache estimate (`--format markdown|json --since 7d`). Not billing.
2. `ab_measure.py microbench`: deterministic offline benchmark on **your** repository (zero API calls): scan latency, symbol coverage, whole-file vs `outline`/`show` ratios, and optional `--sample-cmd` `quiet_run` compression.
3. `ab_measure.py report`: real token usage and **compliance score** (whole-file `Read` %, `ua_cmds` vs raw test runs) from Claude Code, Codex CLI, Gemini CLI, or generic JSONL transcripts.
4. `ab_measure.py bench`: same task N times in two worktrees (`--on-dir`/`--off-dir` or `--auto-worktrees`), across `claude`, `codex`, `gemini`, or `custom` runners, reporting real cost, turns, time, 95% bootstrap CI, **"loss without UA"**, and a **test gate**.

```bash
python scripts/ab_measure.py microbench --format markdown
python scripts/ab_measure.py bench --auto-worktrees --prompt-file task.md \
  --runs 5 --check "flutter test" --runner claude
```
No saving percentage is claimed in this repo: it depends on your project, model and tasks, and agent runs vary a lot. Use at least 5 runs per side on 3 kinds of task.

## What it measured on a real project (flutter/gallery, shallow clone)
Indexing and size facts, **not** billing:
- 342 files indexed in ~0.2 s; `INDEX.json` 142 KB, never read by the agent
- 1,762 symbols (V4 found 629: only classes and top-level functions); project map 8 KB (V4: 23 KB)
- `outline` of a file over 300 lines: median 4% of the file's bytes; `show` of one member: median 2% of its file (p90 12%)

Whether the agent reads less in practice, and what that is worth, is exactly what the A/B above answers.

## Security and privacy
- Offline: no network calls, no LLM calls, no telemetry. Everything stays in `.agent/` (git-ignored).
- The index stores symbol names, imports, sizes and hashes, never file bodies or secret values.
- Excluded before any read or hash: `.env*`, databases, vaults, keystores, keys, certificates, `secrets/`, lockfiles, generated code, symlinks, path traversal. Filename heuristics (`token`, `password`, `patient`, ...) apply to non-source files; source files are indexed because their names are not secrets (`UA_STRICT_NAMES=1` for the old strict behavior).
- Hooks are plain commands in your own settings file; `uninstall` removes them. No background processes.

## Honest limitations
- Symbols are regex/indent heuristics, not an LSP: one-line members and unformatted code can be missed; `show` end-of-body detection is heuristic.
- Rules are advice: an agent can ignore them. `ab_measure.py report` shows whether it did.
- Forcing tiny reads can cost extra turns; the rules therefore allow whole-file reads when restructuring.
- Hook/permission syntax and a few agent integrations are not verified against live agents (list in `docs/AGENTS-COMPAT.md`). If anything misbehaves use `--profile minimal`.
- The index does not replace `rg`, `git diff` or your IDE.

## Development
```bash
python -m unittest discover -s scripts -p "test_*.py" -v
```
Tested in CI across Ubuntu, macOS, and Windows (Python 3.9 and 3.12). See [`CHANGELOG.md`](CHANGELOG.md) for V5.1 changes and [`scripts/INDEX_CONTRACT.md`](scripts/INDEX_CONTRACT.md) for internals. MIT licensed.

---

## Türkçe

**Universal Agent**, AI kodlama ajanlarının bağlamı (context) boşa harcamasını azaltan kısa kurallar ve küçük yerel araçlardır. Claude Code, Codex, Cursor, Copilot, Gemini CLI, Windsurf, Cline, Roo, Zed, Aider, Antigravity ve `AGENTS.md` okuyan ya da komut çalıştırabilen her ajanla çalışır. Sadece Python 3.9+ standart kütüphanesi; ağ, telemetri ve LLM çağrısı yok.

**Sorun:** Uzun oturumlar iki yüzünden pahalılaşır: ajan tek fonksiyon için tüm dosyayı okur ve tam test/build loglarını sohbete yapıştırır. Bağlama giren her şey sonraki her turda yeniden okunur.

**Çözüm:** `project_index.py` ile yerel sembol indeksi (`query`: nerede?, `outline`: dosyada ne var?, `show`: sadece o tanım), `quiet_run.py` ile gürültülü komutların logunu dosyaya yazıp ajana kısa özet verme, `handoff` ile faz sonunda temiz devir, ve tasarrufu **gerçekten ölçen** `ab_measure.py`.

**Kurulum (3 komut):**
```bash
cd projeniz
python ../universal-agent/scripts/ua_install.py install --target . --dry-run   # ne değişecek, önce gör
python ../universal-agent/scripts/ua_install.py install --target .             # uygula
python scripts/ua_install.py doctor                                            # doğrula
```
Bir agent'a kurdurmak veya kaldırmak için [`INSTALL-PROMPT.md`](INSTALL-PROMPT.md) ve [`UNINSTALL-PROMPT.md`](UNINSTALL-PROMPT.md) dosyaları **hiçbir doldurulacak alan (`<...>`) veya ön açıklama içermeyen saf kopyala-yapıştır promptlardır**; dosyanın tamamını kopyalayıp ajanınıza yapıştırmanız yeterlidir (ikisi de önce `--dry-run` planını gösterir ve onaylamadan hiçbir şey yazmaz/silmez):

- **Kurulum / Güncelleme:** [`INSTALL-PROMPT.md`](INSTALL-PROMPT.md) dosyasının tamamını yapıştırın (isterseniz sonuna *"minimal profil kullan"* veya *"strict profil kullan"* ekleyebilirsiniz; GitHub erişimi yoksa yerel klasör yolunu yazabilirsiniz).
- **Hasarsız Kaldırma:** [`UNINSTALL-PROMPT.md`](UNINSTALL-PROMPT.md) dosyasının tamamını yapıştırın (varsayılan Mod B/`--all` ile tüm script ve adaptörleri kaldırıp notlarınızı ve özel ayarlarınızı korur; isterseniz sonuna *"Mod A"* veya `.agent/index/`+.gitignore temizliği için *"Mod C"* ekleyebilirsiniz).

*(Agent'ın komut çalıştırabilmesi gerekir; güncellemede eski V4 bölümü yerinde V5 ile değiştirilir, `AGENTS.md`'nin geri kalanı korunur.)*

Windows'ta `python` yerine `py -3`. Mevcut `AGENTS.md`, `CLAUDE.md`, `.claude/settings.json`, `.gitignore` **birleştirilir, ezilmez**; `uninstall` sadece eklenenleri geri alır. Commit/push senin kararın.

**Profiller:** `minimal` (hiçbir şey otomatik çalışmaz), `standard` (varsayılan: Claude Code'da oturum başı görünür bir hook + salt-okunur `ua-explorer` alt ajanı), `strict` (+ büyük dosyaların tamamını okumayı engelleyen opsiyonel Read guard ve lockfile/üretilmiş kod için `permissions.deny`).

**Hangi ajan nasıl?** Codex, Cursor, Copilot coding agent, Windsurf/Devin, Cline, Roo, Zed, Amp, opencode, Jules, Junie, Warp, Factory, Augment, Kilo, goose `AGENTS.md`'yi zaten kendisi okur, ekstra dosya gerekmez. Claude Code `CLAUDE.md` içindeki `@AGENTS.md` ile, Gemini CLI tek satırlık ayarla, Aider `read: AGENTS.md` ile bağlanır. Ayrıntı ve **canlı doğrulanmamış** noktalar: [`docs/AGENTS-COMPAT.md`](docs/AGENTS-COMPAT.md).

**Tasarruf gerçek mi? Ölç.** Bu repoda hazır bir yüzde iddiası yoktur; sonuç projenize, modelinize ve görevlere bağlıdır:
- `ab_measure.py microbench` API çağrısı yapmadan **kendi reponuzda** indeksleme hızını, tam dosya okumaya kıyasla `outline`/`show` sıkıştırma oranını ("UA olmasaydı Nx fazla bayt") ve opsiyonel `--sample-cmd` log sıkıştırmasını ölçer.
- `metrics_report.py` (`--format markdown|json --since 7d`) `quiet_run`, `outline`, `show` ve `read-guard` ile bağlamdan uzak tutulan baytları ve çok turlu tahmini etkiyi gösterir (fatura değildir).
- `ab_measure.py report` Claude Code, Codex CLI, Gemini CLI ve genel JSONL oturum kayıtlarından gerçek token kullanımını ve kural uyum skorunu çıkarır.
- `ab_measure.py bench` (`--auto-worktrees` ve `--runner claude|codex|gemini|custom`) aynı görevi en az 5'er kez kurallı ve kuralsız koşturur; %95 bootstrap güven aralığı ve **"UA kullanılmasaydı kayıp"** oranını raporlar; **testler geçmiyorsa o koşu sayılmaz**. Ayrıntı: [`docs/MEASURING.md`](docs/MEASURING.md).

**Güvenlik:** her şey çevrimdışı ve `.agent/` altında (git'e girmez). İndeks yalnızca sembol adı, import, boyut ve hash saklar; dosya içeriği ve sır saklamaz. `.env*`, veritabanı, kasa, anahtar, sertifika, `secrets/`, lockfile ve üretilmiş kod okunmadan elenir. Kaynak kod dosyaları adlarında `token`, `password`, `patient` geçse de indekslenir (V4'te yanlışlıkla dışarıda kalıyorlardı).

**Sınırlar:** semboller LSP değil, regex/girinti sezgisidir; tek satırlık üyeler kaçabilir. Kurallar tavsiyedir, ajan uymayabilir (`report` bunu gösterir). Hook/izin söz dizimi ve bazı ajan entegrasyonları canlı doğrulanmadı; sorun olursa `--profile minimal` kullanın.
