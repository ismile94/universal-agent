#!/usr/bin/env python3
"""Claude Code hooks for Universal Agent (stdlib only, offline, no network).

  session-start : syncs the index and prints a compact orientation block. For SessionStart hooks, Claude Code
                  adds whatever the command prints to stdout to the model's context (visible in the transcript).
  read-guard    : OPT-IN PreToolUse hook (profile "strict"). Blocks Read of a large text file *without*
                  offset/limit (exit code 2 + a message on stderr) and tells the model what to do instead.
                  An explicit offset/limit always passes, so the model can never get stuck.

Env: UA_READ_GUARD_KB (default 40), UA_ALLOW_BIG_READ=1 disables the guard.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import project_index  # noqa: E402
GUARDED_EXT = {
    '.py', '.dart', '.js', '.jsx', '.mjs', '.ts', '.tsx', '.java', '.kt', '.swift', '.c', '.cpp', '.h', '.hpp',
    '.cs', '.go', '.rs', '.rb', '.php', '.vue', '.svelte', '.html', '.css', '.scss', '.json', '.yaml', '.yml',
    '.xml', '.md', '.txt', '.log', '.sql', '.sh',
}


def _root():
    return Path(os.environ.get('CLAUDE_PROJECT_DIR') or HERE.parent).resolve()


def _head(path, max_lines):
    try:
        lines = [ln.rstrip() for ln in path.read_text(encoding='utf-8', errors='replace').splitlines() if ln.strip()]
    except OSError:
        return []
    return lines[:max_lines]


def session_start():
    root = _root()
    status = 'index: unavailable'
    try:
        r = subprocess.run(
            [sys.executable, str(HERE / 'project_index.py'), 'sync', '--root', str(root)],
            capture_output=True, text=True, timeout=20, check=False,
        )
        out = (r.stdout or '').strip().splitlines()
        if out:
            status = out[-1]
    except (OSError, subprocess.SubprocessError) as e:
        status = f'index sync skipped ({type(e).__name__})'
    print(f'[Universal Agent] {status}')
    print('Locate: python scripts/project_index.py query <term> | outline <file> | show <Class.member> | summary | changed')
    print('Noisy commands: python scripts/quiet_run.py --label <n> -- <cmd>   (full log stays in .agent/logs/)')
    for name, cap in (('STATE.md', 40), ('PITFALLS.md', 20)):
        head = _head(root / '.agent' / name, cap)
        if head:
            print(f'--- .agent/{name} ---')
            print('\n'.join(head))
    return 0


def read_guard():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if payload.get('tool_name') != 'Read' or os.environ.get('UA_ALLOW_BIG_READ') == '1':
        return 0
    ti = payload.get('tool_input') or {}
    if ti.get('offset') is not None or ti.get('limit') is not None:
        return 0
    fp = ti.get('file_path')
    if not isinstance(fp, str):
        return 0
    p = Path(fp)
    if p.suffix.lower() not in GUARDED_EXT:
        return 0
    try:
        size = p.stat().st_size
    except OSError:
        return 0
    try:
        limit_kb = int(os.environ.get('UA_READ_GUARD_KB', '40'))
    except ValueError:
        limit_kb = 40
    if size <= limit_kb * 1024:
        return 0
    try:
        guard_root = (
            Path(os.environ['CLAUDE_PROJECT_DIR']).resolve()
            if os.environ.get('CLAUDE_PROJECT_DIR')
            else project_index.resolve_root(Path.cwd())[0]
        )
        project_index.append_metric(
            guard_root,
            {'kind': 'guard', 'file': p.name, 'file_bytes': size, 'limit_kb': limit_kb, 'blocked': True},
        )
    except Exception:
        pass
    print(
        f'Universal Agent: {p.name} is {size // 1024} KB. Locate first: '
        f'`python scripts/project_index.py outline <file>` then `show <Class.member>`, or Read with offset/limit. '
        f'If you really need the whole file, call Read again with an explicit limit (e.g. limit=5000).',
        file=sys.stderr,
    )
    return 2


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'session-start':
        return session_start()
    if cmd == 'read-guard':
        return read_guard()
    print('usage: ua_claude_hook.py session-start | read-guard', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
