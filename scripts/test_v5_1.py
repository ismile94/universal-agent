import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ab_measure  # noqa: E402
import metrics_report  # noqa: E402
import project_index  # noqa: E402
import ua_install  # noqa: E402
import ua_symbols  # noqa: E402

IDX = HERE / 'project_index.py'
QUIET = HERE / 'quiet_run.py'
METRICS = HERE / 'metrics_report.py'
HOOK = HERE / 'ua_claude_hook.py'
INSTALL = HERE / 'ua_install.py'
AB = HERE / 'ab_measure.py'
IN_PACKAGE = 'universal-agent:begin' not in (HERE.parent / 'AGENTS.md').read_text(encoding='utf-8', errors='replace')
skip_installed = unittest.skipUnless(IN_PACKAGE, 'installer tests run from a universal-agent checkout only')


def run(script, cwd, *args, stdin=None, env=None, code=0):
    e = dict(os.environ)
    e.update(env or {})
    r = subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        env=e,
    )
    assert r.returncode == code, f'{script.name} {args}: rc={r.returncode}\n{r.stdout}\n{r.stderr}'
    return r


class CrossPlatformInstallerTests(unittest.TestCase):
    def test_detect_python_avoids_windows_store_stub_and_picks_macos_python3(self):
        with mock.patch.object(ua_install.os, 'name', 'nt'):
            self.assertTrue(ua_install._is_windows_store_stub(r'C:\Users\u\AppData\Local\Microsoft\WindowsApps\python3.exe'))
            self.assertFalse(ua_install._is_windows_store_stub(r'C:\Python312\python.exe'))

        def fake_which_win(cmd):
            return {
                'py': r'C:\Windows\py.exe',
                'python': r'C:\Users\u\AppData\Local\Microsoft\WindowsApps\python.exe',
                'python3': r'C:\Users\u\AppData\Local\Microsoft\WindowsApps\python3.exe',
            }.get(cmd)

        ok_proc = mock.Mock(returncode=0)
        with mock.patch.object(ua_install.os, 'name', 'nt'), \
             mock.patch.object(ua_install.shutil, 'which', side_effect=fake_which_win), \
             mock.patch.object(ua_install.subprocess, 'run', return_value=ok_proc):
            self.assertEqual(ua_install._detect_python(platform_nt=True), 'py -3')

        def fake_which_mac(cmd):
            return {'python3': '/opt/homebrew/bin/python3', 'python': None}.get(cmd)

        with mock.patch.object(ua_install.shutil, 'which', side_effect=fake_which_mac), \
             mock.patch.object(ua_install.subprocess, 'run', return_value=ok_proc):
            self.assertEqual(ua_install._detect_python(platform_nt=False), 'python3')

    @skip_installed
    def test_portable_claude_hook_command_executes_under_shell(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            run(INSTALL, p, 'install', '--target', str(p), '--agents', 'claude,antigravity')
            st = json.loads((p / '.claude/settings.json').read_text(encoding='utf-8'))
            cmd = st['hooks']['SessionStart'][0]['hooks'][0]['command']
            self.assertNotIn('$CLAUDE_PROJECT_DIR', cmd)
            # Rebind the leading interpreter token to sys.executable so CI/venvs run deterministically.
            prefix = ua_install._py()
            self.assertTrue(cmd.startswith(prefix + ' '))
            exec_cmd = f'"{sys.executable}"' + cmd[len(prefix):]
            env = dict(os.environ, CLAUDE_PROJECT_DIR=str(p))
            r = subprocess.run(exec_cmd, shell=True, cwd=str(p), env=env, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn('[Universal Agent]', r.stdout)

            ag_hooks = json.loads((p / '.agents/hooks.json').read_text(encoding='utf-8'))
            self.assertIn('universal-v4-index', ag_hooks)

    @skip_installed
    def test_uninstall_all_removes_adapters_and_scripts_keeps_notes(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            (p / '.gemini').mkdir()
            (p / '.gemini/settings.json').write_text(json.dumps({'theme': 'dark', 'context': {'fileName': ['GEMINI.md']}}), encoding='utf-8')
            (p / '.aider.conf.yml').write_text('dark-mode: true\n', encoding='utf-8')
            run(INSTALL, p, 'install', '--target', str(p), '--agents', 'all,copilot-chat', '--with-tests')
            self.assertTrue((p / 'scripts/project_index.py').is_file())
            self.assertTrue((p / '.agents/hooks.json').is_file())
            self.assertTrue((p / '.github/copilot-instructions.md').is_file())

            run(INSTALL, p, 'uninstall', '--target', str(p), '--all')
            self.assertFalse((p / 'AGENTS.md').exists())
            self.assertFalse((p / 'CLAUDE.md').exists())
            self.assertFalse((p / '.agents/hooks.json').exists())
            self.assertFalse((p / '.github/copilot-instructions.md').exists())
            self.assertFalse((p / 'scripts/project_index.py').exists())
            gm = json.loads((p / '.gemini/settings.json').read_text(encoding='utf-8'))
            self.assertEqual(gm.get('theme'), 'dark')
            self.assertNotIn('AGENTS.md', gm.get('context', {}).get('fileName', []))
            self.assertEqual((p / '.aider.conf.yml').read_text(encoding='utf-8'), 'dark-mode: true\n')
            self.assertTrue((p / '.agent/STATE.md').is_file())
            self.assertTrue((p / '.agent/PITFALLS.md').is_file())

    @skip_installed
    def test_v4_to_v5_1_auto_upgrade_hooks_and_index(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            (p / 'app.py').write_text('def hello(): return 1\n', encoding='utf-8')
            (p / 'AGENTS.md').write_text('# User Rules\n- keep me\n\n# Universal Agent Rules V4\nold\n', encoding='utf-8')
            (p / '.claude').mkdir()
            (p / '.claude/settings.json').write_text(json.dumps({
                'hooks': {
                    'SessionStart': [
                        {'matcher': '', 'hooks': [{'type': 'command', 'command': 'python "$CLAUDE_PROJECT_DIR/scripts/ua_claude_hook.py" session-start'}]},
                        {'matcher': '', 'hooks': [{'type': 'command', 'command': 'echo user-hook'}]},
                    ]
                }
            }), encoding='utf-8')
            (p / '.agents').mkdir()
            (p / '.agents/hooks.json').write_text(json.dumps({
                'universal-v4-index': {'SessionStart': [{'type': 'command', 'command': 'python scripts/index_hook.py'}]},
                'custom-user-hook': {'Stop': [{'type': 'command', 'command': 'echo keep'}]},
            }), encoding='utf-8')
            (p / '.agent/index').mkdir(parents=True)
            (p / '.agent/index/INDEX.json').write_text('{"version": 3, "files": {}}', encoding='utf-8')
            (p / '.agent/STATE.md').write_text('# STATE\n## Goal\n- Keep manual goal\n', encoding='utf-8')
            (p / 'scripts').mkdir()
            (p / 'scripts/test_project_index.py').write_text('old v4 test', encoding='utf-8')

            run(INSTALL, p, 'install', '--target', str(p), '--agents', 'all')
            run(p / 'scripts/project_index.py', p, 'rebuild')

            ag = (p / 'AGENTS.md').read_text(encoding='utf-8')
            self.assertIn('- keep me', ag)
            self.assertIn('Universal Agent Rules V5', ag)
            self.assertNotIn('Universal Agent Rules V4', ag)

            st = json.loads((p / '.claude/settings.json').read_text(encoding='utf-8'))
            ss_cmds = [h['command'] for e in st['hooks']['SessionStart'] for h in e['hooks']]
            self.assertTrue(any('ua_claude_hook.py' in c and '$CLAUDE_PROJECT_DIR' not in c for c in ss_cmds))
            self.assertIn('echo user-hook', ss_cmds)

            ag_hooks = json.loads((p / '.agents/hooks.json').read_text(encoding='utf-8'))
            self.assertIn('custom-user-hook', ag_hooks)
            self.assertEqual(ag_hooks['universal-v4-index'], ua_install._antigravity_hooks_json(ua_install._py())['universal-v4-index'])

            self.assertIn('Keep manual goal', (p / '.agent/STATE.md').read_text(encoding='utf-8'))
            self.assertEqual(json.loads((p / '.agent/index/INDEX.json').read_text(encoding='utf-8'))['version'], 4)
            self.assertTrue((p / 'scripts/test_v5_1.py').is_file())


class ProjectIndexV51Tests(unittest.TestCase):
    def test_crlf_lf_parity_and_stat_cache(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            src = 'import os\n\nclass App:\n    def run(self):\n        return 1\n'
            (p / 'lf.py').write_bytes(src.encode('utf-8'))
            (p / 'crlf.py').write_bytes(src.replace('\n', '\r\n').encode('utf-8'))
            old_ts = time.time() - 10
            os.utime(p / 'lf.py', (old_ts, old_ts))
            os.utime(p / 'crlf.py', (old_ts, old_ts))

            run(IDX, p, 'sync')
            idx = json.loads((p / '.agent/index/INDEX.json').read_text(encoding='utf-8'))['files']
            self.assertEqual(idx['lf.py']['symbol_lines'], idx['crlf.py']['symbol_lines'])
            self.assertEqual(idx['lf.py']['imports'], idx['crlf.py']['imports'])

            # Stat-cache skips read_bytes for files older than 2s with matching size+mtime_ns.
            with mock.patch.object(Path, 'read_bytes', side_effect=AssertionError('stat cache missed')):
                fresh = project_index.scan(p, 'filesystem', idx, verify_hash=False)
                self.assertEqual(fresh['lf.py']['sha256'], idx['lf.py']['sha256'])

                # verify_hash=True bypasses stat cache and reads from disk.
                with self.assertRaises(AssertionError):
                    project_index.scan(p, 'filesystem', idx, verify_hash=True)

    def test_lock_retries_until_released(self):
        with tempfile.TemporaryDirectory() as t:
            folder = Path(t)
            entered = threading.Event()
            done = []

            def holder():
                with project_index.lock(folder, timeout=2.0):
                    entered.set()
                    time.sleep(0.2)

            th = threading.Thread(target=holder)
            th.start()
            entered.wait(timeout=2.0)
            with project_index.lock(folder, timeout=2.0):
                done.append('acquired')
            th.join()
            self.assertEqual(done, ['acquired'])


class SymbolV51Tests(unittest.TestCase):
    def names(self, ext, src):
        return [n for n, _ in ua_symbols.extract(ext, src)]

    def test_multiline_comments_and_strings_masked(self):
        py_src = (
            'def real_one():\n'
            '    doc = """\n'
            'def fake_inside_string():\n'
            '    pass\n'
            '"""\n'
            '    return doc\n\n'
            'def real_two():\n'
            '    return 2\n'
        )
        self.assertEqual(self.names('.py', py_src), ['real_one', 'real_two'])

        js_src = (
            '/*\n'
            'class FakeComment {\n'
            '  fakeMethod() {}\n'
            '}\n'
            '*/\n'
            'export class Real {\n'
            '  render() {\n'
            '    const tpl = `\n'
            '      } fake brace inside template {\n'
            '    `;\n'
            '    return tpl;\n'
            '  }\n'
            '  after() { return 1; }\n'
            '}\n'
        )
        self.assertEqual(self.names('.ts', js_src), ['Real', 'Real.render', 'Real.after'])
        lines = js_src.split('\n')
        render_ln = dict(ua_symbols.extract('.ts', js_src))['Real.render']
        start, end = ua_symbols.body_range('.ts', lines, render_ln - 1)
        self.assertEqual(lines[end].strip(), '}')
        self.assertLess(end, len(lines) - 2)

    def test_js_multiline_method_and_arrow_field(self):
        ts = (
            'export class Api {\n'
            '  async fetchMany(\n'
            '    ids: string[],\n'
            '  ): Promise<void> {\n'
            '    if (ids.length) { doWork(); }\n'
            '  }\n'
            '  onDone = async (ok: boolean) => {\n'
            '    return ok;\n'
            '  }\n'
            '}\n'
        )
        self.assertEqual(self.names('.ts', ts), ['Api', 'Api.fetchMany', 'Api.onDone'])

    def test_java_nomod_cpp_nested_and_ruby_end(self):
        java = (
            'interface Repo {\n'
            '  User find(int id);\n'
            '  default void ping() {\n'
            '    helperCall();\n'
            '  }\n'
            '}\n'
        )
        self.assertEqual(self.names('.java', java), ['Repo', 'Repo.find', 'Repo.ping'])

        cpp = (
            'namespace math {\n'
            '  class Calc {\n'
            '    int add(int a, int b) {\n'
            '      return a + b;\n'
            '    }\n'
            '  };\n'
            '}\n'
        )
        self.assertEqual(self.names('.cpp', cpp), ['math', 'math.Calc', 'math.Calc.add'])

        rb = (
            'class Worker\n'
            '  def perform(x)\n'
            '    if x > 0\n'
            '      return x\n'
            '    end\n'
            '  end\n'
            '  def other\n'
            '    1\n'
            '  end\n'
            'end\n'
        )
        self.assertEqual(self.names('.rb', rb), ['Worker', 'Worker.perform', 'Worker.other'])
        lines = rb.split('\n')
        start, end = ua_symbols.body_range('.rb', lines, 1)
        self.assertEqual((start, end), (1, 5))


class QuietRunV51Tests(unittest.TestCase):
    def test_pytest_summary_collision_free_and_log_rotation(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            pytest_script = (
                "print('platform win32 -- Python 3.12.0, pytest-8.0.0');\n"
                "print('rootdir: /tmp/app');\n"
                "print('collecting ... collected 12 items');\n"
                "print('12 passed in 0.42s')\n"
            )
            for i in range(5):
                out = run(
                    QUIET, p, '--label', 'pytest', '--keep-logs', '3', '--',
                    sys.executable, '-c', pytest_script,
                ).stdout
                self.assertIn('[PASS] pytest', out)
                self.assertIn('12 passed in 0.42s', out)
            logs = [f.name for f in (p / '.agent/logs').glob('*.log') if f.name != 'last.log']
            self.assertEqual(len(logs), 3)
            self.assertTrue((p / '.agent/logs/last.log').is_file())


class MetricsAndGuardV51Tests(unittest.TestCase):
    def test_read_guard_metric_and_reports(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            big = p / 'big.py'
            big.write_text('x' * 55_000, encoding='utf-8')
            ev = json.dumps({'tool_name': 'Read', 'tool_input': {'file_path': str(big)}})
            run(HOOK, p, 'read-guard', stdin=ev, code=2)
            mfile = p / '.agent/metrics.jsonl'
            self.assertTrue(mfile.is_file())
            self.assertIn('"kind":"guard"', mfile.read_text(encoding='utf-8'))

            md = run(METRICS, p, '--format', 'markdown', '--usd-per-mtok-input', '3', '--since', '1d').stdout
            self.assertIn('read-guard', md)
            self.assertIn('Counterfactual Multi-Turn Impact', md)

            js = json.loads(run(METRICS, p, '--format', 'json').stdout)
            self.assertEqual(js['mechanisms']['read_guard']['calls'], 1)
            self.assertGreater(js['totals']['saved_bytes'], 50_000)
            self.assertEqual(len(js['counterfactual_multi_turn']['scenarios']), 3)


class MeasureV51Tests(unittest.TestCase):
    def test_microbench_readonly_and_sample_cmd(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            body = '\n'.join(f'    x_{i} = {i}' for i in range(320))
            (p / 'large.py').write_text(f'class Big:\n  def m1(self):\n{body}\n  def m2(self):\n    return 2\n', encoding='utf-8')
            mb = json.loads(
                run(AB, p, 'microbench', '--root', str(p), '--sample-cmd', f'{sys.executable} -c "print(\'All tests passed!\')"', '--format', 'json').stdout
            )
            self.assertEqual(mb['files_gt_300_lines'], 1)
            self.assertGreater(mb['gt_300_show']['reduction_pct'], 50.0)
            self.assertGreater(mb['gt_300_show']['without_ua_multiplier'], 2.0)
            self.assertEqual(mb['sample_cmd']['exit_code'], 0)
            self.assertFalse((p / '.agent').exists())

            md = run(AB, p, 'microbench', '--root', str(p), '--format', 'markdown').stdout
            self.assertIn('Without UA Multiplier', md)

    def test_codex_gemini_parsing_and_compare_loss_and_ci(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            codex_log = p / 'codex.jsonl'
            codex_log.write_text('\n'.join([
                json.dumps({'type': 'item.completed', 'item': {'type': 'command_execution', 'command': 'python scripts/project_index.py query x', 'aggregated_output': 'a.py'}}),
                json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 1000, 'cached_input_tokens': 600, 'output_tokens': 100}}),
            ]), encoding='utf-8')
            tr_c = ab_measure.parse_transcript(codex_log)
            self.assertEqual((tr_c['in'], tr_c['cr'], tr_c['out'], tr_c['ua_cmds']), (400, 600, 100, 1))

            gem_log = p / 'gemini.json'
            gem_log.write_text(json.dumps({
                'messages': [
                    {'tokens': {'input': 500, 'cached': 200, 'output': 50},
                     'toolCalls': [{'name': 'read_file', 'args': {'file_path': 'x.py'}, 'result': 'ok'}]}
                ]
            }), encoding='utf-8')
            tr_g = ab_measure.parse_transcript(gem_log)
            self.assertEqual((tr_g['in'], tr_g['cr'], tr_g['out'], tr_g['reads_whole']), (300, 200, 50, 1))

            runs_file = p / 'ab_runs.jsonl'
            rows = []
            for i, (on_in, off_in) in enumerate(((1000, 2000), (1100, 2100), (950, 1950), (1050, 2200), (1000, 2050))):
                rows.append({'label': 'ON', 'run': i, 'in': on_in, 'out': 100, 'cr': 0, 'cw': 0, 'turns': 5, 'secs': 10, 'cost_usd': 0.50, 'gate_pass': True})
                rows.append({'label': 'OFF', 'run': i, 'in': off_in, 'out': 100, 'cr': 0, 'cw': 0, 'turns': 7, 'secs': 15, 'cost_usd': 1.00, 'gate_pass': True})
            runs_file.write_text('\n'.join(json.dumps(r) for r in rows), encoding='utf-8')
            cmp_js = json.loads(run(AB, p, 'compare', str(runs_file), '--format', 'json').stdout)
            self.assertGreater(cmp_js['comparison']['saving_pct_off_to_on'], 30.0)
            self.assertGreater(cmp_js['comparison']['loss_pct_without_ua'], 50.0)
            self.assertIsNotNone(cmp_js['comparison']['ci_95_pct'])
            cmp_md = run(AB, p, 'compare', str(runs_file), '--format', 'markdown').stdout
            self.assertIn('Loss without UA', cmp_md)


if __name__ == '__main__':
    unittest.main()
