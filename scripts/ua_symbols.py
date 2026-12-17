#!/usr/bin/env python3
"""Heuristic, offline symbol extraction (regex + indentation), not a compiler or LSP.

extract(ext, text)  -> [(qualified_name, line_number_1_based), ...] in file order, first definition wins.
body_range(ext, lines, start_idx, max_lines) -> (start_idx, end_idx) 0-based inclusive.

Members are qualified with their container (``Class.method``) using indentation of formatted code
(dart format, prettier, black, gofmt, rustfmt ...). Unformatted code degrades gracefully to bare names.
"""
import re

LANG = {
    '.py': 'py', '.rb': 'rb', '.dart': 'dart',
    '.js': 'js', '.jsx': 'js', '.mjs': 'js', '.cjs': 'js', '.ts': 'js', '.tsx': 'js', '.vue': 'js', '.svelte': 'js',
    '.kt': 'kt', '.kts': 'kt', '.swift': 'swift', '.java': 'java', '.cs': 'java',
    '.go': 'go', '.rs': 'rs', '.php': 'php',
    '.c': 'c', '.cc': 'c', '.cpp': 'c', '.h': 'c', '.hpp': 'c',
}
MAX_SYMBOLS = 600
_BAD_TYPE = frozenset('return await yield new throw else in is as if for while switch case catch assert const final var late do try export import part with'.split())
_BAD_NAME = frozenset('if for while switch catch return assert super this function constructor else do try'.split())

# ---- Dart ----
_DART_CLS = re.compile(r'^(?:(?:abstract|base|final|sealed|interface|mixin)\s+)*(class|mixin|enum|extension)\s+(?:type\s+)?([A-Za-z_]\w*)')
_DART_TYPEDEF = re.compile(r'^typedef\s+([A-Za-z_]\w*)')
_DART_FN = re.compile(r'^(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:external|static|abstract|factory|covariant)\s+)*([A-Za-z_]\w*(?:<[^()=;{}]*>)?\??)\s+([A-Za-z_]\w*)\s*(?:<[^()=;{}]*>)?\(')
_DART_GET = re.compile(r'^(?:static\s+)?[A-Za-z_]\w*(?:<[^()=;{}]*>)?\??\s+(?:get|set)\s+([A-Za-z_]\w*)\b')
# ---- JS / TS ----
_JS_CLS = re.compile(r'^(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:const\s+)?(class|interface|enum|namespace|module)\s+([A-Za-z_$][\w$]*)')
_JS_TYPE = re.compile(r'^(?:export\s+)?(?:declare\s+)?type\s+([A-Za-z_$][\w$]*)\s*(?:<[^=]*>)?\s*=')
_JS_FN = re.compile(r'^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)')
_JS_ARROW = re.compile(r'^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+?)?=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*(?::\s*[^=]+?)?=>|[A-Za-z_$][\w$]*\s*=>)')
_JS_FIELD_ARROW = re.compile(r'^(?:(?:public|private|protected|static|readonly|override)\s+)*([A-Za-z_$#][\w$]*)\s*(?::[^=]+?)?=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*(?::\s*[^=]+?)?=>|[A-Za-z_$][\w$]*\s*=>)')
_JS_METHOD = re.compile(r'^(?:(?:public|private|protected|static|async|readonly|override|abstract|get|set)\s+)*\*?\s*([A-Za-z_$#][\w$]*)\s*(?:<[^>()]*>)?\s*\([^)]*\)\s*(?::\s*[^{;=]+)?\{')
_JS_METHOD_ML = re.compile(r'^(?:(?:public|private|protected|static|async|readonly|override|abstract|get|set)\s+)*\*?\s*([A-Za-z_$#][\w$]*)\s*(?:<[^>()]*>)?\s*\(')
# ---- Python / Ruby ----
_PY_CLS = re.compile(r'^class\s+([A-Za-z_]\w*)')
_PY_FN = re.compile(r'^(?:async\s+)?def\s+([A-Za-z_]\w*)')
_RB_CLS = re.compile(r'^(?:class|module)\s+([A-Z]\w*(?:::\w+)*)')
_RB_FN = re.compile(r'^def\s+(?:self\.)?([\w?!=]+)')
# ---- Kotlin ----
_KT_CLS = re.compile(r'^(?:(?:public|private|protected|internal|open|abstract|sealed|data|enum|annotation|inner|value|inline|fun)\s+)*(class|interface|object)\s+([A-Za-z_]\w*)')
_KT_FN = re.compile(r'^(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:public|private|protected|internal|open|override|abstract|suspend|inline|operator|infix|tailrec|external|final|const)\s+)*fun\s+(?:<[^>]+>\s+)?(?:[\w.<>?]+\.)?([A-Za-z_]\w*)\s*\(')
# ---- Swift ----
_SW_CLS = re.compile(r'^(?:@\w+\s+)*(?:(?:public|private|fileprivate|internal|open|final)\s+)*(class|struct|enum|protocol|extension|actor)\s+([A-Za-z_][\w.]*)')
_SW_FN = re.compile(r'^(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:public|private|fileprivate|internal|open|final|static|class|override|mutating|nonmutating|convenience|required)\s+)*func\s+([A-Za-z_]\w*)')
# ---- Java / C# ----
_JV_CLS = re.compile(r'^(?:(?:public|private|protected|internal|static|final|abstract|sealed|partial|non-sealed|strictfp)\s+)*(class|interface|enum|record|struct)\s+([A-Za-z_]\w*)')
_JV_FN = re.compile(r'^(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:public|private|protected|internal|static|final|abstract|override|virtual|async|synchronized|sealed|partial|extern|new|default|native|unsafe)\s+)+(?:<[^>]+>\s+)?[\w<>\[\],.?]+(?:\s*\[\s*\])*\s+([A-Za-z_]\w*)\s*(?:<[^>]*>)?\(')
_JV_FN_NOMOD = re.compile(r'^(?:@\w+(?:\([^)]*\))?\s+)*(?:<[^>]+>\s+)?([A-Za-z_][\w<>\[\],.?]*)(?:\s*\[\s*\])*\s+([A-Za-z_]\w*)\s*(?:<[^>]*>)?\(')
# ---- Go / Rust / PHP / C ----
_GO_FN = re.compile(r'^func\s+(?:\(\s*(?:\w+\s+)?\*?([A-Za-z_]\w*)(?:\[[^\]]*\])?\s*\)\s*)?([A-Za-z_]\w*)')
_GO_TYPE = re.compile(r'^type\s+([A-Za-z_]\w*)\s+(?:struct|interface)\b')
_RS_FN = re.compile(r'^(?:pub(?:\([^)]*\))?\s+)?(?:(?:async|unsafe|const|extern(?:\s+"[^"]*")?)\s+)*fn\s+([A-Za-z_]\w*)')
_RS_CLS = re.compile(r'^(?:pub(?:\([^)]*\))?\s+)?(struct|enum|trait|union|mod)\s+([A-Za-z_]\w*)')
_RS_IMPL = re.compile(r"^impl(?:<[^>]*>)?\s+(?:[\w:<>,\s&']+?\s+for\s+)?([A-Za-z_]\w*)")
_PHP_CLS = re.compile(r'^(?:abstract\s+|final\s+)?(class|interface|trait|enum)\s+([A-Za-z_]\w*)')
_PHP_FN = re.compile(r'^(?:(?:public|private|protected|static|abstract|final)\s+)*function\s+&?([A-Za-z_]\w*)')
_C_CLS = re.compile(r'^(?:typedef\s+)?(class|struct|enum(?:\s+class)?|union|namespace)\s+([A-Za-z_]\w*)')
_C_FN = re.compile(r'^(?:(?:static|inline|extern|const|unsigned|virtual|constexpr)\s+)*[\w:<>*&]+[\s*&]+([A-Za-z_]\w*(?:::\w+)?)\s*\([^;]*(?:\)\s*(?:const)?\s*\{?\s*)?$')
_C_BAD = frozenset('if for while switch return else typedef using namespace sizeof do'.split())

_MASK_PY = re.compile(
    r'#[^\n]*|"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'',
)
_MASK_RB = re.compile(
    r'#[^\n]*|^=begin\b[\s\S]*?^=end\b[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'',
    re.M,
)
_MASK_TRIPLE = re.compile(
    r'//[^\n]*|"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|/\*[\s\S]*?\*/',
)
_MASK_TICK = re.compile(
    r'//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|/\*[\s\S]*?\*/|`(?:\\.|[^`\\])*`',
)
_MASK_C = re.compile(
    r'//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|/\*[\s\S]*?\*/',
)


def _blank_keep_nl(s):
    return ''.join('\n' if ch == '\n' else ' ' for ch in s)


def _mask_multiline(lang, text):
    """Mask multiline comments and multiline/template strings while preserving exact line numbers."""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    if lang == 'py':
        rx = _MASK_PY
        def repl(m):
            s = m.group(0)
            return _blank_keep_nl(s) if s.startswith(('"""', "'''")) else s
    elif lang == 'rb':
        rx = _MASK_RB
        def repl(m):
            s = m.group(0)
            return _blank_keep_nl(s) if s.startswith('=begin') else s
    elif lang in ('dart', 'kt', 'swift', 'java'):
        rx = _MASK_TRIPLE
        def repl(m):
            s = m.group(0)
            return _blank_keep_nl(s) if s.startswith(('/*', '"""', "'''")) else s
    elif lang in ('js', 'go'):
        rx = _MASK_TICK
        def repl(m):
            s = m.group(0)
            return _blank_keep_nl(s) if s.startswith(('/*', '`')) else s
    else:
        rx = _MASK_C
        def repl(m):
            s = m.group(0)
            return _blank_keep_nl(s) if s.startswith('/*') else s
    return rx.sub(repl, text)


def _m(lang, s, in_container):
    """-> (name, is_container, emit) or None. `s` is the stripped line."""
    if lang == 'dart':
        m = _DART_CLS.match(s)
        if m and m.group(2) != 'on':
            return m.group(2), True, True
        m = _DART_TYPEDEF.match(s)
        if m:
            return m.group(1), False, True
        m = _DART_GET.match(s)
        if m:
            return m.group(1), False, True
        m = _DART_FN.match(s)
        if m and m.group(1) not in _BAD_TYPE and m.group(2) not in _BAD_NAME:
            return m.group(2), False, True
    elif lang == 'js':
        m = _JS_CLS.match(s)
        if m:
            return m.group(2), True, True
        m = _JS_TYPE.match(s)
        if m:
            return m.group(1), False, True
        m = _JS_FN.match(s) or _JS_ARROW.match(s)
        if m:
            return m.group(1), False, True
        if in_container:
            m = _JS_METHOD.match(s)
            if m and m.group(1) not in _BAD_NAME:
                return m.group(1), False, True
            m = _JS_FIELD_ARROW.match(s)
            if m and m.group(1) not in _BAD_NAME:
                return m.group(1), False, True
            m = _JS_METHOD_ML.match(s)
            if (
                m
                and m.group(1) not in _BAD_NAME
                and not s.endswith(';')
                and '=' not in s.split('(', 1)[0]
                and s.count('(') > s.count(')')
            ):
                return m.group(1), False, True
    elif lang == 'py':
        m = _PY_CLS.match(s)
        if m:
            return m.group(1), True, True
        m = _PY_FN.match(s)
        if m:
            return m.group(1), False, True
    elif lang == 'rb':
        m = _RB_CLS.match(s)
        if m:
            return m.group(1), True, True
        m = _RB_FN.match(s)
        if m:
            return m.group(1), False, True
    elif lang == 'kt':
        m = _KT_FN.match(s)
        if m:
            return m.group(1), False, True
        m = _KT_CLS.match(s)
        if m:
            return m.group(2), True, True
    elif lang == 'swift':
        m = _SW_FN.match(s)
        if m:
            return m.group(1), False, True
        m = _SW_CLS.match(s)
        if m and m.group(2) not in ('func', 'var', 'let'):
            return m.group(2), True, True
    elif lang == 'java':
        m = _JV_CLS.match(s)
        if m:
            return m.group(2), True, True
        m = _JV_FN.match(s)
        if m and m.group(1) not in _BAD_NAME:
            return m.group(1), False, True
        if in_container and '=' not in s.split('(', 1)[0]:
            m = _JV_FN_NOMOD.match(s)
            if m and m.group(1) not in _BAD_TYPE and m.group(2) not in _BAD_NAME:
                return m.group(2), False, True
    elif lang == 'go':
        m = _GO_FN.match(s)
        if m:
            return (f'{m.group(1)}.{m.group(2)}' if m.group(1) else m.group(2)), False, True
        m = _GO_TYPE.match(s)
        if m:
            return m.group(1), False, True
    elif lang == 'rs':
        m = _RS_FN.match(s)
        if m:
            return m.group(1), False, True
        m = _RS_CLS.match(s)
        if m:
            return m.group(2), True, True
        m = _RS_IMPL.match(s)
        if m:
            return m.group(1), True, False
    elif lang == 'php':
        m = _PHP_CLS.match(s)
        if m:
            return m.group(2), True, True
        m = _PHP_FN.match(s)
        if m:
            return m.group(1), False, True
    elif lang == 'c':
        m = _C_CLS.match(s)
        if m:
            return m.group(2), True, True
    return None


def extract(ext, text):
    lang = LANG.get(ext.lower())
    if not lang:
        return []
    text = _mask_multiline(lang, text)
    out, seen, stack = [], set(), []  # stack entries: [indent, name, kind, member_indent]
    indent_langs = lang in ('py', 'rb')
    for n, raw in enumerate(text.split('\n'), 1):
        s = raw.strip()
        if not s:
            continue
        if indent_langs:
            if s.startswith('#'):
                continue
        elif s.startswith(('//', '/*', '*')):
            continue
        ind = len(raw.expandtabs(4)) - len(raw.expandtabs(4).lstrip())
        while stack and ind <= stack[-1][0]:
            stack.pop()
        top_cls = stack[-1] if stack and stack[-1][2] == 'cls' else None
        in_container = top_cls is not None
        if lang in ('js', 'java', 'c') and top_cls is not None and top_cls[3] is not None and ind != top_cls[3]:
            in_container = False  # deeper than member level: method bodies, not members
        hit = _m(lang, s, in_container)
        if lang == 'c' and hit is None and (ind == 0 or in_container) and not s.startswith('#'):
            if '=' not in s.split('(', 1)[0]:
                m = _C_FN.match(s)
                if m and m.group(1).split('::')[-1] not in _C_BAD and not s.endswith(';'):
                    hit = (m.group(1), False, True)
        if hit is None:
            continue
        name, is_cls, emit = hit
        chain = [e[1] for e in stack]
        if indent_langs and any(e[2] == 'fn' for e in stack):
            continue  # nested closure / local class inside a function
        if lang in ('js', 'java', 'c') and in_container and not is_cls and top_cls[3] is None:
            top_cls[3] = ind
        if is_cls:
            q = '.'.join(chain + [name])
            stack.append([ind, name, 'cls', None])
        else:
            q = '.'.join(chain + [name]) if (chain and '.' not in name) else name
            if indent_langs:
                stack.append([ind, name, 'fn', None])
        if emit and q not in seen:
            seen.add(q)
            out.append((q, n))
            if len(out) >= MAX_SYMBOLS:
                break
    return out


def _strip(line):
    """Remove strings and trailing // comments from one line (single-line heuristic)."""
    line = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`', '""', line)
    line = re.sub(r'/\*.*?\*/', '', line)
    return re.sub(r'//.*$', '', line)


def _brace_end(lines, i, cap):
    depth = paren = 0
    started = False
    for j in range(i, min(len(lines), i + cap)):
        for ch in _strip(lines[j]):
            if ch == '(':
                paren += 1
            elif ch == ')':
                paren -= 1
            elif paren <= 0 and ch == '{':
                depth += 1
                started = True
            elif paren <= 0 and ch == '}':
                depth -= 1
                if started and depth <= 0:
                    return j
            elif ch == ';' and not started and paren <= 0:
                return j
        if not started and j - i >= 15:
            return j
    return min(len(lines) - 1, i + cap - 1)


def _indent_end(lines, i, cap):
    base = len(lines[i].expandtabs(4)) - len(lines[i].expandtabs(4).lstrip())
    last, paren = i, 0
    for j in range(i, min(len(lines), i + cap)):
        ln = lines[j]
        if j > i and paren <= 0 and ln.strip():
            if len(ln.expandtabs(4)) - len(ln.expandtabs(4).lstrip()) <= base:
                break
        if ln.strip():
            last = j
        s = _strip(ln)
        paren += s.count('(') + s.count('[') - s.count(')') - s.count(']')
    return last


def _ruby_end(lines, i, cap):
    first = _strip(lines[i])
    if re.search(r';\s*end(?:\s|#|$)', first) or re.match(r'^def\s+[^=]+\s*=\s*', first):
        return i
    base = len(lines[i].expandtabs(4)) - len(lines[i].expandtabs(4).lstrip())
    for j in range(i + 1, min(len(lines), i + cap)):
        ln = lines[j]
        s = ln.strip()
        if not s:
            continue
        ind = len(ln.expandtabs(4)) - len(ln.expandtabs(4).lstrip())
        if ind <= base and re.match(r'^end(?:\s|#|$)', s):
            return j
    return _indent_end(lines, i, cap)


def body_range(ext, lines, start_idx, max_lines=150):
    lang = LANG.get(ext.lower(), '')
    cap = max(max_lines * 4, 400)
    limit = min(len(lines), start_idx + cap)
    masked_slice = _mask_multiline(lang, '\n'.join(lines[start_idx:limit])).split('\n')
    if lang == 'py':
        rel_end = _indent_end(masked_slice, 0, cap)
    elif lang == 'rb':
        rel_end = _ruby_end(masked_slice, 0, cap)
    else:
        rel_end = _brace_end(masked_slice, 0, cap)
    end = start_idx + rel_end
    start = start_idx
    while start > 0 and start - start_idx > -3 and lines[start - 1].strip().startswith('@'):
        start -= 1  # keep decorators / annotations that belong to the definition
    return start, end
