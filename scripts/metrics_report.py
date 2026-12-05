#!/usr/bin/env python3
"""Summarize local Universal Agent activity from .agent/metrics.jsonl.

Numbers here are COUNTERFACTUAL BYTES (what a wrapped command or a show/outline kept out of context),
not billing savings: they ignore prompt caching, extra turns and what the agent would really have read.
For real savings run scripts/ab_measure.py (see docs/MEASURING.md).
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_index  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description='Report local Universal Agent metrics.')
    ap.add_argument('--root', default=None, help='Repository root override.')
    ap.add_argument('--reset', action='store_true', help='Clear .agent/metrics.jsonl.')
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

    cmds = []
    index_cmds = Counter()
    reads = {'show': [0, 0, 0], 'outline': [0, 0, 0]}  # calls, file_bytes, shown_bytes
    hooks = 0
    if metrics_path.is_file():
        for raw in metrics_path.read_text(encoding='utf-8', errors='replace').splitlines():
            if not raw.strip():
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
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

    raw_bytes = sum(int(c.get('raw_bytes', 0)) for c in cmds)
    shown_bytes = sum(int(c.get('shown_bytes', 0)) for c in cmds)
    saved_bytes = max(0, raw_bytes - shown_bytes)
    pct = int(round(100.0 * saved_bytes / raw_bytes)) if raw_bytes > 0 else 0
    est_tokens = saved_bytes // 4
    passed = sum(1 for c in cmds if c.get('exit_code') == 0)
    failed = len(cmds) - passed

    print(f'Universal Agent V5 Metrics ({mode}):')
    print(
        f'  quiet_run commands: {len(cmds)} ({passed} pass, {failed} fail) | '
        f'raw={raw_bytes / 1024:.1f} KB -> shown={shown_bytes / 1024:.1f} KB '
        f'(-{pct}%, ~{est_tokens} est. tokens saved)'
    )
    if index_cmds:
        parts = ', '.join(f'{k}={v}' for k, v in sorted(index_cmds.items()))
        print(f'  index ops: {parts}')
    else:
        print('  index ops: none recorded yet')
    for k, (n, fb, sb) in reads.items():
        if n:
            print(f'  {k}: {n} calls | files {fb / 1024:.1f} KB -> shown {sb / 1024:.1f} KB (bytes kept out of context IF the whole file would have been read)')
    print('  note: counterfactual bytes, not billing; measure real savings with scripts/ab_measure.py')
    last_hook = status_path.read_text(encoding='utf-8', errors='replace').strip() if status_path.is_file() else 'none'
    print(f'  hooks: {hooks} recorded | last={last_hook}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
