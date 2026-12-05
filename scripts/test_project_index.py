import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).with_name('project_index.py').resolve()
HOOK = Path(__file__).with_name('index_hook.py').resolve()
QUIET = Path(__file__).with_name('quiet_run.py').resolve()
METRICS = Path(__file__).with_name('metrics_report.py').resolve()

sys.path.insert(0, str(SCRIPT.parent))
import project_index  # noqa: E402


class IndexTests(unittest.TestCase):
    def _run(self, script, cwd, *args, code=0):
        r = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
        )
        self.assertEqual(r.returncode, code, r.stderr + r.stdout)
        return r.stdout

    def _run_idx(self, cwd, *args, code=0):
        return self._run(SCRIPT, cwd, *args, code=code)

    def test_git_lifecycle(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            subprocess.run(['git', 'init', '-q'], cwd=p, check=True)
            (p / '.gitignore').write_text('ignored.py\n.agent/\n', encoding='utf-8')
            (p / 'ignored.py').write_text('def ignored(): pass\n', encoding='utf-8')
            (p / '.env').write_text('SECRET=example\n', encoding='utf-8')
            (p / 'app.py').write_text('# comment\n\ndef auth(): pass\n', encoding='utf-8')

            out = self._run_idx(p, 'sync')
            self.assertIn('(git)', out)
            index = p / '.agent/index/INDEX.json'
            data = json.loads(index.read_text(encoding='utf-8'))
            self.assertEqual(data['mode'], 'git')
            self.assertEqual(data['version'], 4)
            stamp = index.stat().st_mtime_ns
            q_out = self._run_idx(p, 'query', 'auth')
            self.assertIn('auth:3', q_out)
            self.assertNotIn('ignored.py', data['files'])
            self.assertNotIn('.env', data['files'])

            self._run_idx(p, 'sync')
            self.assertEqual(index.stat().st_mtime_ns, stamp)
            self.assertIn('fresh (git)', self._run_idx(p, 'check'))

            (p / 'app.py').write_text('def changed(): pass\n', encoding='utf-8')
            self._run_idx(p, 'check', code=1)
            self._run_idx(p, 'sync')
            self.assertIn('changed:1', self._run_idx(p, 'query', 'changed'))

            (p / 'app.py').rename(p / 'new.py')
            self._run_idx(p, 'sync')
            files_map = json.loads(index.read_text(encoding='utf-8'))['files']
            self.assertNotIn('app.py', files_map)
            self.assertIn('new.py', self._run_idx(p, 'query', 'changed', '--limit', '1'))

            (p / 'new.py').unlink()
            self._run_idx(p, 'sync')
            self.assertNotIn('new.py', json.loads(index.read_text(encoding='utf-8'))['files'])
            self._run_idx(p, 'check')

            index.write_text('{"version":0,"files":{}}', encoding='utf-8')
            self._run_idx(p, 'rebuild')
            self._run_idx(p, 'check')

    def test_nongit_lifecycle_checkpoint_changed_summary(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            (p / '.gitignore').write_text('ignored.py\nignored_dir/\n.agent/\n', encoding='utf-8')
            (p / 'ignored.py').write_text('def ignored(): pass\n', encoding='utf-8')
            (p / 'ignored_dir').mkdir()
            (p / 'ignored_dir/skip.py').write_text('def skip(): pass\n', encoding='utf-8')
            (p / 'lib').mkdir()
            (p / 'lib/main.dart').write_text('void a() {}\n\nclass VaultCore {}\n', encoding='utf-8')

            out = self._run_idx(p, 'sync')
            self.assertIn('(filesystem)', out)
            self.assertFalse((p / '.git').exists())

            cp_out = self._run_idx(p, 'checkpoint')
            self.assertIn('Checkpoint saved (filesystem)', cp_out)

            # Mutate files without Git and verify changed + summary.
            (p / 'lib/extra.dart').write_text('class ExtraItem {}\n', encoding='utf-8')
            (p / 'lib/main.dart').write_text('class VaultUpdated {}\n', encoding='utf-8')
            chg = self._run_idx(p, 'changed')
            self.assertIn('+ lib/extra.dart', chg)
            self.assertIn('~ lib/main.dart', chg)
            self.assertIn('+1 ~1 -0', chg)

            sum_out = self._run_idx(p, 'summary')
            self.assertIn('Summary (filesystem):', sum_out)
            self.assertIn('Top dirs:', sum_out)

            index = p / '.agent/index/INDEX.json'
            data = json.loads(index.read_text(encoding='utf-8'))
            self.assertEqual(data['mode'], 'filesystem')
            self.assertIn('lib/main.dart', data['files'])
            self.assertNotIn('ignored.py', data['files'])
            self.assertNotIn('ignored_dir/skip.py', data['files'])

            self._run_idx(p, 'sync')
            self.assertIn('VaultUpdated:1', self._run_idx(p, 'query', 'VaultUpdated'))

            (p / 'lib/main.dart').unlink()
            self._run_idx(p, 'sync')
            self.assertNotIn('lib/main.dart', json.loads(index.read_text(encoding='utf-8'))['files'])
            self._run_idx(p, 'check')

            index.write_text('{"version":0,"files":{}}', encoding='utf-8')
            self._run_idx(p, 'rebuild')
            self._run_idx(p, 'check')

    def test_sensitive_exclusions_git_and_nongit(self):
        sensitive_files = {
            '.env': 'API_KEY=SENTINEL_SECRET_VALUE',
            'prod.env': 'TOKEN=SENTINEL_SECRET_VALUE',
            '.env.local': 'PASS=SENTINEL_SECRET_VALUE',
            'backup.vault': 'SENTINEL_SECRET_VALUE',
            'data.ownloq': 'SENTINEL_SECRET_VALUE',
            'app.db': 'SENTINEL_SECRET_VALUE',
            'users.sqlite': 'SENTINEL_SECRET_VALUE',
            'cert.pem': 'SENTINEL_SECRET_VALUE',
            'id_rsa': 'SENTINEL_SECRET_VALUE',
            'keystore.jks': 'SENTINEL_SECRET_VALUE',
            'service_account.json': '{"private_key":"SENTINEL_SECRET_VALUE"}',
            'my_secret.txt': 'SENTINEL_SECRET_VALUE',
            'passport.pdf': 'SENTINEL_SECRET_VALUE',
            'tax_return.docx': 'SENTINEL_SECRET_VALUE',
            'lib/model.g.dart': 'class GeneratedModel {}',
            'pubspec.lock': 'packages: {}',
            'secrets/key.txt': 'SENTINEL_SECRET_VALUE',
        }
        for use_git in (False, True):
            with self.subTest(use_git=use_git), tempfile.TemporaryDirectory() as t:
                p = Path(t)
                if use_git:
                    subprocess.run(['git', 'init', '-q'], cwd=p, check=True)
                (p / 'lib').mkdir()
                (p / 'secrets').mkdir()
                (p / 'lib/vault_domain.dart').write_text('class VaultDomain {}\n', encoding='utf-8')
                for rel, body in sensitive_files.items():
                    (p / rel).write_text(body, encoding='utf-8')

                self._run_idx(p, 'sync')
                idx_raw = (p / '.agent/index/INDEX.json').read_text(encoding='utf-8')
                map_raw = (p / '.agent/index/PROJECT_MAP.md').read_text(encoding='utf-8')
                dep_raw = (p / '.agent/index/DEPENDENCIES.json').read_text(encoding='utf-8')
                indexed = set(json.loads(idx_raw)['files'].keys())

                self.assertEqual(indexed, {'lib/vault_domain.dart'})
                for rel in sensitive_files:
                    self.assertNotIn(rel, indexed)
                    self.assertNotIn(rel, map_raw)
                    self.assertNotIn(rel, dep_raw)
                self.assertNotIn('SENTINEL_SECRET_VALUE', idx_raw)

    def test_symlink_and_traversal_blocked(self):
        self.assertFalse(project_index.eligible(Path('../outside.py')))
        self.assertFalse(project_index.eligible(Path('a/../b.py')))
        self.assertFalse(project_index.eligible(Path('/abs/path.py')))

        with tempfile.TemporaryDirectory() as outer, tempfile.TemporaryDirectory() as ws:
            ext_file = Path(outer) / 'outside.py'
            ext_file.write_text('def secret_outside(): pass\n', encoding='utf-8')
            p = Path(ws).resolve()
            (p / 'inside.py').write_text('def inside(): pass\n', encoding='utf-8')

            orig_is_symlink = Path.is_symlink

            def fake_is_symlink(self_path):
                if self_path.name == 'linked.py':
                    return True
                return orig_is_symlink(self_path)

            (p / 'linked.py').write_text('def linked(): pass\n', encoding='utf-8')
            with mock.patch.object(Path, 'is_symlink', fake_is_symlink):
                found = dict(project_index.files_fs(p))
            self.assertIn('inside.py', found)
            self.assertNotIn('linked.py', found)

            real_link = p / 'real_ext_link.py'
            try:
                os.symlink(ext_file, real_link)
            except (OSError, NotImplementedError):
                pass
            else:
                found_real = dict(project_index.files_fs(p))
                self.assertNotIn('real_ext_link.py', found_real)

    def test_index_hook_writes_status_and_syncs(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            (p / 'app.py').write_text('def first_fn(): pass\n', encoding='utf-8')

            r1 = subprocess.run(
                [sys.executable, str(HOOK)],
                input=json.dumps({'hookEventName': 'SessionStart', 'cwd': str(p)}),
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(json.loads(r1.stdout), {'injectSteps': []})
            self.assertIn('fresh (filesystem)', self._run_idx(p, 'check'))
            status_file = p / '.agent/index/last_hook.status'
            self.assertTrue(status_file.is_file())
            self.assertIn('event=SessionStart rc=0', status_file.read_text(encoding='utf-8'))

            (p / 'app.py').write_text('def second_fn(): pass\n', encoding='utf-8')
            self._run_idx(p, 'check', code=1)

            r2 = subprocess.run(
                [sys.executable, str(HOOK)],
                input=json.dumps({
                    'hookEventName': 'Stop',
                    'cwd': str(p),
                    'terminationReason': 'NO_TOOL_CALL',
                    'continuationActive': False,
                }),
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(json.loads(r2.stdout), {})
            self.assertIn('fresh (filesystem)', self._run_idx(p, 'check'))
            self.assertIn('second_fn:1', self._run_idx(p, 'query', 'second_fn'))
            self.assertIn('event=Stop rc=0', status_file.read_text(encoding='utf-8'))

    def test_quiet_run_and_metrics_report(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            # 1) Passing noisy command should be heavily trimmed and saved to .agent/logs/.
            noisy_script = (
                "print('Resolving dependencies...');"
                "print('00:01 +1: test alpha\\n' * 80);"
                "print('All tests passed!')"
            )
            pass_out = self._run(
                QUIET,
                p,
                '--label',
                'noisy-pass',
                '--',
                sys.executable,
                '-c',
                noisy_script,
                code=0,
            )
            self.assertIn('[PASS] noisy-pass', pass_out)
            self.assertIn('All tests passed!', pass_out)
            self.assertLess(len(pass_out), 400)
            self.assertTrue((p / '.agent/logs/last.log').is_file())

            # 2) Failing command must preserve exit code and failure detail.
            fail_script = (
                "print('ok line\\n' * 30);"
                "print('FAIL: assertion expected true in auth_test.dart:42');"
                "import sys; sys.exit(3)"
            )
            fail_out = self._run(
                QUIET,
                p,
                '--label',
                'broken-test',
                '--',
                sys.executable,
                '-c',
                fail_script,
                code=3,
            )
            self.assertIn('[FAIL exit=3] broken-test', fail_out)
            self.assertIn('auth_test.dart:42', fail_out)

            # 3) metrics_report summarizes commands and supports --reset.
            rep = self._run(METRICS, p)
            self.assertIn('quiet_run commands: 2 (1 pass, 1 fail)', rep)
            self.assertIn('est. tokens saved', rep)

            self._run(METRICS, p, '--reset')
            self.assertFalse((p / '.agent/metrics.jsonl').exists())


if __name__ == '__main__':
    unittest.main()
