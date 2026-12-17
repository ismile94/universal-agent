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
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ua_symbols  # noqa: E402

VERSION = 4
SKIP = {
    '.git', '.agent', '.agents', 'node_modules', 'vendor', 'build', 'dist', 'out',
    'coverage', '.dart_tool', '.gradle', '.next', '__pycache__', '.venv', 'venv',
    'pods', 'target', '.cache', '.idea', '.vscode', '.pub-cache', '.pub',
    '.swiftpm', '.widget_preview', 'ephemeral', 'secrets', 'credentials',
    'patient_data', 'fixtures_private', 'vault_data', 'personal_docs',
}
CODE_EXT = set(ua_symbols.LANG)  # source files: exempt from filename-based secret heuristics
EXT = CODE_EXT | {
    '.sql', '.html', '.css', '.scss', '.yaml', '.yml', '.toml', '.json', '.xml',
    '.gradle', '.sh', '.ps1',
}
# Binary / generated / localisation assets: never indexed (they only add noise to the map).
ASSET_EXT = {
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.tiff', '.ico', '.icns', '.svg',
    '.ttf', '.otf', '.woff', '.woff2', '.eot', '.mp3', '.mp4', '.mov', '.wav', '.ogg', '.webm',
    '.zip', '.tar', '.gz', '.tgz', '.7z', '.rar', '.jar', '.aar', '.so', '.dll', '.exe', '.dylib',
    '.a', '.o', '.class', '.wasm', '.lottie', '.riv', '.arb',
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
    """Security gate. Source-code files are exempt from filename heuristics (symbol names are not secrets and
    the index never stores file bodies); set UA_STRICT_NAMES=1 to apply the heuristics to source files too."""
    if p.is_absolute() or p.anchor or '..' in p.parts:
        return False
    strict = os.environ.get('UA_STRICT_NAMES') == '1'
    for part in p.parts:
        low = part.lower()
        if low in SKIP or low.startswith('.env'):
            return False
        if is_dir and strict and SENSITIVE.search(part):
            return False
    if is_dir:
        return True
    name_low = p.name.lower()
    ext = p.suffix.lower()
    if name_low in EXCLUDE_NAMES or name_low == '.env' or name_low.startswith('.env.'):
        return False
    if ext in EXCLUDE_EXTS or ext in ASSET_EXT:
        return False
    if any(name_low.endswith(sfx) for sfx in EXCLUDE_COMPOUND):
        return False
    if strict or ext not in CODE_EXT:
        if SENSITIVE.search(p.name) or any(SENSITIVE.search(part) for part in p.parts[:-1]):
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
def lock(folder, timeout=2.0):
    f = open(folder / 'index.lock', 'a+b')
    locked = False
    try:
        f.seek(0, 2)
        if f.tell() == 0:
            f.write(b'0')
            f.flush()
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            f.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        yield
    finally:
        if locked:
            try:
                f.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()


def load(path):
    try:
        d = json.loads(path.read_text(encoding='utf-8'))
        if d['version'] == VERSION and isinstance(d.get('files'), dict):
            return d['files'], d.get('mode')
        return {}, None
    except (OSError, ValueError, KeyError, TypeError):
        return {}, None


def scan(root, mode, old, verify_hash=False):
    records = {}
    now_ns = time.time_ns()
    for name, f in enumerate_files(root, mode):
        st = f.stat()
        rec = {'size': st.st_size, 'mtime_ns': st.st_mtime_ns}
        ext = f.suffix.lower()
        if ext in EXT and st.st_size <= 2_000_000:
            previous = old.get(name, {})
            if (
                not verify_hash
                and previous.get('size') == st.st_size
                and previous.get('mtime_ns') == st.st_mtime_ns
                and 'sha256' in previous
                and (now_ns - st.st_mtime_ns) > 2_000_000_000
            ):
                rec['sha256'] = previous['sha256']
                rec.update({k: previous[k] for k in ('symbol_lines', 'imports') if k in previous})
            else:
                b = f.read_bytes()
                rec['sha256'] = hashlib.sha256(b).hexdigest()
                if previous.get('sha256') == rec['sha256']:
                    rec.update({k: previous[k] for k in ('symbol_lines', 'imports') if k in previous})
                elif b'\0' not in b and ext in CODE_EXT:
                    text = b.decode('utf-8', errors='replace').replace('\r\n', '\n').replace('\r', '\n')
                    rec['symbol_lines'] = {q: ln for q, ln in ua_symbols.extract(ext, text)}
                    rec['imports'] = sorted(
                        {a or c for a, c in IMPORT.findall(text) if re.fullmatch(r'[\w./@-]{1,160}', a or c)}
                    )[:300]
        records[name] = rec
    return records


def render_map(fresh):
    by_dir = {}
    for n in fresh:
        d, _, f = n.rpartition('/')
        by_dir.setdefault(d or '.', []).append(f)
    lines = [
        '# Project map (generated; use query / outline / show, never read wholesale)',
        f'{len(fresh)} indexed files in {len(by_dir)} directories',
        '',
    ]
    for d in sorted(by_dir):
        fs = by_dir[d]
        extra = len(fs) - 10
        lines.append(f"{d}/ ({len(fs)}): " + ', '.join(fs[:10]) + (f', +{extra} more' if extra > 0 else ''))
        if len(lines) > 250:
            lines.append('... map truncated; use `query --kind path`')
            break
    return '\n'.join(lines) + '\n'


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
        return 1, 0, 0
    q = a.text.casefold()
    limit = max(1, min(a.limit if a.limit is not None else 15, 50))
    results = []
    for name, r in old.items():
        lines = r.get('symbol_lines', {})
        s = [x for x in lines if q in x.casefold()]
        s.sort(key=lambda x: (x.rsplit('.', 1)[-1].casefold() != q, lines[x]))
        d = [x for x in r.get('imports', []) if q in x.casefold()]
        p = q in name.casefold()
        if (
            (a.kind in ('all', 'path') and p)
            or (a.kind in ('all', 'symbol') and s)
            or (a.kind in ('all', 'dependency') and d)
        ):
            exact = any(x.rsplit('.', 1)[-1].casefold() == q for x in s)
            sym_fmt = [f'{x}:{lines[x]}' for x in s[:5]]
            results.append((not exact, not p, name, sym_fmt, d[:5]))
    out_lines = [
        name
        + (' | symbols: ' + ', '.join(s) if s else '')
        + (' | imports: ' + ', '.join(d) if d else '')
        for _, _, name, s, d in sorted(results)[:limit]
    ]
    out_lines.append(f'{min(limit, len(results))}/{len(results)} matches')
    rendered = '\n'.join(out_lines)
    print(rendered)
    return 0, len(results), len(rendered.encode('utf-8'))


def _read_text(root, rel):
    f = _safe_file(root, Path(rel))
    if f is None:
        return None, None
    try:
        return f, f.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None, None


def _run_outline(root, a):
    f, text = _read_text(root, a.text.replace('\\', '/'))
    if f is None:
        print('Not available (missing, excluded by security rules, or outside the repo).')
        return 1
    syms = ua_symbols.extract(f.suffix, text)
    n_lines = text.count('\n') + 1
    print(f'# {a.text} ({n_lines} lines, {len(syms)} symbols)')
    shown = '\n'.join(f'{ln}\t{q}' for q, ln in sorted(syms, key=lambda x: x[1])[:200])
    print(shown)
    append_metric(root, {'kind': 'outline', 'file_bytes': f.stat().st_size, 'shown_bytes': len(shown)})
    return 0


def _run_show(root, old, a):
    if not old:
        print('Index missing/empty; run sync first.')
        return 1
    name = a.text
    if not name:
        print('Usage: project_index.py show <Symbol | Class.member> [--file PATH] [--max-lines N]')
        return 2
    exact_q, exact_bare, partial = [], [], []
    for fname, r in sorted(old.items()):
        if a.file and not (fname == a.file or fname.endswith('/' + a.file.lstrip('./'))):
            continue
        for sym, ln in r.get('symbol_lines', {}).items():
            bare = sym.rsplit('.', 1)[-1]
            if sym == name:
                exact_q.append((fname, sym, ln))
            elif bare == name:
                exact_bare.append((fname, sym, ln))
            elif name.casefold() in sym.casefold():
                partial.append((fname, sym, ln))
    hits = exact_q or exact_bare or partial
    is_partial = not (exact_q or exact_bare)
    if not hits:
        print(f'No symbol matching {name!r}. Try: query {name}')
        return 1
    if len(hits) > 1:
        print(f'{len(hits)} matches for {name!r}; narrow with Class.member or --file PATH:')
        for fname, sym, ln in hits[:10]:
            print(f'  {fname}:{ln}  {sym}')
        return 3
    fname, sym, ln = hits[0]
    f, text = _read_text(root, fname)
    if f is None:
        print('File no longer available; run sync.')
        return 1
    lines = text.split('\n')
    max_lines = max(10, min(a.max_lines, 400))
    start, end = ua_symbols.body_range(f.suffix, lines, ln - 1, max_lines)
    truncated = max(0, (end - start + 1) - max_lines)
    if truncated:
        end = start + max_lines - 1
    body = '\n'.join(lines[start:end + 1])
    print(f'# {fname}:{start + 1}-{end + 1} ({sym})' + (' [closest match, not exact]' if is_partial else ''))
    print(body)
    if truncated:
        print(f'# ... truncated, {truncated} more lines: Read {fname} with offset={end + 2}')
    append_metric(root, {'kind': 'show', 'file_bytes': f.stat().st_size, 'shown_bytes': len(body)})
    return 0


AUTO_BEGIN = '<!-- ua:auto:begin -->'
AUTO_END = '<!-- ua:auto:end -->'


def _run_handoff(root, mode, folder, path, old, a):
    """Write script-generated facts into .agent/STATE.md; the agent fills Goal/Done/Next by hand."""
    facts = [f'## Auto facts ({utc_now_iso()})', f'- Workspace: {mode}, {len(old)} indexed files']
    cp_path = folder / 'CHECKPOINT.json'
    base_map, label = None, None
    if cp_path.is_file() and not cp_path.is_symlink():
        try:
            cp = json.loads(cp_path.read_text(encoding='utf-8'))
            if isinstance(cp.get('files'), dict):
                base_map, label = _fingerprint_map(cp['files']), 'checkpoint'
        except (OSError, ValueError, TypeError):
            pass
    if base_map is not None:
        cur = _fingerprint_map(scan(root, mode, old, verify_hash=getattr(a, 'verify_hash', False)))
        added = sorted(k for k in cur if k not in base_map)
        removed = sorted(k for k in base_map if k not in cur)
        modified = sorted(k for k in cur if k in base_map and cur[k] != base_map[k])
        facts.append(f'- Changed since {label}: +{len(added)} ~{len(modified)} -{len(removed)}')
        for tag, items in (('+', added), ('~', modified), ('-', removed)):
            for p in items[:5]:
                facts.append(f'  {tag} {p}')
    if mode == 'git':
        try:
            log = os.fsdecode(git(root, 'log', '-5', '--pretty=%h %s')).strip().splitlines()
            facts.append('- Recent commits:')
            facts.extend(f'  {x[:100]}' for x in log)
        except (OSError, subprocess.CalledProcessError):
            pass
    block = AUTO_BEGIN + '\n' + '\n'.join(facts[:16]) + '\n' + AUTO_END
    state = root / '.agent' / 'STATE.md'
    if state.is_symlink():
        raise RuntimeError('Refusing symlink STATE.md')
    state.parent.mkdir(parents=True, exist_ok=True)
    if state.exists():
        cur = state.read_text(encoding='utf-8')
        if AUTO_BEGIN in cur and AUTO_END in cur:
            head, rest = cur.split(AUTO_BEGIN, 1)
            tail = rest.split(AUTO_END, 1)[1]
            new = head + block + tail
        else:
            lines = cur.split('\n', 1)
            new = lines[0] + '\n\n' + block + '\n' + (lines[1] if len(lines) > 1 else '')
    else:
        new = (
            '# STATE (keep <= 40 lines; auto block is script-generated)\n\n' + block
            + '\n\n## Goal\n- \n\n## Done\n- \n\n## Next\n- \n\n## Decisions / traps\n- \n'
        )
    atomic(state, new)
    print(f'STATE.md updated ({len(new.splitlines())} lines). Fill Goal/Done/Next by hand (<= 20 lines), then start a fresh chat.')
    append_metric(root, {'kind': 'index', 'cmd': 'handoff'})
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

    fresh = scan(root, mode, old, verify_hash=getattr(a, 'verify_hash', False))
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
        choices=['sync', 'check', 'rebuild', 'query', 'checkpoint', 'changed', 'summary', 'outline', 'show', 'handoff'],
    )
    ap.add_argument('text', nargs='?', default='')
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--kind', choices=['all', 'path', 'symbol', 'dependency'], default='all')
    ap.add_argument('--root', default=None)
    ap.add_argument('--file', default=None, help='show: restrict to this file')
    ap.add_argument('--max-lines', type=int, default=150, help='show: body line cap')
    ap.add_argument('--verify-hash', action='store_true', help='bypass stat cache and re-hash all indexed files')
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
        rc, hits, shown_bytes = _run_query(path, old, a)
        if rc == 0:
            append_metric(root, {'kind': 'index', 'cmd': 'query', 'q': a.text[:40], 'hits': hits, 'shown_bytes': shown_bytes})
        return rc

    if a.command == 'outline':
        return _run_outline(root, a)

    if a.command == 'show':
        return _run_show(root, old, a)

    if a.command == 'handoff':
        return _run_handoff(root, mode, folder, path, old, a)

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
        fresh = scan(root, mode, old, verify_hash=a.verify_hash)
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
            fresh = scan(root, mode, old, verify_hash=a.verify_hash)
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

        fresh = scan(root, mode, {} if a.command == 'rebuild' else old, verify_hash=(a.command == 'rebuild' or a.verify_hash))
        atomic(folder / 'PROJECT_MAP.md', render_map(fresh))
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
    except BrokenPipeError:
        sys.exit(0)  # output piped into head/less and closed early: not an error
    except (OSError, RuntimeError, subprocess.CalledProcessError) as e:
        print('Index unavailable:', type(e).__name__, file=sys.stderr)
        sys.exit(2)
