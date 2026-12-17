#!/usr/bin/env python3
"""Run build/lint/test commands silently: save raw output to .agent/logs/ and print a compact summary."""
import argparse
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_index  # noqa: E402

ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')
NOISE_RE = re.compile(
    r'^\s*(?:'
    r'Resolving dependencies in\b|'
    r'Downloading packages\.{3}|'
    r'Got dependencies in\b|'
    r'\d+ packages have newer versions incompatible|'
    r'Try `flutter pub outdated`|'
    r'Building (?:Windows|Linux|Android|APK|AAB)\b|'
    r'  [a-z0-9_]+ \d+\.\d+\.\d+.*\(|'
    r'platform\s+\S+\s+--\s+Python\b|'
    r'(?:cachedir|rootdir|plugins|configfile):|'
    r'collecting\s+\.\.\.|'
    r'(?:Compiling|Downloading|Fresh|Updating)\s+\S+\s+v?\d+|'
    r'(?:added|removed|changed|audited)\s+\d+\s+packages?\b|'
    r'up to date(?:, audited|\s*$)|'
    r'> Task\s+:\S+\s+(?:UP-TO-DATE|FROM-CACHE|NO-SOURCE)|'
    r'go:\s+downloading\b'
    r')',
    re.I,
)
SUMMARY_RE = re.compile(
    r'(?:'
    r'All tests passed!|'
    r'Some tests failed\.|'
    r'No issues found!|'
    r'All checks passed!|'
    r'\d+\s+issues?\s+found|'
    r'Found\s+\d+\s+errors?\b|'
    r'^Ran\s+\d+\s+tests?\s+in\b|'
    r'^\d+\s+passed(?:\s|,|$)|'
    r'^\d+\s+failed(?:\s|,|$)|'
    r'^OK(?:\s|$)|'
    r'^FAILED\b|'
    r'^\s*(?:ERROR|FAIL|AssertionError|Exception|fatal|panicked)\b|'
    r'^Index\s*\(|'
    r'^test result:|^Tests?:\s|^Test Suites:|^Test Suite\b|^Executed\s+\d+\s+tests?\b|'
    r'^ok\s+\S+|^PASS\b|^Passed!\s|^Failed!\s|'
    r'BUILD SUCCESSFUL|BUILD FAILED|^Finished\b|^=+ .*(?:passed|failed|skipped|errors?).* =+$|'
    r'^\[(?:OK|WARN|FAIL|SKIP)\]'
    r')',
    re.I,
)
PROGRESS_LINE_RE = re.compile(r'^\d{2}:\d{2}\s+\+\d+(?:\s+-\d+)?:\s+')


def _strip_ansi(text):
    return ANSI_RE.sub('', text)


def _safe_label(label, cmd):
    raw = label or (Path(cmd[0]).stem if cmd else 'cmd')
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '-', raw).strip('-')
    return cleaned[:48] or 'cmd'


def _extract_failure_excerpt(lines, max_lines):
    filtered = [ln for ln in lines if ln.strip() and not NOISE_RE.match(ln)]
    if len(filtered) <= max_lines:
        return filtered
    hits = [
        i for i, ln in enumerate(filtered)
        if re.search(r'(?:\[E\]|error\b|fail(?:ed|ure)?\b|exception|traceback|assertion)', ln, re.I)
    ]
    if not hits:
        return filtered[-max_lines:]
    chosen = []
    seen = set()
    budget = max_lines
    for idx in hits:
        start = max(0, idx - 1)
        end = min(len(filtered), idx + 4)
        for j in range(start, end):
            if j not in seen and budget > 0:
                seen.add(j)
                chosen.append(j)
                budget -= 1
    if budget > 0:
        for j in range(max(0, len(filtered) - budget), len(filtered)):
            if j not in seen:
                seen.add(j)
                chosen.append(j)
    return [filtered[j] for j in sorted(chosen)]


def _extract_pass_summary(lines):
    kept = []
    for ln in lines:
        s = ln.rstrip()
        if not s.strip() or NOISE_RE.match(s) or PROGRESS_LINE_RE.match(s):
            continue
        if SUMMARY_RE.search(s):
            kept.append(s)
    if not kept:
        non_noise = [ln.rstrip() for ln in lines if ln.strip() and not NOISE_RE.match(ln)]
        kept = non_noise[-3:]
    # Deduplicate adjacent/identical summary lines while preserving order.
    dedup = []
    for item in kept:
        if item not in dedup:
            dedup.append(item)
    return dedup[-5:]


def _resolve_executable(cmd):
    if not cmd:
        return cmd
    exe = cmd[0]
    if shutil.which(exe):
        return [shutil.which(exe), *cmd[1:]]
    return cmd


def main():
    ap = argparse.ArgumentParser(description='Save full command output cleanly and emit bounded summaries.')
    ap.add_argument('--cwd', default=None, help='Working directory for the command.')
    ap.add_argument('--label', default='', help='Short label for log filename and metrics.')
    ap.add_argument('--max-fail-lines', type=int, default=40, help='Maximum error lines printed on failure.')
    ap.add_argument('--keep-logs', type=int, default=50, help='Maximum historical .log files to keep (0 disables pruning).')
    ap.add_argument('--root', default=None, help='Repository root override.')
    ap.add_argument('cmd', nargs=argparse.REMAINDER, help='Command to run (prefix with -- if passing flags).')
    args = ap.parse_args()

    cmd = list(args.cmd)
    if cmd and cmd[0] == '--':
        cmd = cmd[1:]
    if not cmd:
        print('Usage: python scripts/quiet_run.py [--cwd DIR] [--label NAME] -- <command...>', file=sys.stderr)
        return 2

    root_arg = args.root or args.cwd or '.'
    root, _ = project_index.resolve_root(root_arg, explicit=(args.root is not None))
    run_cwd = Path(args.cwd).resolve() if args.cwd else root
    logs_dir = root / '.agent' / 'logs'
    if (root / '.agent').is_symlink() or logs_dir.is_symlink():
        raise RuntimeError('Refusing symlink .agent/logs directory')
    logs_dir.mkdir(parents=True, exist_ok=True)

    label = _safe_label(args.label, cmd)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')[:19]
    log_file = logs_dir / f'{stamp}-{label}.log'
    seq = 2
    while log_file.exists():
        log_file = logs_dir / f'{stamp}-{seq}-{label}.log'
        seq += 1
    last_file = logs_dir / 'last.log'
    if log_file.is_symlink() or last_file.is_symlink():
        raise RuntimeError('Refusing symlink log file')

    resolved_cmd = _resolve_executable(cmd)
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            resolved_cmd,
            cwd=str(run_cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='replace',
            check=False,
        )
        rc = proc.returncode
        raw_out = _strip_ansi(proc.stdout or '')
    except OSError as e:
        rc = 127
        raw_out = f'Failed to launch command: {e}\n'
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    log_file.write_text(raw_out, encoding='utf-8')
    last_file.write_text(raw_out, encoding='utf-8')
    if args.keep_logs > 0:
        old_logs = sorted(p for p in logs_dir.glob('*.log') if p.name != 'last.log' and not p.is_symlink())
        for stale in old_logs[:-args.keep_logs]:
            try:
                stale.unlink()
            except OSError:
                pass
    rel_log = log_file.relative_to(root).as_posix()

    lines = raw_out.splitlines()
    raw_bytes = len(raw_out.encode('utf-8'))
    sec = elapsed_ms / 1000.0

    if rc == 0:
        summary_lines = _extract_pass_summary(lines)
        shown_body = '\n'.join(summary_lines)
        shown_bytes = len(shown_body.encode('utf-8'))
        pct = int(round(100.0 * (raw_bytes - shown_bytes) / raw_bytes)) if raw_bytes > shown_bytes > 0 else 0
        out_lines = [f'[PASS] {label} ({sec:.1f}s) | raw={raw_bytes}B -> shown={shown_bytes}B (-{pct}%) | log: {rel_log}']
        out_lines.extend(summary_lines)
    else:
        max_fail = max(5, min(args.max_fail_lines, 120))
        excerpt = _extract_failure_excerpt(lines, max_fail)
        shown_body = '\n'.join(excerpt)
        shown_bytes = len(shown_body.encode('utf-8'))
        out_lines = [f'[FAIL exit={rc}] {label} ({sec:.1f}s) | raw={raw_bytes}B | log: {rel_log}']
        out_lines.extend(excerpt)

    rendered = '\n'.join(out_lines)
    print(rendered)

    project_index.append_metric(
        root,
        {
            'kind': 'cmd',
            'label': label,
            'exit_code': rc,
            'duration_ms': elapsed_ms,
            'raw_bytes': raw_bytes,
            'shown_bytes': len(rendered.encode('utf-8')),
            'saved_bytes': max(0, raw_bytes - len(rendered.encode('utf-8'))),
        },
    )
    return rc


if __name__ == '__main__':
    sys.exit(main())
