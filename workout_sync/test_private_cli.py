"""Run the private command entry points in child processes with no credentials."""
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PrivateCliTests(unittest.TestCase):
    def check_command(self, args, expected):
        result = subprocess.run(
            [sys.executable, '-B', *args], cwd=ROOT, env={},
            capture_output=True, timeout=15, check=False,
        )
        self.assertEqual(result.returncode, expected)
        self.assertFalse(result.stdout or result.stderr, 'unexpected public output')

    def test_configuration_failure(self):
        self.check_command(['readonly_diagnostic/runner.py'], 1)
        self.check_command(['-m', 'workout_sync.sync'], 1)

    def test_success_and_failure_are_silent(self):
        # Exercise the real CLI wrappers without connecting to either service.
        bootstrap = """
import os, runpy, sys
sys.path.insert(0, 'readonly_diagnostic')
import diagnostic
import readonly_diagnostic.diagnostic as package
os.environ.update(dict.fromkeys([
    'NOTION_TOKEN', 'NOTION_PAGE', 'NOTION_WORKOUT_DATABASE_ID',
    'NOTION_WORKOUT_PARENT_BLOCK_ID', 'KEEP_MOBILE', 'KEEP_PASSWORD',
], 'a' * 32))
def fake(*args, **kwargs):
    os.write(1, b'output')
    os.write(2, b'warning')
    if fail:
        raise RuntimeError('failure')
    if entry == 'sync':
        target = args[0].transport.__self__
        target.rows = {'sample'}
        target.logs = {'sample': {}}
        target.props = dict.fromkeys(
            ['年', '月', '周', '日', '全部', '运动类型'],
            {'relation': {'database_id': 'b' * 32}},
        )
    return {'status': 'complete', 'candidate_non_doubtful_count': 0}
diagnostic.diagnose = package.diagnose = fake
diagnostic.TLSJSONTransport = package.TLSJSONTransport = lambda db: None
if entry == 'sync':
    runpy.run_module('workout_sync.sync', run_name='__main__')
else:
    runpy.run_path('readonly_diagnostic/runner.py', run_name='__main__')
"""
        for entry in ('sync', 'diagnostic'):
            for fail in (False, True):
                with self.subTest(entry=entry, fail=fail):
                    setup = f'entry = {entry!r}\nfail = {fail!r}\n'
                    self.check_command(['-c', setup + bootstrap], int(fail))
