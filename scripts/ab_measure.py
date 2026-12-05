#!/usr/bin/env python3
"""Universal Agent A/B savings meter (offline, stdlib only, read-only on your transcripts).

Two ways to measure REAL savings (with rules vs without):

1) bench  - same task, N runs each, in two git worktrees (ON = rules installed, OFF = rules removed).
            Uses `claude -p --output-format json` (real usage + total_cost_usd), interleaved ON/OFF,
            plus an optional correctness gate (--check "pytest -q"). Savings only count if the gate passes.
2) report - reads Claude Code transcripts (~/.claude/projects/*/*.jsonl) and compares sessions
            from an ON project dir vs an OFF project dir (or any two substrings of the dir name).

Cost is shown in "input-equivalent tokens" (model-price independent):
    units = input + 1.25*cache_write + 0.10*cache_read + 5*output
Pass --usd-per-mtok-input 3 (your model's input price) to also see an USD estimate.
Cache-write 1h tier (2x) is not modelled; real billing = your provider dashboard.
"""
import argparse, json, os, statistics, subprocess, sys, time
from pathlib import Path

W_CW, W_CR, W_OUT = 1.25, 0.10, 5.0


def units(u):
    return u['in'] + W_CW * u['cw'] + W_CR * u['cr'] + W_OUT * u['out']


def blank():
    return {'in': 0, 'out': 0, 'cr': 0, 'cw': 0, 'turns': 0, 'tool_result_bytes': 0,
            'reads': 0, 'reads_whole': 0, 'bash': 0, 'subagents': 0}


def _res_bytes(block):
    c = block.get('content')
    if isinstance(c, str):
        return len(c.encode('utf-8', 'replace'))
    if isinstance(c, list):
        return sum(len((x.get('text') or '').encode('utf-8', 'replace')) for x in c if isinstance(x, dict))
    return 0


def parse_transcript(path):
    """-> usage/behaviour totals for one transcript file (dedupes streamed duplicates by message id)."""
    seen, t = {}, blank()
    seen_tools, seen_results = set(), set()
    with open(path, encoding='utf-8', errors='replace') as fh:
        lines = fh.readlines()
    for line in lines:
        try:
            o = json.loads(line)
        except ValueError:
            continue
        m = o.get('message') or {}
        content = m.get('content') if isinstance(m.get('content'), list) else []
        if o.get('type') == 'assistant' and m.get('usage'):
            u = m['usage']
            seen[m.get('id') or f"{path}:{len(seen)}"] = (
                u.get('input_tokens', 0), u.get('output_tokens', 0),
                u.get('cache_read_input_tokens', 0), u.get('cache_creation_input_tokens', 0))
            for b in content:
                if isinstance(b, dict) and b.get('type') == 'tool_use':
                    if b.get('id') in seen_tools:
                        continue  # same block repeated by streaming
                    if b.get('id'):
                        seen_tools.add(b['id'])
                    name, inp = b.get('name'), b.get('input') or {}
                    if name == 'Read':
                        t['reads'] += 1
                        if 'limit' not in inp and 'offset' not in inp:
                            t['reads_whole'] += 1
                    elif name == 'Bash':
                        t['bash'] += 1
                    elif name in ('Task', 'Agent'):
                        t['subagents'] += 1
        elif o.get('type') == 'user':
            for b in content:
                if isinstance(b, dict) and b.get('type') == 'tool_result':
                    rid = b.get('tool_use_id')
                    if rid and rid in seen_results:
                        continue
                    if rid:
                        seen_results.add(rid)
                    t['tool_result_bytes'] += _res_bytes(b)
    for i, ou, cr, cw in seen.values():
        t['in'] += i; t['out'] += ou; t['cr'] += cr; t['cw'] += cw; t['turns'] += 1
    return t


def collect(root, needle):
    sessions = []
    for d in sorted(Path(root).expanduser().iterdir()) if Path(root).expanduser().is_dir() else []:
        if needle in d.name:
            for f in sorted(d.glob('*.jsonl')):
                t = parse_transcript(f)
                if t['turns']:
                    sessions.append((f.name, t))
    return sessions


def med(xs):
    return statistics.median(xs) if xs else 0


def summarize(label, rows, usd):
    if not rows:
        print(f'{label}: no sessions found'); return None
    us = [units(t) for _, t in rows]
    s = {'n': len(rows), 'units': med(us), 'turns': med([t['turns'] for _, t in rows]),
         'out': med([t['out'] for _, t in rows]), 'tool_kb': med([t['tool_result_bytes'] / 1024 for _, t in rows]),
         'reads_whole': med([t['reads_whole'] for _, t in rows])}
    print(f"{label:4} n={s['n']:<3} median units={s['units']:>12,.0f}  turns={s['turns']:>5.0f}  "
          f"output_tok={s['out']:>8,.0f}  tool_results={s['tool_kb']:>8,.0f} KB  whole-file Reads={s['reads_whole']:.0f}"
          + (f"  ~${s['units'] * usd / 1e6:,.2f}" if usd else ''))
    return s


def verdict(on, off):
    if not on or not off:
        return
    d = (off['units'] - on['units']) / off['units'] * 100 if off['units'] else 0
    print(f"\nMedian saving (OFF -> ON): {d:+.1f}% in input-equivalent units "
          f"({'ON cheaper' if d > 0.5 else 'ON more expensive' if d < -0.5 else 'no meaningful difference'}).")
    if min(on['n'], off['n']) < 5:
        print('WARNING: fewer than 5 runs per side - treat as anecdote, not evidence (agent runs vary a lot).')


def cmd_report(a):
    on = summarize('ON', collect(a.root, a.on), a.usd)
    off = summarize('OFF', collect(a.root, a.off), a.usd)
    verdict(on, off)


def run_claude(cwd, prompt, extra):
    t0 = time.time()
    p = subprocess.run(['claude', '-p', prompt, '--output-format', 'json', *extra], cwd=cwd,
                       capture_output=True, text=True)
    try:
        j = json.loads(p.stdout)
    except ValueError:
        return {'error': (p.stderr or p.stdout)[:300], 'secs': time.time() - t0}
    u = j.get('usage') or {}
    return {'in': u.get('input_tokens', 0), 'out': u.get('output_tokens', 0),
            'cr': u.get('cache_read_input_tokens', 0), 'cw': u.get('cache_creation_input_tokens', 0),
            'turns': j.get('num_turns'), 'cost_usd': j.get('total_cost_usd'), 'secs': time.time() - t0,
            'session': j.get('session_id')}


def cmd_bench(a):
    prompt = Path(a.prompt_file).read_text(encoding='utf-8')
    extra = a.claude_args.split() if a.claude_args else []
    out = Path(a.out); rows = {'ON': [], 'OFF': []}
    for i in range(a.runs):
        for label, wt in (('ON', a.on_dir), ('OFF', a.off_dir)) if i % 2 == 0 else (('OFF', a.off_dir), ('ON', a.on_dir)):
            if a.reset:  # restore the worktree to a clean state before each run
                subprocess.run(a.reset, shell=True, cwd=wt, check=False)
            r = run_claude(wt, prompt, extra)
            if a.check and 'error' not in r:
                r['gate_pass'] = subprocess.run(a.check, shell=True, cwd=wt, capture_output=True).returncode == 0
            r.update(label=label, run=i)
            with open(out, 'a', encoding='utf-8') as f:
                f.write(json.dumps(r) + '\n')
            print(label, i, {k: r.get(k) for k in ('turns', 'cost_usd', 'secs', 'gate_pass', 'error')})
            if 'error' not in r and (not a.check or r.get('gate_pass')):
                rows[label].append(r)
    print('\n(only runs that passed the correctness gate are compared)')
    cmd_compare_rows(rows, a.usd)


def cmd_compare_rows(rows, usd):
    s = {}
    for label, rs in rows.items():
        if not rs:
            print(f'{label}: no valid runs'); continue
        us = [units(r) for r in rs]; costs = [r['cost_usd'] for r in rs if r.get('cost_usd') is not None]
        s[label] = {'n': len(rs), 'units': med(us), 'turns': med([r['turns'] or 0 for r in rs]), 'cost': med(costs) if costs else None}
        print(f"{label:4} n={len(rs):<3} median units={med(us):>12,.0f}  turns={s[label]['turns']:.0f}  "
              f"secs={med([r['secs'] for r in rs]):.0f}" + (f"  real cost=${med(costs):.2f}" if costs else ''))
    verdict(s.get('ON'), s.get('OFF'))
    on, off = s.get('ON'), s.get('OFF')
    if on and off and on.get('cost') and off.get('cost'):
        print(f"Real billed cost (total_cost_usd, median): {(off['cost'] - on['cost']) / off['cost'] * 100:+.1f}% (OFF -> ON)")


def cmd_compare(a):
    rows = {'ON': [], 'OFF': []}
    for line in open(a.file, encoding='utf-8'):
        r = json.loads(line)
        if 'error' not in r and r.get('gate_pass', True):
            rows[r['label']].append(r)
    cmd_compare_rows(rows, a.usd)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--usd-per-mtok-input', dest='usd', type=float, default=0.0)
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('report', help='compare transcripts of two project dirs')
    r.add_argument('--root', default='~/.claude/projects')
    r.add_argument('--on', required=True, help='substring of the ON project dir name')
    r.add_argument('--off', required=True, help='substring of the OFF project dir name')
    r.set_defaults(fn=cmd_report)
    b = sub.add_parser('bench', help='run the same task N times ON vs OFF via claude -p')
    b.add_argument('--on-dir', required=True); b.add_argument('--off-dir', required=True)
    b.add_argument('--prompt-file', required=True); b.add_argument('--runs', type=int, default=5)
    b.add_argument('--check', help='correctness gate command, e.g. "pytest -q" (exit 0 = pass)')
    b.add_argument('--reset', help='command run in the worktree before each run, e.g. "git checkout -- . && git clean -fd"')
    b.add_argument('--claude-args', default='', help='extra args, e.g. "--model sonnet --permission-mode acceptEdits"')
    b.add_argument('--out', default='ab_runs.jsonl'); b.set_defaults(fn=cmd_bench)
    c = sub.add_parser('compare', help='re-summarize a saved ab_runs.jsonl')
    c.add_argument('file'); c.set_defaults(fn=cmd_compare)
    a = ap.parse_args()
    a.fn(a)


if __name__ == '__main__':
    sys.exit(main())
