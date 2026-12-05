# Measuring real savings

"Does this save money?" has three answers of increasing honesty.

| Level | Tool | What it tells you | What it cannot tell you |
|---|---|---|---|
| 1. Local counters | `python scripts/metrics_report.py` | bytes a wrapped command or `show`/`outline` kept out of context | real tokens or cost: ignores prompt caching, extra turns, and what the agent would actually have read |
| 2. Transcript audit | `python scripts/ab_measure.py report --on <dir-substring> --off <dir-substring>` | real tokens per session from Claude Code transcripts; whole-file `Read` count; tool-result bytes | causality: ON and OFF sessions usually differ in task |
| 3. Controlled A/B | `python scripts/ab_measure.py bench ...` | same task, N runs with and without, real `total_cost_usd`, turns, time, and whether tests still pass | generalization beyond the tasks you choose |

Only level 3 can say "ON saved X% on this kind of work".

## Why bytes are not savings
A tool result enters the context once but is re-read from the prompt cache on every later turn (cache reads are billed at roughly a tenth of normal input, cache writes a bit above it). So one 100 KB log costs far more than its size suggests, and shrinking the rules file by 1 KB saves almost nothing. The meter therefore reports **input-equivalent units**: `input + 1.25 x cache_write + 0.1 x cache_read + 5 x output`, independent of the model's price (`--usd-per-mtok-input` adds a dollar estimate; your provider dashboard is the source of truth).

## Running an A/B
```
# 1. commit the install on a branch, then make two worktrees
git worktree add ../app-on
git worktree add ../app-off
# 2. in ../app-off remove: AGENTS.md rules block, scripts/, CLAUDE.md import, .claude/settings.json hooks, .agents/

# 3. write the task once (task.md), e.g. "find why X fails and fix it; add a test"
python scripts/ab_measure.py bench --on-dir ../app-on --off-dir ../app-off \
  --prompt-file task.md --runs 5 --check "flutter test" \
  --reset "git checkout -- . && git clean -fd -e .agent" \
  --claude-args "--permission-mode acceptEdits"

python scripts/ab_measure.py compare ab_runs.jsonl   # re-summarize later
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
`ab_measure.py` reads `usage` fields from Claude Code transcripts (`~/.claude/projects/*/*.jsonl`) and the JSON printed by `claude -p --output-format json`; it was tested on synthetic data, so if a field name differs in your version the corresponding column prints 0/None: report it.
