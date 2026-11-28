#!/usr/bin/env python3
"""Offline Git and filesystem repository index. Heuristic symbols/imports, not a compiler graph."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

VERSION = 3
SKIP = {
    '.git', '.agent', '.agents', 'node_modules', 'vendor', 'build', 'dist', 'out',
    'coverage', '.dart_tool', '.gradle', '.next', '__pycache__', '.venv', 'venv',
    'pods', 'target', '.cache', '.idea', '.vscode', '.pub-cache', '.pub',
    '.swiftpm', '.widget_preview', 'ephemeral', 'secrets', 'credentials',
    'private', 'patient_data', 'fixtures_private', 'backups', 'vault_data',
    'personal_docs',
}
EXT = {
    '.py', '.dart', '.js', '.jsx', '.ts', '.tsx', '.java', '.kt', '.kts', '.swift',
    '.c', '.cpp', '.h', '.hpp', '.cs', '.go', '.rs', '.rb', '.php', '.sql', '.vue',
    '.svelte', '.html', '.css', '.scss', '.yaml', '.yml', '.toml', '.json', '.xml',
    '.gradle', '.sh', '.ps1',
}
EXCLUDE_EXTS = {
    '.env', '.vault', '.ownloq', '.kdbx', '.keychain', '.enc', '.gpg', '.pgp', '.age',
    '.bak', '.sqlite', '.sqlite3', '.db', '.db-wal', '.db-shm', '.realm', '.mdb',
    '.accdb', '.sqlitedb', '.pem', '.key', '.p12', '.pfx', '.jks', '.keystore',
    '.cer', '.crt', '.der', '.p8', '.ppk', '.ovpn', '.mobileprovision', '.pdf',
    '.doc', '.docx', '.xls', '.xlsx', '.rtf', '.odt', '.ods', '.csv', '.tsv',
    '.parquet', '.log',
}
EXCLUDE_NAMES = {
    'id_rsa', 'id_ed25519', 'id_ecdsa', 'id_dsa', 'authorized_keys', 'known_hosts',
    'key.properties', 'local.properties', 'keystore.properties', '.npmrc', '.pypirc',
    '.netrc', 'package-lock.json', 'pubspec.lock', 'yarn.lock', 'pnpm-lock.yaml',
    'poetry.lock', 'cargo.lock', 'gemfile.lock', 'composer.lock',
    'google-services.json', 'googleservice-info.plist', '.flutter-plugins-dependencies',
}
EXCLUDE_COMPOUND = ('.g.dart', '.freezed.dart', '.gen.dart', '.min.js', '.min.css', '.map')
SENSITIVE = re.compile(
    r'(^|[._-])(secret[s]?|credential[s]?|password[s]?|passphrase[s]?|recovery|'
    r'token[s]?|api[-_]?key|private[-_]?key|service[-_]?account|patient[s]?|'
    r'production|passport|ssn|tax[-_]?return|bank[-_]?statement|medical[-_]?record|'
    r'id[-_]?card|drivers?[-_]?licen[cs]e)([._-]|$)',
    re.I,
)
SYMBOL = re.compile(
    r'\b(?:class|def|function|interface|enum|struct|trait|mixin|typedef|func|fun|record)\s+([A-Za-z_$][\w$]*)'
)
IMPORT = re.compile(
    r'''(?:\b(?:from|import|export)\s+[^\n;]*?\bfrom\s*|\b(?:import|require|include|part)\s*\(?\s*)['"]([^'"\n]+)['"]|^\s*(?:from|import|use)\s+([\w.]+)''',
    re.M,
)


def utc_now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def append_metric(root, entry):
    try:
        agent_dir = root / '.agent'
        metrics_path = agent_dir / 'metrics.jsonl'
        if agent_dir.is_symlink() or metrics_path.is_symlink():
            return
        agent_dir.mkdir(parents=True, exist_ok=True)
        if not metrics_path.resolve().parent.is_relative_to(root.resolve()):
            return
        payload = {'ts': utc_now_iso(), **entry}
        with open(metrics_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(payload, ensure_ascii=True, separators=(',', ':')) + '\n')
    except OSError:
        pass


def git(cwd, *args):
    return subprocess.check_output(['git', *args], cwd=cwd, stderr=subprocess.DEVNULL)


def resolve_root(start, explicit=False):
    start_path = Path(start).resolve()
    try:
        home = Path.home().resolve()
    except (OSError, RuntimeError):
        home = None
    try:
        top = os.fsdecode(git(start_path, 'rev-parse', '--show-toplevel')).strip()
        if top:
            top_path = Path(top).resolve()
            if explicit:
                if top_path == start_path:
                    return top_path, 'git'
            elif (home is None or top_path != home or start_path == home) and top_path != top_path.parent:
                closer = False
                for cand in (start_path, *start_path.parents):
                    if cand == top_path or cand == cand.parent:
                        break
                    if (cand / '.agent').is_dir() or (cand / 'AGENTS.md').is_file():
                        closer = True
                        break
                if not closer:
                    return top_path, 'git'
    except (OSError, subprocess.CalledProcessError):
        pass
    if explicit:
        return start_path, 'filesystem'
    for cand in (start_path, *start_path.parents):
        if home is not None and cand == home:
            break
        if cand == cand.parent:
            break
        if (cand / '.agent').is_dir() or (cand / 'AGENTS.md').is_file():
            return cand, 'filesystem'
    return start_path, 'filesystem'


def eligible(p, is_dir=False):
    if p.is_absolute() or p.anchor or '..' in p.parts:
        return False
    for part in p.parts:
        low = part.lower()
        if low in SKIP or low.startswith('.env') or SENSITIVE.search(part):
            return False
    if is_dir:
        return True
    name_low = p.name.lower()
    if name_low in EXCLUDE_NAMES or name_low == '.env' or name_low.startswith('.env.'):
        return False
    if p.suffix.lower() in EXCLUDE_EXTS:
        return False
    if any(name_low.endswith(sfx) for sfx in EXCLUDE_COMPOUND):
        return False
    return True


def _glob_to_regex(pat):
    i, n, out = 0, len(pat), []
    while i < n:
        c = pat[i]
        if c == '*':
            if i + 1 < n and pat[i + 1] == '*':
                if i + 2 < n and pat[i + 2] == '/':
                    out.append('(?:.+/)?')
                    i += 3
                    continue
                out.append('.*')
                i += 2
                continue
            out.append('[^/]*')
        elif c == '?':
            out.append('[^/]')
        else:
            out.append(re.escape(c))
        i += 1
    return ''.join(out)


def load_gitignore(root):
    gi = root / '.gitignore'
    rules = []
    has_negation = False
    if not gi.is_file() or gi.is_symlink():
        return rules, has_negation
    try:
        lines = gi.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return rules, has_negation
    for raw in lines:
        line = raw.rstrip('\r\n')
        if not line or line.lstrip().startswith('#'):
            continue
        neg = line.startswith('!')
        if neg:
            has_negation = True
            line = line[1:]
        if not line:
            continue
        dir_only = line.endswith('/')
        if dir_only:
            line = line[:-1]
        anchored = line.startswith('/') or '/' in line
        if line.startswith('/'):
            line = line[1:]
        if not line:
            continue
        body = _glob_to_regex(line)
        prefix = '^' if anchored else '(?:^|.*/)'
        suffix = '(?:/.*)?$'
        rules.append((neg, dir_only, re.compile(prefix + body + suffix)))
    return rules, has_negation


def is_ignored(rel_posix, is_dir, rules):
    ignored = False
    for neg, dir_only, rx in rules:
        if dir_only and not is_dir:
            if rx.match(rel_posix):
                ignored = not neg
            continue
        if rx.match(rel_posix):
            ignored = not neg
    return ignored


def _safe_file(root, rel_path):
    if not eligible(rel_path, is_dir=False):
        return None
    if any((root.joinpath(*rel_path.parts[:i])).is_symlink() for i in range(1, len(rel_path.parts) + 1)):
        return None
    f = root / rel_path
    try:
        if not f.is_file() or not f.resolve().is_relative_to(root):
            return None
    except OSError:
        return None
    return f


def files_git(root):
    raw = git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
    for name in sorted(set(os.fsdecode(x) for x in raw.split(b'\0') if x)):
        p = Path(name)
        f = _safe_file(root, p)
        if f is not None:
            yield p.as_posix(), f


def files_fs(root):
    rules, has_negation = load_gitignore(root)
    collected = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        cur = Path(dirpath)
        rel_dir = cur.relative_to(root)
        kept_dirs = []
        for d in sorted(dirnames):
            dp = cur / d
            if dp.is_symlink():
                continue
            rel_sub = (rel_dir / d) if rel_dir != Path('.') else Path(d)
            if not eligible(rel_sub, is_dir=True):
                continue
            if not has_negation and is_ignored(rel_sub.as_posix(), True, rules):
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs
        for fn in sorted(filenames):
            rel_file = (rel_dir / fn) if rel_dir != Path('.') else Path(fn)
            if rules and is_ignored(rel_file.as_posix(), False, rules):
                continue
            f = _safe_file(root, rel_file)
            if f is not None:
                collected.append((rel_file.as_posix(), f))
    for item in sorted(collected, key=lambda x: x[0]):
        yield item


def enumerate_files(root, mode):
    return files_git(root) if mode == 'git' else files_fs(root)


def atomic(path, data):
    b = data.encode('utf-8')
    if path.exists() and path.read_bytes() == b:
        return
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.tmp-')
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(b)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@contextmanager
def lock(folder):
    with open(folder / 'index.lock', 'a+b') as f:
        f.seek(0, 2)
        if f.tell() == 0:
            f.write(b'0')
            f.flush()
        f.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            f.seek(0)
            if os.name == 'nt':
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def load(path):
    try:
        d = json.loads(path.read_text(encoding='utf-8'))
        if d['version'] == VERSION and isinstance(d.get('files'), dict):
            return d['files'], d.get('mode')
        return {}, None
    except (OSError, ValueError, KeyError, TypeError):
        return {}, None


def _extract_symbols_and_lines(text):
    symbol_lines = {}
    for m in SYMBOL.finditer(text):
        sym = m.group(1)
        if sym not in symbol_lines:
            symbol_lines[sym] = text.count('\n', 0, m.start()) + 1
    symbols = sorted(symbol_lines)[:300]
    return symbols, {k: symbol_lines[k] for k in symbols}


def scan(root, mode, old):
    records = {}
    for name, f in enumerate_files(root, mode):
        st = f.stat()
        rec = {'size': st.st_size, 'mtime_ns': st.st_mtime_ns}
        if f.suffix.lower() in EXT and st.st_size <= 2_000_000:
            b = f.read_bytes()
            rec['sha256'] = hashlib.sha256(b).hexdigest()
            previous = old.get(name, {})
            if previous.get('sha256') == rec['sha256']:
                rec.update({
                    k: previous[k]
                    for k in ('symbols', 'symbol_lines', 'imports')
                    if k in previous
                })
            elif b'\0' not in b:
                s = b.decode('utf-8', errors='replace')
                symbols, sym_lines = _extract_symbols_and_lines(s)
                rec['symbols'] = symbols
                rec['symbol_lines'] = sym_lines
                rec['imports'] = sorted(
                    {a or c for a, c in IMPORT.findall(s) if re.fullmatch(r'[\w./@-]{1,160}', a or c)}
                )[:300]
        records[name] = rec
    return records


def _fingerprint_map(files_dict):
    out = {}
    for name, r in files_dict.items():
        if isinstance(r, str):
            out[name] = r
        elif isinstance(r, dict):
            out[name] = r.get('sha256') or f"{r.get('size', 0)}:{r.get('mtime_ns', 0)}"
    return out


def dump(obj):
    return json.dumps(obj, ensure_ascii=True, sort_keys=True, indent=2) + '\n'


def _run_query(path, old, a):
    if not path.exists() or not old:
        print('Index missing/empty; run sync first.')
        return 1
    q = a.text.casefold()
    limit = max(1, min(a.limit if a.limit is not None else 15, 50))
    results = []
    for name, r in old.items():
        s = [x for x in r.get('symbols', []) if q in x.casefold()]
        d = [x for x in r.get('imports', []) if q in x.casefold()]
        lines = r.get('symbol_lines', {})
        p = q in name.casefold()
        if (
            (a.kind in ('all', 'path') and p)
            or (a.kind in ('all', 'symbol') and s)
            or (a.kind in ('all', 'dependency') and d)
        ):
            sym_fmt = [f'{x}:{lines[x]}' if x in lines else x for x in s[:5]]
            results.append((not p, name, sym_fmt, d[:5]))
    for _, name, s, d in sorted(results)[:limit]:
        print(
            name
            + (' | symbols: ' + ', '.join(s) if s else '')
            + (' | imports: ' + ', '.join(d) if d else '')
        )
    print(f'{min(limit, len(results))}/{len(results)} matches')
    return 0


def _run_summary(path, old, old_mode):
    if not path.exists() or not old:
        print('Index missing/empty; run sync first.')
        return 1
    top_dirs = Counter()
    exts = Counter()
    recent = []
    for name, r in old.items():
        parts = name.split('/')
        top_dirs[parts[0] if len(parts) > 1 else '<root>'] += 1
        ext = Path(name).suffix.lower() or '<no-ext>'
        exts[ext] += 1
        recent.append((r.get('mtime_ns', 0), name))
    recent.sort(reverse=True)
    print(f'Summary ({old_mode}): {len(old)} indexed files')
    print('Top dirs: ' + ', '.join(f'{k} ({v})' for k, v in top_dirs.most_common(6)))
    print('Extensions: ' + ', '.join(f'{k} ({v})' for k, v in exts.most_common(6)))
    print('Recently modified:')
    for _, name in recent[:8]:
        print(f'  {name}')
    return 0


def _run_changed(root, mode, folder, path, old, a):
    cp_path = folder / 'CHECKPOINT.json'
    base_label = None
    base_map = None
    if cp_path.is_file() and not cp_path.is_symlink():
        try:
            cp = json.loads(cp_path.read_text(encoding='utf-8'))
            if isinstance(cp.get('files'), dict):
                base_map = _fingerprint_map(cp['files'])
                base_label = 'checkpoint'
        except (OSError, ValueError, TypeError):
            pass
    if base_map is None and path.is_file() and old:
        base_map = _fingerprint_map(old)
        base_label = 'index'
    if base_map is None:
        print('No checkpoint or index found; run sync or checkpoint first.')
        return 1

    fresh = scan(root, mode, old)
    cur_map = _fingerprint_map(fresh)
    added = sorted(k for k in cur_map if k not in base_map)
    removed = sorted(k for k in base_map if k not in cur_map)
    modified = sorted(k for k in cur_map if k in base_map and cur_map[k] != base_map[k])

    limit = max(1, min(a.limit if a.limit is not None else 30, 100))
    shown = 0
    for tag, items in (('+', added), ('~', modified), ('-', removed)):
        for p in items:
            if shown >= limit:
                break
            print(f'{tag} {p}')
            shown += 1
        if shown >= limit:
            break
    print(f'Changed since {base_label}: +{len(added)} ~{len(modified)} -{len(removed)}')
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        'command',
        choices=['sync', 'check', 'rebuild', 'query', 'checkpoint', 'changed', 'summary'],
    )
    ap.add_argument('text', nargs='?', default='')
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--kind', choices=['all', 'path', 'symbol', 'dependency'], default='all')
    ap.add_argument('--root', default=None)
    a = ap.parse_args()

    root, mode = resolve_root(a.root if a.root is not None else '.', explicit=(a.root is not None))
    os.chdir(root)
    folder = root / '.agent' / 'index'
    path = folder / 'INDEX.json'
    cp_path = folder / 'CHECKPOINT.json'
    if any(
        p.is_symlink()
        for p in [
            root / '.agent',
            folder,
            path,
            cp_path,
            folder / 'index.lock',
            folder / 'PROJECT_MAP.md',
            folder / 'DEPENDENCIES.json',
        ]
    ):
        raise RuntimeError('Refusing symlink index path')

    old, old_mode = load(path)
    if a.command == 'query':
        rc = _run_query(path, old, a)
        if rc == 0:
            append_metric(root, {'kind': 'index', 'cmd': 'query', 'q': a.text[:40]})
        return rc

    if a.command == 'summary':
        rc = _run_summary(path, old, old_mode)
        if rc == 0:
            append_metric(root, {'kind': 'index', 'cmd': 'summary'})
        return rc

    if a.command == 'changed':
        rc = _run_changed(root, mode, folder, path, old, a)
        if rc == 0:
            append_metric(root, {'kind': 'index', 'cmd': 'changed'})
        return rc

    if a.command == 'check':
        fresh = scan(root, mode, old)
        ok = (
            path.exists()
            and old_mode == mode
            and fresh == old
            and all((folder / x).exists() for x in ['PROJECT_MAP.md', 'DEPENDENCIES.json'])
        )
        print(f'fresh ({mode})' if ok else 'stale; run sync')
        return 0 if ok else 1

    folder.mkdir(parents=True, exist_ok=True)
    with lock(folder):
        old, _ = load(path)
        if a.command == 'checkpoint':
            fresh = scan(root, mode, old)
            cp_files = _fingerprint_map(fresh)
            atomic(
                cp_path,
                dump({
                    'version': VERSION,
                    'mode': mode,
                    'created_at': utc_now_iso(),
                    'files': cp_files,
                }),
            )
            print(f'Checkpoint saved ({mode}): {len(cp_files)} files')
            append_metric(root, {'kind': 'index', 'cmd': 'checkpoint', 'files': len(cp_files)})
            return 0

        fresh = scan(root, mode, {} if a.command == 'rebuild' else old)
        atomic(
            folder / 'PROJECT_MAP.md',
            '# File inventory (generated; query instead of reading wholesale)\n\n'
            + '\n'.join('- ' + json.dumps(n) for n in fresh)
            + '\n',
        )
        atomic(
            folder / 'DEPENDENCIES.json',
            dump(
                {
                    'method': 'heuristic import strings; unresolved, not complete graph',
                    'files': {n: r.get('imports', []) for n, r in fresh.items() if 'imports' in r},
                }
            ),
        )
        atomic(path, dump({'version': VERSION, 'mode': mode, 'files': fresh}))
        changed_count = sum(old.get(n) != r for n, r in fresh.items())
        removed_count = len(set(old) - set(fresh))
        print(f'Index ({mode}): {len(fresh)} files; {changed_count} changed/new; {removed_count} removed')
        append_metric(
            root,
            {
                'kind': 'index',
                'cmd': a.command,
                'files': len(fresh),
                'changed': changed_count,
                'removed': removed_count,
            },
        )
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as e:
        print('Index unavailable:', type(e).__name__, file=sys.stderr)
        sys.exit(2)
