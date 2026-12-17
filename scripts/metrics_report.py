#!/usr/bin/env python3
"""Summarize local Universal Agent activity from .agent/metrics.jsonl.

Numbers here are COUNTERFACTUAL BYTES (what a wrapped command, read-guard, or show/outline kept
out of context), not billing savings: they ignore extra turns and what the agent would really have read.
For real savings run scripts/ab_measure.py (see docs/MEASURING.md).
"""
import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_index  # noqa: E402


def _parse_since(spec):
    if not spec or spec.lower() == 'all':
        return None
    m = re.fullmatch(r'(\d+)([hd])', spec.strip().lower())
    if not m:
        raise ValueError(f'Invalid --since {spec!r}; use "all", "<N>h", or "<N>d" (e.g. 24h, 7d).')
    val, unit = int(m.group(1)), m.group(2)
    delta = timedelta(hours=val) if unit == 'h' else timedelta(days=val)
    return datetime.now(timezone.utc) - delta


def _parse_ts(ts_str):
    if not ts_str or not isinstance(ts_str, str):
        return None
    try:
        if ts_str.endswith('Z'):
            ts_str = ts_str[:-1] + '+00:00'
        dt = datetime.fromisoformat(ts_str)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _pct(raw_b, saved_b):
    return int(round(100.0 * saved_b / raw_b)) if raw_b > 0 else 0


def _fmt_kb(b):
    return f'{b / 1024:.1f} KB'


def build_report(root, mode, since_spec='all', turns=10, usd_per_mtok=0.0):
    agent_dir = root / '.agent'
    metrics_path = agent_dir / 'metrics.jsonl'
    status_path = agent_dir / 'index' / 'last_hook.status'
    if agent_dir.is_symlink() or metrics_path.is_symlink() or status_path.is_symlink():
        raise RuntimeError('Refusing symlink .agent metrics path')

    cutoff = _parse_since(since_spec)
    cmds = []
    index_cmds = Counter()
    reads = {'show': [0, 0, 0], 'outline': [0, 0, 0]}  # calls, raw_bytes, shown_bytes
    guards = [0, 0, 0]  # calls, raw_bytes, shown_bytes (0 because blocked)
    hooks = 0

    if metrics_path.is_file():
        for raw in metrics_path.read_text(encoding='utf-8', errors='replace').splitlines():
            if not raw.strip():
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if cutoff is not None:
                dt = _parse_ts(ev.get('ts'))
                if dt is None or dt < cutoff:
                    continue
            kind = ev.get('kind')
            if kind == 'cmd':
                cmds.append(ev)
            elif kind == 'index':
                index_cmds[ev.get('cmd', 'unknown')] += 1
            elif kind == 'hook':
                hooks += 1
            elif kind in reads:
                reads[kind][0] += 1
                reads[kind][1] += int(ev.get('file_bytes', 0))
                reads[kind][2] += int(ev.get('shown_bytes', 0))
            elif kind == 'guard':
                guards[0] += 1
                guards[1] += int(ev.get('file_bytes', 0))

    cmd_raw = sum(int(c.get('raw_bytes', 0)) for c in cmds)
    cmd_shown = sum(int(c.get('shown_bytes', 0)) for c in cmds)
    cmd_saved = max(0, cmd_raw - cmd_shown)
    passed = sum(1 for c in cmds if c.get('exit_code') == 0)
    failed = len(cmds) - passed

    mechs = {
        'quiet_run': {
            'calls': len(cmds),
            'pass': passed,
            'fail': failed,
            'raw_bytes': cmd_raw,
            'shown_bytes': cmd_shown,
            'saved_bytes': cmd_saved,
            'reduction_pct': _pct(cmd_raw, cmd_saved),
        },
        'outline': {
            'calls': reads['outline'][0],
            'raw_bytes': reads['outline'][1],
            'shown_bytes': reads['outline'][2],
            'saved_bytes': max(0, reads['outline'][1] - reads['outline'][2]),
            'reduction_pct': _pct(reads['outline'][1], max(0, reads['outline'][1] - reads['outline'][2])),
        },
        'show': {
            'calls': reads['show'][0],
            'raw_bytes': reads['show'][1],
            'shown_bytes': reads['show'][2],
            'saved_bytes': max(0, reads['show'][1] - reads['show'][2]),
            'reduction_pct': _pct(reads['show'][1], max(0, reads['show'][1] - reads['show'][2])),
        },
        'read_guard': {
            'calls': guards[0],
            'raw_bytes': guards[1],
            'shown_bytes': 0,
            'saved_bytes': guards[1],
            'reduction_pct': 100 if guards[1] > 0 else 0,
        },
    }

    total_raw = sum(m['raw_bytes'] for m in mechs.values())
    total_shown = sum(m['shown_bytes'] for m in mechs.values())
    total_saved = sum(m['saved_bytes'] for m in mechs.values())
    est_tokens_1t = total_saved // 4

    turn_set = sorted({5, max(1, turns), 20})
    scenarios = []
    for t in turn_set:
        # 1.25x cache write + T * 0.10x cache read per subsequent turn
        units = int(round(est_tokens_1t * (1.25 + 0.10 * t)))
        est_usd = round(units * usd_per_mtok / 1_000_000.0, 4) if usd_per_mtok > 0 else None
        scenarios.append({'remaining_turns': t, 'est_input_equiv_units': units, 'est_usd': est_usd})

    last_hook = status_path.read_text(encoding='utf-8', errors='replace').strip() if status_path.is_file() else 'none'
    return {
        'mode': mode,
        'since': since_spec,
        'mechanisms': mechs,
        'totals': {
            'raw_bytes': total_raw,
            'shown_bytes': total_shown,
            'saved_bytes': total_saved,
            'reduction_pct': _pct(total_raw, total_saved),
            'est_tokens_1turn': est_tokens_1t,
        },
        'counterfactual_multi_turn': {
            'model': 'est_tokens_1turn * (1.25 + 0.10 * remaining_turns)',
            'usd_per_mtok_input': usd_per_mtok if usd_per_mtok > 0 else None,
            'scenarios': scenarios,
        },
        'index_ops': dict(sorted(index_cmds.items())),
        'hooks': {'recorded': hooks, 'last': last_hook},
    }


def render_text(rep, selected_turns):
    m = rep['mechanisms']
    qr = m['quiet_run']
    lines = [
        f"Universal Agent V5 Metrics ({rep['mode']}, since={rep['since']}):",
        (
            f"  quiet_run commands: {qr['calls']} ({qr['pass']} pass, {qr['fail']} fail) | "
            f"raw={_fmt_kb(qr['raw_bytes'])} -> shown={_fmt_kb(qr['shown_bytes'])} "
            f"(-{qr['reduction_pct']}%, ~{qr['saved_bytes'] // 4} est. tokens saved)"
        ),
    ]
    if rep['index_ops']:
        parts = ', '.join(f'{k}={v}' for k, v in rep['index_ops'].items())
        lines.append(f'  index ops: {parts}')
    else:
        lines.append('  index ops: none recorded yet')
    for k in ('show', 'outline'):
        d = m[k]
        if d['calls']:
            lines.append(
                f"  {k}: {d['calls']} calls | files {_fmt_kb(d['raw_bytes'])} -> shown {_fmt_kb(d['shown_bytes'])} "
                f"(-{d['reduction_pct']}%, bytes kept out of context IF the whole file would have been read)"
            )
    rg = m['read_guard']
    if rg['calls']:
        lines.append(
            f"  read-guard: {rg['calls']} blocked whole-file reads | {_fmt_kb(rg['raw_bytes'])} kept out of context"
        )
    tot = rep['totals']
    lines.append(
        f"  total context kept out: {_fmt_kb(tot['raw_bytes'])} -> {_fmt_kb(tot['shown_bytes'])} "
        f"(-{tot['reduction_pct']}%, ~{tot['est_tokens_1turn']:,} est. 1-turn tokens)"
    )
    sc_map = {s['remaining_turns']: s for s in rep['counterfactual_multi_turn']['scenarios']}
    sel = sc_map.get(max(1, selected_turns)) or rep['counterfactual_multi_turn']['scenarios'][0]
    usd_txt = f" (~${sel['est_usd']:.2f})" if sel['est_usd'] is not None else ''
    lines.append(
        f"  counterfactual multi-turn ({sel['remaining_turns']} more turns, estimate): "
        f"~{sel['est_input_equiv_units']:,} input-equiv units avoided{usd_txt}"
    )
    lines.append('  note: counterfactual bytes, not billing; measure real savings with scripts/ab_measure.py')
    lines.append(f"  hooks: {rep['hooks']['recorded']} recorded | last={rep['hooks']['last']}")
    return '\n'.join(lines)


def render_markdown(rep):
    m = rep['mechanisms']
    tot = rep['totals']
    lines = [
        f"## Universal Agent Efficiency Report ({rep['mode']}, since `{rep['since']}`)",
        '',
        '| Mechanism | Calls | Without UA (Raw) | With UA (Shown) | Context Kept Out | Reduction |',
        '|---|---:|---:|---:|---:|---:|',
    ]
    labels = (('quiet_run', '`quiet_run`'), ('outline', '`outline`'), ('show', '`show`'), ('read_guard', '`read-guard`'))
    for key, label in labels:
        d = m[key]
        lines.append(
            f"| {label} | {d['calls']} | {_fmt_kb(d['raw_bytes'])} | {_fmt_kb(d['shown_bytes'])} | "
            f"{_fmt_kb(d['saved_bytes'])} | -{d['reduction_pct']}% |"
        )
    lines.append(
        f"| **Total** | **{sum(d['calls'] for d in m.values())}** | **{_fmt_kb(tot['raw_bytes'])}** | "
        f"**{_fmt_kb(tot['shown_bytes'])}** | **{_fmt_kb(tot['saved_bytes'])}** (~{tot['est_tokens_1turn']:,} tok) | **-{tot['reduction_pct']}%** |"
    )
    lines.extend([
        '',
        '### Counterfactual Multi-Turn Impact (Estimate, Not Billing)',
        '',
        '| Remaining Turns | Avoided Input-Equiv Units | Est. USD |',
        '|---:|---:|---:|',
    ])
    for s in rep['counterfactual_multi_turn']['scenarios']:
        usd_s = f"${s['est_usd']:.2f}" if s['est_usd'] is not None else 'n/a (pass `--usd-per-mtok-input`)'
        lines.append(f"| {s['remaining_turns']} | ~{s['est_input_equiv_units']:,} | {usd_s} |")
    lines.extend([
        '',
        '> Note: Counterfactual bytes measure context kept out *if* full outputs/files would otherwise have entered context. '
        'For real billed A/B savings with a test gate, run `scripts/ab_measure.py bench`.',
    ])
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(description='Report local Universal Agent metrics.')
    ap.add_argument('--root', default=None, help='Repository root override.')
    ap.add_argument('--reset', action='store_true', help='Clear .agent/metrics.jsonl.')
    ap.add_argument('--since', default='all', help='Filter entries by age: all, <N>h, or <N>d (e.g. 7d).')
    ap.add_argument('--format', choices=['text', 'markdown', 'json'], default='text', help='Output format.')
    ap.add_argument('--usd-per-mtok-input', dest='usd', type=float, default=0.0, help='Optional input price ($/1M tokens) for counterfactual estimate.')
    ap.add_argument('--turns', type=int, default=10, help='Remaining turns assumption for counterfactual text summary.')
    args = ap.parse_args()

    root, mode = project_index.resolve_root(args.root or '.', explicit=(args.root is not None))
    agent_dir = root / '.agent'
    metrics_path = agent_dir / 'metrics.jsonl'
    status_path = agent_dir / 'index' / 'last_hook.status'
    if agent_dir.is_symlink() or metrics_path.is_symlink() or status_path.is_symlink():
        raise RuntimeError('Refusing symlink .agent metrics path')

    if args.reset:
        if metrics_path.exists():
            metrics_path.unlink()
        print('Metrics cleared.')
        return 0

    try:
        rep = build_report(root, mode, since_spec=args.since, turns=args.turns, usd_per_mtok=args.usd)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2

    if args.format == 'json':
        print(json.dumps(rep, indent=2))
    elif args.format == 'markdown':
        print(render_markdown(rep))
    else:
        print(render_text(rep, args.turns))
    return 0


if __name__ == '__main__':
    sys.exit(main())
