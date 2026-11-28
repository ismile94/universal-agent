#!/usr/bin/env python3
"""Antigravity lifecycle hook runner for incremental Universal Agent Rules V4 maintenance."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_index  # noqa: E402


def _pick_root(payload):
    cwd = payload.get('cwd')
    if isinstance(cwd, str) and cwd.strip() and Path(cwd).is_dir():
        root, _ = project_index.resolve_root(cwd)
        return root
    wps = payload.get('workspacePaths')
    if isinstance(wps, list):
        for w in wps:
            if isinstance(w, str) and w.strip() and Path(w).is_dir():
                root, _ = project_index.resolve_root(w)
                return root
    root, _ = project_index.resolve_root(Path(__file__).resolve().parent.parent)
    return root


def _write_status(root, event, rc, summary):
    try:
        folder = root / '.agent' / 'index'
        status_file = folder / 'last_hook.status'
        if (root / '.agent').is_symlink() or folder.is_symlink() or status_file.is_symlink():
            return
        folder.mkdir(parents=True, exist_ok=True)
        one_line = ' '.join((summary or '').split())[:160]
        project_index.atomic(
            status_file,
            f'{project_index.utc_now_iso()} event={event or "unknown"} rc={rc} {one_line}\n',
        )
    except OSError:
        pass


def _run_sync(root, event):
    indexer = Path(__file__).with_name('project_index.py').resolve()
    if not indexer.is_file():
        return
    try:
        res = subprocess.run(
            [sys.executable, str(indexer), 'sync', '--root', str(root)],
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=8,
            check=False,
        )
        _write_status(root, event, res.returncode, res.stdout)
        project_index.append_metric(root, {'kind': 'hook', 'event': event, 'rc': res.returncode})
    except (OSError, subprocess.SubprocessError) as e:
        _write_status(root, event, 2, type(e).__name__)
        project_index.append_metric(root, {'kind': 'hook', 'event': event, 'rc': 2})


def main():
    raw = ''
    try:
        raw = sys.stdin.read()
    except OSError:
        raw = ''
    try:
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except ValueError:
        payload = {}

    event = payload.get('hookEventName', '')
    root = _pick_root(payload)

    if event == 'SessionStart':
        _run_sync(root, event)
        print(json.dumps({'injectSteps': []}))
        return 0

    if event == 'Stop':
        if not payload.get('continuationActive') and payload.get('terminationReason', '') in ('', 'NO_TOOL_CALL'):
            _run_sync(root, event)
        print('{}')
        return 0

    print('{}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
