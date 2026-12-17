# Measuring real savings

"Does this save money?" has four answers of increasing honesty.

| Level | Tool | What it tells you | What it cannot tell you |
|---|---|---|---|
| 1. Local counters | `python scripts/metrics_report.py [--format markdown]` | bytes `quiet_run`, `read-guard`, and `show`/`outline` kept out of context, plus a labeled multi-turn cache estimate | real billed tokens or extra turns |
| 2. Repo microbench | `python scripts/ab_measure.py microbench [--sample-cmd "..."]` | deterministic cold/warm index speed, symbol coverage, and whole-file vs `outline`/`show` multipliers on **your** repo (offline, 0 API calls) | whether an agent actually follows the rules or takes extra turns |
| 3. Transcript audit | `python scripts/ab_measure.py report --on <dir> --off <dir> [--agent auto\|claude\|codex\|gemini]` | real tokens from session transcripts + **compliance score** (whole-file `Read` %, `ua_cmds` vs raw test runs, p90 tool-result KB) | causality: ON and OFF sessions usually differ in task |
| 4. Controlled A/B | `python scripts/ab_measure.py bench [--auto-worktrees] --runner claude\|codex\|gemini\|custom` | same task, N runs ON vs OFF, 95% bootstrap CI, **"loss without UA" (`ON -> OFF`)**, real cost, turns, time, and test gate | generalization beyond the tasks you choose |

Only level 4 can say "ON saved X% on this kind of work" (and "not using UA cost +Y% more").

## Why bytes are not savings
A tool result enters the context once but is re-read from the prompt cache on every later turn (cache reads are billed at roughly a tenth of normal input, cache writes a bit above it). So one 100 KB log costs far more than its size suggests, and shrinking the rules file by 1 KB saves almost nothing. The meter therefore reports **input-equivalent units**: `input + 1.25 x cache_write + 0.1 x cache_read + 5 x output`, independent of the model's price (`--usd-per-mtok-input` adds a dollar estimate; your provider dashboard is the source of truth).

## Running an A/B
```bash
# Quick automated worktree setup from HEAD:
python scripts/ab_measure.py bench --auto-worktrees --prompt-file task.md \
  --runs 5 --check "pytest -q" --runner claude \
  --extra-args "--permission-mode acceptEdits" --format markdown

# Or with manual worktrees:
python scripts/ab_measure.py bench --on-dir ../app-on --off-dir ../app-off \
  --prompt-file task.md --runs 5 --check "flutter test" \
  --reset "git checkout -- . && git clean -fd -e .agent" \
  --claude-args "--permission-mode acceptEdits"

python scripts/ab_measure.py compare ab_runs.jsonl --format markdown
```
Rules of thumb:
- **Same model, same prompt, clean tree, interleaved order** (the script alternates ON/OFF).
- **At least 5 runs per side, 3 different task types** (locate-and-fix, a feature across 3 files, noisy test failure). Agent runs vary by tens of percent; fewer runs is an anecdote.
- **The correctness gate is mandatory.** A cheaper run that breaks the tests is not a saving; only passing runs are compared.
- Read **turns and seconds** too: a rule that saves tokens but doubles round trips may be a net loss for you.
- Read the whole-file `Read` count in `report` to see whether the agent actually followed the rules; if it ignores them, no tool can save anything.

## Output you should expect (format only, not a result)
```
ON   n=5   median units=     412,300  turns=   31  real cost=$0.84
OFF  n=5   median units=     655,900  turns=   38  real cost=$1.31
Median saving (OFF -> ON): +37.1% ...
```
`ab_measure.py` reads usage fields from Claude Code (`~/.claude/projects/*/*.jsonl`), Codex CLI JSONL, Gemini CLI JSON/JSONL, or generic JSONL transcripts; if a provider changes a field name, check the output and adjust the adapter.
