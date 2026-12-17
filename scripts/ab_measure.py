#!/usr/bin/env python3
"""Universal Agent A/B savings & efficiency meter (offline, stdlib only).

Three ways to measure efficiency and "loss without Universal Agent":

1) microbench - deterministic offline measurement on THIS repository (no API calls):
                index speed (cold vs warm stat-cache), symbol coverage, whole-file vs outline/show
                byte/token ratios, and optional sample command quiet_run compression.
2) report     - reads session transcripts (Claude Code, Codex CLI, Gemini CLI, generic JSONL) and
                reports real token usage, input-equivalent units, and rule compliance score.
3) bench      - same task N times ON vs OFF in two git worktrees (or --auto-worktrees), with an
                optional test gate (--check "pytest -q"), bootstrap 95% CI, and "loss without UA".

Cost is shown in "input-equivalent tokens" (model-price independent):
    units = input + 1.25*cache_write + 0.10*cache_read + 5*output
Pass --usd-per-mtok-input 3 (your model's input price) to also see an USD estimate.
"""
import argparse
import json
import math
import os
import random
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import project_index  # noqa: E402
import quiet_run  # noqa: E402
import ua_symbols  # noqa: E402

W_CW, W_CR, W_OUT = 1.25, 0.10, 5.0
RAW_TEST_RE = re.compile(
    r'\b(?:pytest|python\s+-m\s+(?:unittest|pytest)|py\s+-3\s+-m\s+(?:unittest|pytest)|'
    r'flutter\s+test|npm\s+test|pnpm\s+test|yarn\s+test|cargo\s+test|go\s+test|'
    r'dotnet\s+test|swift\s+test|jest|vitest)\b',
    re.I,
)


def units(u):
    return u['in'] + W_CW * u['cw'] + W_CR * u['cr'] + W_OUT * u['out']


def blank():
    return {
        'in': 0, 'out': 0, 'cr': 0, 'cw': 0, 'turns': 0, 'tool_result_bytes': 0,
        'reads': 0, 'reads_whole': 0, 'bash': 0, 'subagents': 0,
        'ua_cmds': 0, 'raw_test_cmds': 0, 'tool_result_sizes': [],
    }


def med(xs):
    return statistics.median(xs) if xs else 0


def percentile(xs, p):
    if not xs:
        return 0.0
    s = sorted(xs)
    if len(s) == 1:
        return float(s[0])
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(s[int(k)])
    return float(s[f] * (c - k) + s[c] * (k - f))


def bootstrap_saving_ci(on_vals, off_vals, resamples=2000, seed=42):
    """Return (low_pct, high_pct) 95% bootstrap CI for (med(OFF) - med(ON)) / med(OFF) * 100."""
    if len(on_vals) < 3 or len(off_vals) < 3:
        return None
    rng = random.Random(seed)
    diffs = []
    n_on, n_off = len(on_vals), len(off_vals)
    for _ in range(resamples):
        s_on = [on_vals[rng.randrange(n_on)] for _ in range(n_on)]
        s_off = [off_vals[rng.randrange(n_off)] for _ in range(n_off)]
        m_off = statistics.median(s_off)
        if m_off > 0:
            diffs.append((m_off - statistics.median(s_on)) / m_off * 100.0)
    if not diffs:
        return None
    return round(percentile(diffs, 2.5), 1), round(percentile(diffs, 97.5), 1)


def _res_bytes(block):
    c = block.get('content')
    if isinstance(c, str):
        return len(c.encode('utf-8', 'replace'))
    if isinstance(c, list):
        return sum(len((x.get('text') or '').encode('utf-8', 'replace')) for x in c if isinstance(x, dict))
    return 0


def _classify_cmd(cmd_str, t):
    if not isinstance(cmd_str, str):
        return
    if 'project_index.py' in cmd_str or 'quiet_run.py' in cmd_str:
        t['ua_cmds'] += 1
    elif RAW_TEST_RE.search(cmd_str):
        t['raw_test_cmds'] += 1


def _parse_claude_records(objs, path):
    seen, t = {}, blank()
    seen_tools, seen_results = set(), set()
    for o in objs:
        m = o.get('message') or {}
        content = m.get('content') if isinstance(m.get('content'), list) else []
        if o.get('type') == 'assistant' and m.get('usage'):
            u = m['usage']
            seen[m.get('id') or f'{path}:{len(seen)}'] = (
                u.get('input_tokens', 0), u.get('output_tokens', 0),
                u.get('cache_read_input_tokens', 0), u.get('cache_creation_input_tokens', 0),
            )
            for b in content:
                if isinstance(b, dict) and b.get('type') == 'tool_use':
                    if b.get('id') in seen_tools:
                        continue
                    if b.get('id'):
                        seen_tools.add(b['id'])
                    name, inp = b.get('name'), b.get('input') or {}
                    if name == 'Read':
                        t['reads'] += 1
                        if 'limit' not in inp and 'offset' not in inp:
                            t['reads_whole'] += 1
                    elif name == 'Bash':
                        t['bash'] += 1
                        _classify_cmd(inp.get('command', ''), t)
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
                    sz = _res_bytes(b)
                    t['tool_result_bytes'] += sz
                    t['tool_result_sizes'].append(sz)
    for i, ou, cr, cw in seen.values():
        t['in'] += i; t['out'] += ou; t['cr'] += cr; t['cw'] += cw; t['turns'] += 1
    return t


def _parse_codex_records(objs):
    t = blank()
    for o in objs:
        u = o.get('usage')
        if not u and isinstance(o.get('payload'), dict):
            u = o['payload'].get('usage') or (o['payload'].get('info') or {}).get('last_token_usage')
        if isinstance(u, dict) and ('input_tokens' in u or 'output_tokens' in u):
            inp = int(u.get('input_tokens', 0) or 0)
            cr = int(u.get('cached_input_tokens', u.get('cache_read_input_tokens', 0)) or 0)
            out = int(u.get('output_tokens', 0) or 0)
            t['in'] += max(0, inp - cr)
            t['cr'] += cr
            t['out'] += out
            t['turns'] += 1
        item = o.get('item') if isinstance(o.get('item'), dict) else o
        if not isinstance(item, dict):
            continue
        itype = item.get('type', '')
        tool_name = (item.get('name') or item.get('tool') or '').lower()
        if itype in ('command_execution', 'shell_call') or tool_name in ('exec_command', 'shell', 'bash'):
            t['bash'] += 1
            cmd = item.get('command') or (item.get('arguments') or {}).get('command', '')
            if isinstance(cmd, list):
                cmd = ' '.join(str(x) for x in cmd)
            _classify_cmd(cmd, t)
            out_txt = item.get('aggregated_output') or item.get('output') or ''
            if isinstance(out_txt, str) and out_txt:
                sz = len(out_txt.encode('utf-8', 'replace'))
                t['tool_result_bytes'] += sz
                t['tool_result_sizes'].append(sz)
        elif tool_name in ('read_file', 'read'):
            t['reads'] += 1
            args = item.get('arguments') if isinstance(item.get('arguments'), dict) else {}
            if not any(k in args for k in ('limit', 'offset', 'start_line', 'end_line')):
                t['reads_whole'] += 1
    return t


def _parse_gemini_records(objs):
    t = blank()
    for o in objs:
        msgs = o.get('messages') if isinstance(o.get('messages'), list) else [o]
        for m in msgs:
            if not isinstance(m, dict):
                continue
            tok = m.get('tokens') or m.get('usageMetadata') or m.get('usage')
            if isinstance(tok, dict) and any(k in tok for k in ('input', 'promptTokenCount', 'input_tokens')):
                inp = int(tok.get('input', tok.get('promptTokenCount', tok.get('input_tokens', 0))) or 0)
                cr = int(tok.get('cached', tok.get('cachedContentTokenCount', tok.get('cache_read_input_tokens', 0))) or 0)
                out = int(tok.get('output', tok.get('candidatesTokenCount', tok.get('output_tokens', 0))) or 0)
                t['in'] += max(0, inp - cr)
                t['cr'] += cr
                t['out'] += out
                t['turns'] += 1
            for tc in m.get('toolCalls', []) if isinstance(m.get('toolCalls'), list) else []:
                if not isinstance(tc, dict):
                    continue
                tname = (tc.get('name') or '').lower()
                args = tc.get('args') if isinstance(tc.get('args'), dict) else {}
                if tname in ('read_file', 'read'):
                    t['reads'] += 1
                    if not any(k in args for k in ('limit', 'offset', 'start_line', 'end_line')):
                        t['reads_whole'] += 1
                elif tname in ('run_shell_command', 'run_command', 'bash', 'shell'):
                    t['bash'] += 1
                    _classify_cmd(args.get('command', args.get('CommandLine', '')), t)
                res = tc.get('result') or tc.get('output')
                if isinstance(res, str) and res:
                    sz = len(res.encode('utf-8', 'replace'))
                    t['tool_result_bytes'] += sz
                    t['tool_result_sizes'].append(sz)
    return t


def _parse_generic_records(objs):
    t = blank()
    for o in objs:
        u = o.get('usage') if isinstance(o.get('usage'), dict) else o
        if not isinstance(u, dict):
            continue
        inp = u.get('input_tokens', u.get('in'))
        out = u.get('output_tokens', u.get('out'))
        if inp is None and out is None:
            continue
        t['in'] += int(inp or 0)
        t['out'] += int(out or 0)
        t['cr'] += int(u.get('cache_read_input_tokens', u.get('cr', u.get('cached_input_tokens', 0))) or 0)
        t['cw'] += int(u.get('cache_creation_input_tokens', u.get('cw', 0)) or 0)
        t['turns'] += 1
    return t


def _detect_agent_schema(objs):
    for o in objs:
        if o.get('type') in ('assistant', 'user') and isinstance(o.get('message'), dict):
            return 'claude'
        if o.get('type') in ('turn.completed', 'item.completed', 'thread.started') or (
            isinstance(o.get('usage'), dict) and 'cached_input_tokens' in o['usage']
        ):
            return 'codex'
        if 'messages' in o or 'tokens' in o or 'usageMetadata' in o:
            return 'gemini'
    return 'generic'


def parse_transcript(path, agent='auto'):
    """-> usage/behaviour totals for one transcript file (supports Claude, Codex, Gemini, generic)."""
    raw_text = Path(path).read_text(encoding='utf-8', errors='replace')
    objs = []
    stripped = raw_text.strip()
    if stripped.startswith('{') and not '\n{' in stripped:
        try:
            doc = json.loads(stripped)
            if isinstance(doc, dict):
                objs = [doc]
        except ValueError:
            objs = []
    if not objs:
        for line in raw_text.splitlines():
            try:
                o = json.loads(line)
                if isinstance(o, dict):
                    objs.append(o)
            except ValueError:
                continue
    schema = _detect_agent_schema(objs) if agent == 'auto' else agent
    if schema == 'claude':
        return _parse_claude_records(objs, path)
    if schema == 'codex':
        return _parse_codex_records(objs)
    if schema == 'gemini':
        return _parse_gemini_records(objs)
    return _parse_generic_records(objs)


def collect(root, needle, agent='auto'):
    sessions = []
    base = Path(root).expanduser()
    if not base.is_dir():
        return sessions
    for d in sorted(base.iterdir()):
        if d.is_dir() and needle in d.name:
            for f in sorted(list(d.glob('*.jsonl')) + list(d.glob('*.json'))):
                t = parse_transcript(f, agent=agent)
                if t['turns']:
                    sessions.append((f.name, t))
    return sessions


def _summarize_sessions(label, rows, usd):
    if not rows:
        return None
    us = [units(t) for _, t in rows]
    reads_tot = sum(t['reads'] for _, t in rows)
    reads_whole_tot = sum(t['reads_whole'] for _, t in rows)
    ua_tot = sum(t['ua_cmds'] for _, t in rows)
    raw_test_tot = sum(t['raw_test_cmds'] for _, t in rows)
    all_res = [sz for _, t in rows for sz in t.get('tool_result_sizes', [])]
    whole_pct = round(100.0 * reads_whole_tot / reads_tot, 1) if reads_tot else 0.0
    s = {
        'label': label,
        'n': len(rows),
        'units': med(us),
        'p25_units': percentile(us, 25),
        'p75_units': percentile(us, 75),
        'turns': med([t['turns'] for _, t in rows]),
        'out': med([t['out'] for _, t in rows]),
        'tool_kb': med([t['tool_result_bytes'] / 1024 for _, t in rows]),
        'tool_p90_kb': round(percentile(all_res, 90) / 1024, 1) if all_res else 0.0,
        'reads_whole': med([t['reads_whole'] for _, t in rows]),
        'whole_read_pct': whole_pct,
        'ua_cmds': ua_tot,
        'raw_test_cmds': raw_test_tot,
        'est_usd': round(med(us) * usd / 1e6, 2) if usd else None,
        '_units_list': us,
    }
    return s


def summarize(label, rows, usd):
    s = _summarize_sessions(label, rows, usd)
    if not s:
        print(f'{label}: no sessions found')
        return None
    print(
        f"{label:4} n={s['n']:<3} median units={s['units']:>12,.0f}  turns={s['turns']:>5.0f}  "
        f"output_tok={s['out']:>8,.0f}  tool_results={s['tool_kb']:>8,.0f} KB  "
        f"whole-file Reads={s['reads_whole']:.0f} ({s['whole_read_pct']:.0f}%)  "
        f"ua_cmds={s['ua_cmds']} raw_tests={s['raw_test_cmds']}"
        + (f"  ~${s['est_usd']:,.2f}" if s['est_usd'] is not None else '')
    )
    return s


def verdict(on, off):
    if not on or not off:
        return None
    d = (off['units'] - on['units']) / off['units'] * 100 if off['units'] else 0.0
    loss_pct = (off['units'] - on['units']) / on['units'] * 100 if on['units'] else 0.0
    ci = bootstrap_saving_ci(on.get('_units_list', []), off.get('_units_list', []))
    ci_txt = f' [95% CI: {ci[0]:+.1f}% to {ci[1]:+.1f}%]' if ci else ''
    print(
        f"\nMedian saving (OFF -> ON): {d:+.1f}%{ci_txt} in input-equivalent units "
        f"({'ON cheaper' if d > 0.5 else 'ON more expensive' if d < -0.5 else 'no meaningful difference'})."
    )
    print(f"Loss without UA (ON -> OFF): {loss_pct:+.1f}% extra context units.")
    if min(on['n'], off['n']) < 5:
        print('WARNING: fewer than 5 runs per side - treat as anecdote, not evidence (agent runs vary a lot).')
    return {'saving_pct': round(d, 1), 'loss_without_ua_pct': round(loss_pct, 1), 'ci_95': ci}


def cmd_report(a):
    on_rows = collect(a.root, a.on, agent=a.agent)
    off_rows = collect(a.root, a.off, agent=a.agent)
    if a.format == 'text':
        on = summarize('ON', on_rows, a.usd)
        off = summarize('OFF', off_rows, a.usd)
        verdict(on, off)
        return
    on = _summarize_sessions('ON', on_rows, a.usd)
    off = _summarize_sessions('OFF', off_rows, a.usd)
    payload = _build_comparison_payload(on, off)
    if a.format == 'json':
        print(json.dumps(payload, indent=2))
    else:
        print(_render_comparison_markdown(payload, title='Transcript Audit & Compliance Report'))


def _resolve_exe(name):
    return shutil.which(name) or name


def _split_args(args_str):
    return shlex.split(args_str, posix=(os.name != 'nt')) if args_str else []


def run_agent(runner, cwd, prompt, extra, runner_cmd=''):
    t0 = time.time()
    prompt_file = None
    try:
        if runner == 'claude':
            cmd = [_resolve_exe('claude'), '-p', prompt, '--output-format', 'json', *extra]
            p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace')
            j = json.loads(p.stdout)
            u = j.get('usage') or {}
            return {
                'in': u.get('input_tokens', 0), 'out': u.get('output_tokens', 0),
                'cr': u.get('cache_read_input_tokens', 0), 'cw': u.get('cache_creation_input_tokens', 0),
                'turns': j.get('num_turns'), 'cost_usd': j.get('total_cost_usd'),
                'secs': time.time() - t0, 'session': j.get('session_id'),
            }
        if runner == 'codex':
            cmd = [_resolve_exe('codex'), 'exec', '--json', prompt, *extra]
            p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace')
            objs = []
            for ln in p.stdout.splitlines():
                try:
                    o = json.loads(ln)
                    if isinstance(o, dict):
                        objs.append(o)
                except ValueError:
                    continue
            tr = _parse_codex_records(objs)
            if not tr['turns']:
                return {'error': (p.stderr or p.stdout)[:300], 'secs': time.time() - t0}
            return {
                'in': tr['in'], 'out': tr['out'], 'cr': tr['cr'], 'cw': tr['cw'],
                'turns': tr['turns'], 'cost_usd': None, 'secs': time.time() - t0,
            }
        if runner == 'gemini':
            cmd = [_resolve_exe('gemini'), '-p', prompt, '--output-format', 'json', *extra]
            p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace')
            j = json.loads(p.stdout)
            tr = _parse_gemini_records([j])
            stats = j.get('stats') or {}
            if not tr['turns'] and isinstance(stats, dict):
                # Fallback for Gemini CLI JSON stats schema
                models = stats.get('models') or {}
                for mv in models.values():
                    tok = (mv or {}).get('tokens') or {}
                    inp = int(tok.get('input', tok.get('prompt', 0)) or 0)
                    cr = int(tok.get('cached', 0) or 0)
                    tr['in'] += max(0, inp - cr)
                    tr['cr'] += cr
                    tr['out'] += int(tok.get('candidates', tok.get('output', 0)) or 0)
                    tr['turns'] += int(((mv or {}).get('api') or {}).get('totalRequests', 1) or 1)
            if not tr['turns']:
                return {'error': (p.stderr or p.stdout)[:300], 'secs': time.time() - t0}
            return {
                'in': tr['in'], 'out': tr['out'], 'cr': tr['cr'], 'cw': tr['cw'],
                'turns': tr['turns'], 'cost_usd': None, 'secs': time.time() - t0,
            }
        if runner == 'custom':
            if not runner_cmd:
                return {'error': '--runner-cmd is required for --runner custom', 'secs': 0.0}
            with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf-8') as tf:
                tf.write(prompt)
                prompt_file = tf.name
            rendered = runner_cmd.format(prompt_file=prompt_file, cwd=str(cwd))
            p = subprocess.run(
                _split_args(rendered) + extra,
                cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace',
            )
            j = json.loads(p.stdout)
            u = j.get('usage') or j
            return {
                'in': int(u.get('input_tokens', u.get('in', 0)) or 0),
                'out': int(u.get('output_tokens', u.get('out', 0)) or 0),
                'cr': int(u.get('cache_read_input_tokens', u.get('cr', 0)) or 0),
                'cw': int(u.get('cache_creation_input_tokens', u.get('cw', 0)) or 0),
                'turns': j.get('num_turns', j.get('turns', 1)),
                'cost_usd': j.get('total_cost_usd', j.get('cost_usd')),
                'secs': time.time() - t0,
            }
        return {'error': f'unknown runner {runner}', 'secs': 0.0}
    except (OSError, ValueError, KeyError, TypeError) as e:
        return {'error': str(e)[:300], 'secs': time.time() - t0}
    finally:
        if prompt_file:
            try:
                Path(prompt_file).unlink()
            except OSError:
                pass


def run_claude(cwd, prompt, extra):
    return run_agent('claude', cwd, prompt, extra)


def _prepare_auto_worktrees(repo_dir, profile):
    repo = Path(repo_dir).resolve()
    tmp = tempfile.TemporaryDirectory(prefix='ua-ab-')
    base = Path(tmp.name)
    on_wt, off_wt = base / 'on', base / 'off'
    subprocess.run(['git', 'worktree', 'add', '--detach', str(on_wt), 'HEAD'], cwd=repo, check=True)
    subprocess.run(['git', 'worktree', 'add', '--detach', str(off_wt), 'HEAD'], cwd=repo, check=True)
    installer = str(HERE / 'ua_install.py')
    subprocess.run([sys.executable, installer, 'install', '--target', str(on_wt), '--profile', profile], check=True)
    subprocess.run([sys.executable, installer, 'uninstall', '--target', str(off_wt), '--all'], check=True)
    return tmp, repo, on_wt, off_wt


def cmd_bench(a):
    if a.suite:
        suite = json.loads(Path(a.suite).read_text(encoding='utf-8'))
        tasks = [
            {'name': item.get('name', Path(item['prompt_file']).stem),
             'prompt': Path(item['prompt_file']).read_text(encoding='utf-8'),
             'check': item.get('check') or a.check}
            for item in suite
        ]
    elif a.prompt_file:
        tasks = [{'name': Path(a.prompt_file).stem, 'prompt': Path(a.prompt_file).read_text(encoding='utf-8'), 'check': a.check}]
    else:
        sys.exit('Pass --prompt-file or --suite.')

    extra = _split_args(a.extra_args or a.claude_args)
    out = Path(a.out)
    rows = {'ON': [], 'OFF': []}
    counts = {'ON': [0, 0], 'OFF': [0, 0]}  # attempted, passed
    wt_ctx = None
    try:
        if a.auto_worktrees:
            wt_ctx, repo, on_dir, off_dir = _prepare_auto_worktrees(a.repo, a.profile)
        else:
            if not a.on_dir or not a.off_dir:
                sys.exit('Pass --on-dir and --off-dir, or use --auto-worktrees.')
            repo, on_dir, off_dir = None, a.on_dir, a.off_dir

        for task in tasks:
            for i in range(a.runs):
                order = (('ON', on_dir), ('OFF', off_dir)) if i % 2 == 0 else (('OFF', off_dir), ('ON', on_dir))
                for label, wt in order:
                    if a.reset:
                        subprocess.run(a.reset, shell=True, cwd=wt, check=False)
                    r = run_agent(a.runner, wt, task['prompt'], extra, runner_cmd=a.runner_cmd)
                    counts[label][0] += 1
                    if task['check'] and 'error' not in r:
                        r['gate_pass'] = subprocess.run(task['check'], shell=True, cwd=wt, capture_output=True).returncode == 0
                    r.update(label=label, run=i, task=task['name'], runner=a.runner)
                    with open(out, 'a', encoding='utf-8') as f:
                        f.write(json.dumps(r) + '\n')
                    if a.format == 'text':
                        print(task['name'], label, i, {k: r.get(k) for k in ('turns', 'cost_usd', 'secs', 'gate_pass', 'error')})
                    if 'error' not in r and (not task['check'] or r.get('gate_pass')):
                        counts[label][1] += 1
                        rows[label].append(r)
    finally:
        if wt_ctx is not None:
            for wt in (on_dir, off_dir):
                subprocess.run(['git', 'worktree', 'remove', '--force', str(wt)], cwd=repo, capture_output=True, check=False)
            wt_ctx.cleanup()

    if a.format == 'text':
        print('\n(only runs that passed the correctness gate are compared)')
    cmd_compare_rows(rows, a.usd, counts=counts, fmt=a.format)


def _summarize_bench_rows(label, rs, usd, counts=None):
    if not rs:
        return None
    us = [units(r) for r in rs]
    costs = [r['cost_usd'] for r in rs if r.get('cost_usd') is not None]
    att, pas = counts.get(label, (len(rs), len(rs))) if counts else (len(rs), len(rs))
    return {
        'label': label,
        'n': len(rs),
        'attempted': att,
        'pass_rate_pct': round(100.0 * pas / att, 1) if att else 100.0,
        'units': med(us),
        'p25_units': percentile(us, 25),
        'p75_units': percentile(us, 75),
        'turns': med([r.get('turns') or 0 for r in rs]),
        'secs': med([r.get('secs') or 0 for r in rs]),
        'cost': med(costs) if costs else None,
        'est_usd': round(med(us) * usd / 1e6, 2) if usd else None,
        '_units_list': us,
    }


def _build_comparison_payload(on, off):
    def _clean(s):
        if not s:
            return None
        return {k: v for k, v in s.items() if not k.startswith('_')}

    delta = None
    if on and off:
        save_pct = (off['units'] - on['units']) / off['units'] * 100 if off['units'] else 0.0
        loss_pct = (off['units'] - on['units']) / on['units'] * 100 if on['units'] else 0.0
        ci = bootstrap_saving_ci(on.get('_units_list', []), off.get('_units_list', []))
        cost_save = None
        cost_loss = None
        if on.get('cost') and off.get('cost'):
            cost_save = round((off['cost'] - on['cost']) / off['cost'] * 100, 1)
            cost_loss = round((off['cost'] - on['cost']) / on['cost'] * 100, 1)
        delta = {
            'saving_pct_off_to_on': round(save_pct, 1),
            'loss_pct_without_ua': round(loss_pct, 1),
            'ci_95_pct': ci,
            'turns_delta': round(on['turns'] - off['turns'], 1),
            'secs_delta': round(on.get('secs', 0) - off.get('secs', 0), 1),
            'billed_cost_saving_pct': cost_save,
            'billed_cost_loss_pct': cost_loss,
        }
    return {'ON': _clean(on), 'OFF': _clean(off), 'comparison': delta}


def _render_comparison_markdown(payload, title='Universal Agent A/B Comparison'):
    on, off, cmp_d = payload['ON'], payload['OFF'], payload['comparison']
    lines = [
        f'## {title}',
        '',
        '| Variant | Valid Runs | Median Units (IQR) | Turns | Secs | Cost |',
        '|---|---:|---:|---:|---:|---:|',
    ]
    for label, s in (('ON (with UA)', on), ('OFF (without UA)', off)):
        if not s:
            lines.append(f'| {label} | 0 | - | - | - | - |')
            continue
        iqr = f"{s['units']:,.0f} ({s['p25_units']:,.0f}–{s['p75_units']:,.0f})"
        cost_val = s.get('cost') if s.get('cost') is not None else s.get('est_usd')
        cost_s = f'${cost_val:.2f}' if cost_val is not None else 'n/a'
        lines.append(f"| {label} | {s['n']} | {iqr} | {s['turns']:.0f} | {s.get('secs', 0):.0f} | {cost_s} |")
    if cmp_d:
        ci = cmp_d.get('ci_95_pct')
        ci_s = f" (95% CI: {ci[0]:+.1f}% to {ci[1]:+.1f}%)" if ci else ''
        lines.extend([
            '',
            f"- **Saving with UA (`OFF -> ON`):** `{cmp_d['saving_pct_off_to_on']:+.1f}%`{ci_s}",
            f"- **Loss without UA (`ON -> OFF`):** `{cmp_d['loss_pct_without_ua']:+.1f}%` extra input-equivalent units",
            f"- **Turns / Time delta:** `{cmp_d['turns_delta']:+.1f}` turns, `{cmp_d['secs_delta']:+.1f}s`",
        ])
    return '\n'.join(lines)


def cmd_compare_rows(rows, usd, counts=None, fmt='text'):
    on = _summarize_bench_rows('ON', rows.get('ON', []), usd, counts=counts)
    off = _summarize_bench_rows('OFF', rows.get('OFF', []), usd, counts=counts)
    if fmt == 'json':
        print(json.dumps(_build_comparison_payload(on, off), indent=2))
        return
    if fmt == 'markdown':
        print(_render_comparison_markdown(_build_comparison_payload(on, off)))
        return

    for label, s in (('ON', on), ('OFF', off)):
        if not s:
            print(f'{label}: no valid runs')
            continue
        cost_s = f"  real cost=${s['cost']:.2f}" if s['cost'] is not None else (f"  ~${s['est_usd']:.2f}" if s['est_usd'] is not None else '')
        pass_s = f"  pass={s['pass_rate_pct']:.0f}%" if counts else ''
        print(
            f"{label:4} n={s['n']:<3} median units={s['units']:>12,.0f} "
            f"(IQR {s['p25_units']:,.0f}-{s['p75_units']:,.0f})  "
            f"turns={s['turns']:.0f}  secs={s['secs']:.0f}{pass_s}{cost_s}"
        )
    verdict(on, off)
    if on and off and on.get('cost') and off.get('cost'):
        save_c = (off['cost'] - on['cost']) / off['cost'] * 100
        loss_c = (off['cost'] - on['cost']) / on['cost'] * 100
        print(f"Real billed cost (total_cost_usd, median): {save_c:+.1f}% (OFF -> ON) | Loss without UA: {loss_c:+.1f}% (+${off['cost'] - on['cost']:.2f}/run)")


def cmd_compare(a):
    rows = {'ON': [], 'OFF': []}
    counts = {'ON': [0, 0], 'OFF': [0, 0]}
    with open(a.file, encoding='utf-8') as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            lbl = r.get('label')
            if lbl not in rows:
                continue
            counts[lbl][0] += 1
            if 'error' not in r and r.get('gate_pass', True):
                counts[lbl][1] += 1
                rows[lbl].append(r)
    cmd_compare_rows(rows, a.usd, counts=counts, fmt=a.format)


def run_microbench(root_arg='.', sample_cmd=None):
    """Deterministic offline benchmark of UA structural savings on the target repo (read-only)."""
    root, mode = project_index.resolve_root(root_arg, explicit=(root_arg != '.'))
    t0 = time.perf_counter()
    cold = project_index.scan(root, mode, {}, verify_hash=True)
    cold_ms = round((time.perf_counter() - t0) * 1000, 1)

    t1 = time.perf_counter()
    _ = project_index.scan(root, mode, cold, verify_hash=False)
    warm_ms = round((time.perf_counter() - t1) * 1000, 1)

    code_files = 0
    total_symbols = 0
    gt100, gt300 = [], []
    outline_ratios, show_ratios = [], []
    outline_300_ratios, show_300_ratios = [], []

    for rel, rec in sorted(cold.items()):
        ext = Path(rel).suffix.lower()
        if ext not in project_index.CODE_EXT:
            continue
        code_files += 1
        syms = rec.get('symbol_lines', {})
        total_symbols += len(syms)
        f = root / rel
        try:
            text = f.read_text(encoding='utf-8', errors='replace').replace('\r\n', '\n').replace('\r', '\n')
        except OSError:
            continue
        fbytes = len(text.encode('utf-8'))
        lines = text.split('\n')
        n_lines = len(lines)
        if n_lines <= 100 or not syms or fbytes <= 0:
            continue

        out_txt = '\n'.join(f'{ln}\t{q}' for q, ln in sorted(syms.items(), key=lambda x: x[1])[:200])
        out_bytes = len(out_txt.encode('utf-8'))
        out_ratio = out_bytes / fbytes
        outline_ratios.append(out_ratio)

        sym_items = sorted(syms.items(), key=lambda x: x[1])
        step = max(1, len(sym_items) // 20)
        file_show_ratios = []
        for q, ln in sym_items[::step][:20]:
            s_idx, e_idx = ua_symbols.body_range(ext, lines, ln - 1, 150)
            body = '\n'.join(lines[s_idx:min(e_idx + 1, s_idx + 150)])
            file_show_ratios.append(len(body.encode('utf-8')) / fbytes)
        med_show_ratio = statistics.median(file_show_ratios) if file_show_ratios else 1.0
        show_ratios.extend(file_show_ratios)
        entry = {'file': rel, 'lines': n_lines, 'bytes': fbytes, 'outline_bytes': out_bytes, 'show_med_pct': round(med_show_ratio * 100, 1)}
        gt100.append(entry)
        if n_lines > 300:
            gt300.append(entry)
            outline_300_ratios.append(out_ratio)
            show_300_ratios.extend(file_show_ratios)

    def _stats(ratios):
        if not ratios:
            return {'median_pct_of_file': 0.0, 'p90_pct_of_file': 0.0, 'reduction_pct': 0.0, 'without_ua_multiplier': 1.0}
        med_r = statistics.median(ratios)
        p90_r = percentile(ratios, 90)
        return {
            'median_pct_of_file': round(med_r * 100, 1),
            'p90_pct_of_file': round(p90_r * 100, 1),
            'reduction_pct': round((1.0 - med_r) * 100, 1),
            'without_ua_multiplier': round(1.0 / med_r, 1) if med_r > 0 else 0.0,
        }

    cmd_bench_res = None
    if sample_cmd:
        t_c = time.perf_counter()
        p = subprocess.run(
            _split_args(sample_cmd),
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            check=False,
        )
        raw_out = quiet_run._strip_ansi((p.stdout or '') + (p.stderr or ''))
        raw_lines = raw_out.splitlines()
        shown_lines = quiet_run._extract_pass_summary(raw_lines) if p.returncode == 0 else quiet_run._extract_failure_excerpt(raw_lines, 40)
        raw_b = len(raw_out.encode('utf-8'))
        shown_b = len('\n'.join(shown_lines).encode('utf-8'))
        cmd_bench_res = {
            'cmd': sample_cmd,
            'exit_code': p.returncode,
            'duration_ms': round((time.perf_counter() - t_c) * 1000, 1),
            'raw_bytes': raw_b,
            'shown_bytes': shown_b,
            'reduction_pct': round((raw_b - shown_b) / raw_b * 100, 1) if raw_b > 0 else 0.0,
            'without_ua_multiplier': round(raw_b / shown_b, 1) if shown_b > 0 else 0.0,
        }

    return {
        'workspace': str(root),
        'mode': mode,
        'indexed_files': len(cold),
        'code_files': code_files,
        'total_symbols': total_symbols,
        'cold_scan_ms': cold_ms,
        'warm_scan_ms': warm_ms,
        'files_gt_100_lines': len(gt100),
        'files_gt_300_lines': len(gt300),
        'gt_100_outline': _stats(outline_ratios),
        'gt_100_show': _stats(show_ratios),
        'gt_300_outline': _stats(outline_300_ratios),
        'gt_300_show': _stats(show_300_ratios),
        'sample_cmd': cmd_bench_res,
    }


def _render_microbench_text(mb):
    lines = [
        f"Universal Agent Microbench ({mb['mode']}, read-only structural measurement):",
        f"  Files: {mb['indexed_files']} indexed ({mb['code_files']} code), {mb['total_symbols']} symbols",
        f"  Scan speed: cold={mb['cold_scan_ms']} ms, warm(stat-cache)={mb['warm_scan_ms']} ms",
        f"  Large files: {mb['files_gt_100_lines']} (>100 lines), {mb['files_gt_300_lines']} (>300 lines)",
    ]
    if mb['files_gt_100_lines']:
        o1, s1 = mb['gt_100_outline'], mb['gt_100_show']
        lines.append(
            f"  >100 lines: outline={o1['median_pct_of_file']}% of file (-{o1['reduction_pct']}%) | "
            f"show={s1['median_pct_of_file']}% median (p90 {s1['p90_pct_of_file']}%, without UA={s1['without_ua_multiplier']}x more bytes)"
        )
    if mb['files_gt_300_lines']:
        o3, s3 = mb['gt_300_outline'], mb['gt_300_show']
        lines.append(
            f"  >300 lines: outline={o3['median_pct_of_file']}% of file (-{o3['reduction_pct']}%) | "
            f"show={s3['median_pct_of_file']}% median (p90 {s3['p90_pct_of_file']}%, without UA={s3['without_ua_multiplier']}x more bytes)"
        )
    sc = mb.get('sample_cmd')
    if sc:
        lines.append(
            f"  quiet_run ({sc['cmd']}): {sc['raw_bytes']}B -> {sc['shown_bytes']}B "
            f"(-{sc['reduction_pct']}%, without UA={sc['without_ua_multiplier']}x more log bytes)"
        )
    lines.append('  note: structural compression only (not billed tokens); run `ab_measure.py bench` for real LLM cost.')
    return '\n'.join(lines)


def _render_microbench_markdown(mb):
    lines = [
        f"## Universal Agent Repo Microbench (`{mb['mode']}`)",
        '',
        f"- **Indexed:** {mb['indexed_files']} files ({mb['code_files']} code), **{mb['total_symbols']} symbols**",
        f"- **Scan latency:** `{mb['cold_scan_ms']} ms` cold / `{mb['warm_scan_ms']} ms` warm",
        '',
        '| Scope | Operation | Context Size vs Whole File | Reduction | Without UA Multiplier |',
        '|---|---|---:|---:|---:|',
    ]
    if mb['files_gt_100_lines']:
        o1, s1 = mb['gt_100_outline'], mb['gt_100_show']
        lines.append(f"| Files >100 lines ({mb['files_gt_100_lines']}) | `outline` | {o1['median_pct_of_file']}% (p90 {o1['p90_pct_of_file']}%) | -{o1['reduction_pct']}% | {o1['without_ua_multiplier']}x |")
        lines.append(f"| Files >100 lines ({mb['files_gt_100_lines']}) | `show` (1 symbol) | {s1['median_pct_of_file']}% (p90 {s1['p90_pct_of_file']}%) | -{s1['reduction_pct']}% | {s1['without_ua_multiplier']}x |")
    if mb['files_gt_300_lines']:
        o3, s3 = mb['gt_300_outline'], mb['gt_300_show']
        lines.append(f"| Files >300 lines ({mb['files_gt_300_lines']}) | `outline` | {o3['median_pct_of_file']}% (p90 {o3['p90_pct_of_file']}%) | -{o3['reduction_pct']}% | {o3['without_ua_multiplier']}x |")
        lines.append(f"| Files >300 lines ({mb['files_gt_300_lines']}) | `show` (1 symbol) | {s3['median_pct_of_file']}% (p90 {s3['p90_pct_of_file']}%) | -{s3['reduction_pct']}% | {s3['without_ua_multiplier']}x |")
    sc = mb.get('sample_cmd')
    if sc:
        lines.append(f"| Sample cmd (`{sc['cmd']}`) | `quiet_run` | {sc['shown_bytes']}B / {sc['raw_bytes']}B | -{sc['reduction_pct']}% | {sc['without_ua_multiplier']}x |")
    lines.extend([
        '',
        '> Note: Deterministic structural measurement on this repository (read-only, no API calls). '
        'For real billed tokens and turn count, run `python scripts/ab_measure.py bench --auto-worktrees ...`.',
    ])
    return '\n'.join(lines)


def cmd_microbench(a):
    mb = run_microbench(a.root, sample_cmd=a.sample_cmd)
    if a.format == 'json':
        print(json.dumps(mb, indent=2))
    elif a.format == 'markdown':
        print(_render_microbench_markdown(mb))
    else:
        print(_render_microbench_text(mb))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--usd-per-mtok-input', dest='usd', type=float, default=0.0)
    sub = ap.add_subparsers(dest='cmd', required=True)

    mb = sub.add_parser('microbench', help='deterministic offline compression benchmark on a repo')
    mb.add_argument('--root', default='.', help='repository root (default .)')
    mb.add_argument('--sample-cmd', default=None, help='optional command to measure quiet_run log compression')
    mb.add_argument('--format', choices=['text', 'markdown', 'json'], default='text')
    mb.set_defaults(fn=cmd_microbench)

    r = sub.add_parser('report', help='compare transcripts of two project dirs')
    r.add_argument('--root', default='~/.claude/projects')
    r.add_argument('--on', required=True, help='substring of the ON project dir name')
    r.add_argument('--off', required=True, help='substring of the OFF project dir name')
    r.add_argument('--agent', choices=['auto', 'claude', 'codex', 'gemini', 'generic'], default='auto')
    r.add_argument('--format', choices=['text', 'markdown', 'json'], default='text')
    r.set_defaults(fn=cmd_report)

    b = sub.add_parser('bench', help='run the same task N times ON vs OFF across supported runners')
    b.add_argument('--on-dir'); b.add_argument('--off-dir')
    b.add_argument('--auto-worktrees', action='store_true', help='auto-create & clean up temporary ON/OFF git worktrees from HEAD')
    b.add_argument('--repo', default='.', help='git repo path for --auto-worktrees')
    b.add_argument('--profile', choices=['minimal', 'standard', 'strict'], default='standard')
    b.add_argument('--prompt-file'); b.add_argument('--suite', help='JSON list of {name, prompt_file, check}')
    b.add_argument('--runs', type=int, default=5)
    b.add_argument('--check', help='correctness gate command, e.g. "pytest -q" (exit 0 = pass)')
    b.add_argument('--reset', help='command run in the worktree before each run, e.g. "git checkout -- . && git clean -fd"')
    b.add_argument('--runner', choices=['claude', 'codex', 'gemini', 'custom'], default='claude')
    b.add_argument('--runner-cmd', default='', help='command template for --runner custom, e.g. "my-agent --prompt-file {prompt_file}"')
    b.add_argument('--claude-args', default='', help='extra runner args (alias for --extra-args)')
    b.add_argument('--extra-args', default='', help='extra runner args')
    b.add_argument('--out', default='ab_runs.jsonl')
    b.add_argument('--format', choices=['text', 'markdown', 'json'], default='text')
    b.set_defaults(fn=cmd_bench)

    c = sub.add_parser('compare', help='re-summarize a saved ab_runs.jsonl')
    c.add_argument('file')
    c.add_argument('--format', choices=['text', 'markdown', 'json'], default='text')
    c.set_defaults(fn=cmd_compare)

    a = ap.parse_args()
    a.fn(a)


if __name__ == '__main__':
    sys.exit(main())
