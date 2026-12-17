import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ua_symbols  # noqa: E402
import ab_measure  # noqa: E402

IDX = HERE / 'project_index.py'
HOOK = HERE / 'ua_claude_hook.py'
INSTALL = HERE / 'ua_install.py'
# Installer tests only make sense in a package checkout: an installed copy has a marker-wrapped AGENTS.md.
IN_PACKAGE = 'universal-agent:begin' not in (HERE.parent / 'AGENTS.md').read_text(encoding='utf-8', errors='replace')
skip_installed = unittest.skipUnless(IN_PACKAGE, 'installer tests run from a universal-agent checkout only')


def run(script, cwd, *args, stdin=None, env=None, code=0):
    e = dict(os.environ)
    e.update(env or {})
    r = subprocess.run([sys.executable, str(script), *args], cwd=cwd, input=stdin,
                       capture_output=True, text=True, encoding='utf-8', env=e)
    assert r.returncode == code, f'{script.name} {args}: rc={r.returncode}\n{r.stdout}\n{r.stderr}'
    return r


def tree(p):
    return {str(f.relative_to(p)): f.read_bytes() for f in sorted(p.rglob('*')) if f.is_file() and '.git/' not in str(f)}


class SymbolTests(unittest.TestCase):
    def names(self, ext, src):
        return [n for n, _ in ua_symbols.extract(ext, src)]

    def test_dart_members_and_getters(self):
        n = self.names('.dart', 'class Foo extends X {\n  @override\n  Widget build(BuildContext c) {\n    return Container(child: Text("x"));\n  }\n'
                       '  Future<void> loadData() async {\n    final v = await fetch(1);\n    setState(() {});\n  }\n  String get title => "a";\n}\nvoid main() {}\n')
        self.assertEqual(n, ['Foo', 'Foo.build', 'Foo.loadData', 'Foo.title', 'main'])

    def test_typescript(self):
        n = self.names('.ts', 'export class Svc {\n  async fetchUser(id: string): Promise<User> {\n    if (id) {\n      doThing(id);\n    }\n  }\n}\n'
                       'export const useThing = () => {};\nexport type Id = string;\nfunction plain() {}\n')
        self.assertEqual(n, ['Svc', 'Svc.fetchUser', 'useThing', 'Id', 'plain'])

    def test_python_nested_closures_skipped(self):
        n = self.names('.py', 'class A:\n    def m(self):\n        def inner(): pass\n    class B:\n        def deep(self): pass\ndef top(): pass\n')
        self.assertEqual(n, ['A', 'A.m', 'A.B', 'A.B.deep', 'top'])

    def test_other_languages(self):
        self.assertIn('Repo.load', self.names('.kt', 'class Repo {\n    suspend fun load(id: Int): U = x\n}\n'))
        self.assertIn('Model.make', self.names('.swift', 'struct Model {\n    static func make() -> Model { Model() }\n}\n'))
        self.assertIn('Server.Start', self.names('.go', 'func (s *Server) Start() error { return nil }\n'))
        self.assertIn('Cfg.new', self.names('.rs', 'impl Cfg {\n    pub fn new() -> Self { Cfg }\n}\n'))
        self.assertIn('Main.names', self.names('.java', 'public class Main {\n    protected List<String> names() { return null; }\n}\n'))

    def test_body_range_named_params_and_arrow(self):
        src = 'class A {\n  void f({int a = 1}) {\n    x();\n  }\n  int g() => 3;\n}\n'.split('\n')
        self.assertEqual(ua_symbols.body_range('.dart', src, 1), (1, 3))
        self.assertEqual(ua_symbols.body_range('.dart', src, 4), (4, 4))


class IndexV5Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, body):
        f = self.p / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding='utf-8')

    def indexed(self, **env):
        run(IDX, self.p, 'rebuild', env=env)
        return set(json.loads((self.p / '.agent/index/INDEX.json').read_text())['files'])

    def test_source_files_with_sensitive_words_are_indexed(self):
        for rel in ('lib/services/token_service.dart', 'lib/screens/patient_list_screen.dart', 'lib/auth/password_field.dart',
                    'lib/backups/backup_service.dart', 'lib/vault/recovery_screen.dart', 'src/production_config.ts'):
            self.put(rel, 'class X {}\n' if rel.endswith('dart') else 'export const x = () => 1;\n')
        for rel in ('.env', 'my_secret.txt', 'secrets/key.dart', 'passport.pdf', 'logo.png', 'l10n/app_en.arb'):
            self.put(rel, 'SENTINEL')
        got = self.indexed()
        self.assertTrue({'lib/services/token_service.dart', 'lib/screens/patient_list_screen.dart', 'lib/auth/password_field.dart',
                         'lib/backups/backup_service.dart', 'lib/vault/recovery_screen.dart', 'src/production_config.ts'} <= got)
        for bad in ('.env', 'my_secret.txt', 'secrets/key.dart', 'passport.pdf', 'logo.png', 'l10n/app_en.arb'):
            self.assertNotIn(bad, got)
        strict = self.indexed(UA_STRICT_NAMES='1')
        self.assertNotIn('lib/services/token_service.dart', strict)

    def test_show_outline_and_errors(self):
        body = ''.join(f'    a{i}();\n' for i in range(200))
        self.put('lib/a.dart', f'class Foo {{\n  void big() {{\n{body}  }}\n  void small() {{}}\n}}\n')
        self.put('lib/b.dart', 'class Bar {\n  void small() {}\n}\n')
        self.put('app.py', 'class P:\n    def go(self):\n        return 1\n\n    def other(self):\n        pass\n')
        run(IDX, self.p, 'sync')
        out = run(IDX, self.p, 'show', 'P.go').stdout
        self.assertIn('def go(self):', out)
        self.assertNotIn('def other', out)
        out = run(IDX, self.p, 'show', 'Foo.big', '--max-lines', '20').stdout
        self.assertIn('truncated', out)
        self.assertEqual(run(IDX, self.p, 'show', 'small', code=3).returncode, 3)
        self.assertIn('Bar.small', run(IDX, self.p, 'show', 'small', code=3).stdout)
        self.assertIn('void small', run(IDX, self.p, 'show', 'Bar.small').stdout)
        self.assertEqual(run(IDX, self.p, 'show', 'nope', code=1).returncode, 1)
        self.assertIn('Foo.big', run(IDX, self.p, 'outline', 'lib/a.dart').stdout)
        self.put('my_secret.txt', 'SENTINEL')
        r = run(IDX, self.p, 'outline', 'my_secret.txt', code=1)
        self.assertNotIn('SENTINEL', r.stdout)
        self.assertEqual(run(IDX, self.p, 'outline', '../x.py', code=1).returncode, 1)

    def test_handoff_keeps_manual_text(self):
        self.put('a.py', 'def f(): pass\n')
        run(IDX, self.p, 'sync')
        run(IDX, self.p, 'checkpoint')
        run(IDX, self.p, 'handoff')
        st = self.p / '.agent/STATE.md'
        st.write_text(st.read_text().replace('## Goal\n- ', '## Goal\n- MY MANUAL GOAL'), encoding='utf-8')
        self.put('b.py', 'def g(): pass\n')
        run(IDX, self.p, 'handoff')
        txt = st.read_text()
        self.assertIn('MY MANUAL GOAL', txt)
        self.assertIn('+1', txt)
        self.assertEqual(txt.count('ua:auto:begin'), 1)
        self.assertLessEqual(len(txt.splitlines()), 40)


class HookTests(unittest.TestCase):
    def test_read_guard(self):
        with tempfile.TemporaryDirectory() as t:
            big, small = Path(t) / 'big.dart', Path(t) / 'small.dart'
            big.write_text('x' * 60_000)
            small.write_text('x')
            ev = lambda fp, **kw: json.dumps({'tool_name': 'Read', 'tool_input': {'file_path': str(fp), **kw}})
            self.assertEqual(run(HOOK, t, 'read-guard', stdin=ev(big), code=2).returncode, 2)
            self.assertIn('outline', run(HOOK, t, 'read-guard', stdin=ev(big), code=2).stderr)
            for stdin in (ev(big, limit=200), ev(big, offset=5), ev(small)):
                run(HOOK, t, 'read-guard', stdin=stdin)
            run(HOOK, t, 'read-guard', stdin=ev(big), env={'UA_ALLOW_BIG_READ': '1'})
            run(HOOK, t, 'read-guard', stdin='not json')
            run(HOOK, t, 'read-guard', stdin=json.dumps({'tool_name': 'Bash', 'tool_input': {}}))

    def test_session_start_prints_state(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            (p / 'a.py').write_text('def f(): pass\n')
            (p / '.agent').mkdir()
            (p / '.agent/STATE.md').write_text('# STATE\n- hello-state\n')
            out = run(HOOK, p, 'session-start', env={'CLAUDE_PROJECT_DIR': str(p)}).stdout
            self.assertIn('[Universal Agent]', out)
            self.assertIn('hello-state', out)


@skip_installed
class InstallerTests(unittest.TestCase):
    def inst(self, t, *args, code=0):
        return run(INSTALL, t, 'install', '--target', str(t), *args, code=code)

    def test_install_is_idempotent_and_preserves_user_files(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            (p / 'AGENTS.md').write_text('# My project rules\n- keep this\n')
            (p / '.claude').mkdir()
            (p / '.claude/settings.json').write_text(json.dumps({'model': 'sonnet', 'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'echo hi'}]}]}}))
            (p / 'CLAUDE.md').write_text('# Claude notes\n')
            (p / '.gitignore').write_text('node_modules/\n')
            self.inst(p, '--dry-run')
            self.assertFalse((p / 'scripts').exists())
            self.inst(p)
            first = tree(p)
            out = self.inst(p).stdout
            self.assertEqual(first, tree(p))
            self.assertIn('already up to date', out)
            agents = (p / 'AGENTS.md').read_text()
            self.assertIn('- keep this', agents)
            self.assertEqual(agents.count('universal-agent:begin'), 1)
            self.assertIn('Rules V5', agents)
            st = json.loads((p / '.claude/settings.json').read_text())
            self.assertEqual(st['model'], 'sonnet')
            self.assertEqual(st['hooks']['Stop'][0]['hooks'][0]['command'], 'echo hi')
            self.assertEqual(len(st['hooks']['SessionStart']), 1)
            self.assertNotIn('PreToolUse', st['hooks'])
            self.assertIn('@AGENTS.md', (p / 'CLAUDE.md').read_text())
            self.assertIn('# Claude notes', (p / 'CLAUDE.md').read_text())
            self.assertIn('node_modules/', (p / '.gitignore').read_text())
            self.assertIn('.agent/index/', (p / '.gitignore').read_text())
            gm = json.loads((p / '.gemini/settings.json').read_text())
            self.assertEqual(gm['context']['fileName'], ['GEMINI.md', 'AGENTS.md'])
            self.assertEqual((p / '.aider.conf.yml').read_text(), 'read: AGENTS.md\n')
            self.assertTrue((p / '.claude/agents/ua-explorer.md').is_file())
            self.assertEqual(run(INSTALL, p, 'doctor', '--target', str(p), code=0).returncode, 0)

    def test_profiles_and_uninstall(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            self.inst(p, '--profile', 'strict', '--agents', 'claude')
            st = json.loads((p / '.claude/settings.json').read_text())
            self.assertEqual(st['hooks']['PreToolUse'][0]['matcher'], 'Read')
            self.assertIn('Read(./.env)', st['permissions']['deny'])
            self.inst(p, '--profile', 'minimal', '--agents', 'claude')
            self.assertTrue((p / '.claude/settings.json').exists())  # minimal never removes; uninstall does
            run(INSTALL, p, 'uninstall', '--target', str(p))
            st = json.loads((p / '.claude/settings.json').read_text())
            self.assertNotIn('hooks', st)
            self.assertNotIn('Read(./.env)', st.get('permissions', {}).get('deny', []))
            self.assertFalse((p / 'AGENTS.md').exists())
            self.assertFalse((p / '.claude/agents/ua-explorer.md').exists())

    def test_invalid_json_untouched_and_unknown_agent(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            (p / '.claude').mkdir()
            (p / '.claude/settings.json').write_text('{ not json')
            self.inst(p, '--agents', 'claude')
            self.assertEqual((p / '.claude/settings.json').read_text(), '{ not json')
            self.assertNotEqual(run(INSTALL, p, 'install', '--target', str(p), '--agents', 'nope', code=1).returncode, 0)


@skip_installed
class UpgradeTests(unittest.TestCase):
    LEGACY = ('# My project rules\n- keep before\n\n# Universal Agent Rules V4\n\n## Objective\nold text\n\n## 1. Start\n- old\n\n'
              '*(Indexer details live in scripts/INDEX_CONTRACT.md)*\n\n# Other section\n- keep after\n')

    def test_v4_block_is_replaced_not_duplicated(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            (p / 'AGENTS.md').write_text(self.LEGACY)
            (p / 'scripts').mkdir()
            (p / 'scripts/test_project_index.py').write_text("self.assertEqual(data['version'], 3)\n")
            out = run(INSTALL, p, 'install', '--target', str(p), '--agents', 'claude').stdout
            self.assertIn('legacy', out)
            a = (p / 'AGENTS.md').read_text()
            self.assertNotIn('Rules V4', a)
            self.assertNotIn('old text', a)
            self.assertEqual(a.count('# Universal Agent Rules V5'), 1)
            self.assertIn('- keep before', a)
            self.assertIn('- keep after', a)
            self.assertLess(a.index('keep before'), a.index('Rules V5'))
            self.assertLess(a.index('Rules V5'), a.index('keep after'))
            self.assertEqual((p / 'scripts/test_project_index.py').read_text(), (HERE / 'test_project_index.py').read_text())
            self.assertTrue((p / 'scripts/test_v5.py').is_file())
            first = tree(p)
            run(INSTALL, p, 'install', '--target', str(p), '--agents', 'claude')
            self.assertEqual(first, tree(p))
            r = subprocess.run([sys.executable, str(p / 'scripts/test_project_index.py')], cwd=p, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[-800:])  # refreshed V4 test file passes against the V5 indexer

    def test_v4_only_file_becomes_v5_only(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            (p / 'AGENTS.md').write_text('# Universal Agent Rules V4\n\n## Objective\nold\n')
            run(INSTALL, p, 'install', '--target', str(p), '--agents', 'claude')
            a = (p / 'AGENTS.md').read_text()
            self.assertTrue(a.startswith('<!-- universal-agent:begin -->'))
            self.assertNotIn('V4', a)

    def test_doctor_survives_closed_pipe(self):
        with tempfile.TemporaryDirectory() as t:
            proc = subprocess.Popen(
                [sys.executable, str(INSTALL), 'doctor', '--target', str(t)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
                errors='replace',
            )
            first = proc.stdout.readline()
            proc.stdout.close()
            stderr = proc.stderr.read()
            proc.stderr.close()
            rc = proc.wait(timeout=10)
            self.assertIn('Universal Agent doctor', first)
            self.assertNotIn('Traceback', stderr)
            self.assertIn(rc, (0, 1))


class MeasureTests(unittest.TestCase):
    def test_transcript_dedup_and_units(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / 's.jsonl'
            m = {'type': 'assistant', 'message': {'id': 'm1', 'usage': {'input_tokens': 10, 'output_tokens': 20, 'cache_read_input_tokens': 1000, 'cache_creation_input_tokens': 100},
                                                  'content': [{'type': 'tool_use', 'id': 'tu1', 'name': 'Read', 'input': {'file_path': 'a'}}]}}
            r = {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'tu1', 'content': 'x' * 500}]}}
            f.write_text('\n'.join(json.dumps(x) for x in (m, m, r, r)))
            tr = ab_measure.parse_transcript(f)
            self.assertEqual((tr['turns'], tr['reads_whole'], tr['tool_result_bytes']), (1, 1, 500))
            self.assertAlmostEqual(ab_measure.units(tr), 10 + 1.25 * 100 + 0.1 * 1000 + 5 * 20)


if __name__ == '__main__':
    unittest.main()
