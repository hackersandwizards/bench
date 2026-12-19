import json
import os
import shutil
import sqlite3
import subprocess as sp
import sys
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path


class BackupTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = root / 'home'
        self.home.mkdir()
        self.repo = root / 'checkout'
        tools = self.repo / 'linux/bin'
        tools.mkdir(parents=True)
        source = Path(__file__).parent
        self.script = tools / 'bench-backup'
        shutil.copyfile(source / 'bin/bench-backup', self.script)
        shutil.copyfile(source / 'system.py', tools.parent / 'system.py')
        self.config = self.repo / '.bench-linux'
        self.state = self.home / '.local/state/bench-backup/last-run.json'
        self.log = self.home / 'calls.jsonl'
        mock = tools / 'restic'
        mock.write_text(f'#!{sys.executable}\n' + '''
import json, os, sqlite3, sys
from pathlib import Path
args = sys.argv[1:]
assert os.environ['RESTIC_REPOSITORY'] == 'sftp:fixture:/backup'
assert os.environ['RESTIC_PASSWORD_FILE'] == str(Path.home() / 'password-file')
assert 'RESTIC_PASSWORD' not in os.environ
entry = {'args': args}
for arg in args:
    if arg == 'statev2.sqlite':
        dump = Path(arg).resolve()
        entry['dump'] = str(dump)
        entry['mode'] = dump.parent.stat().st_mode & 0o777
        entry['rows'] = sqlite3.connect(dump).execute('SELECT value FROM snapshot').fetchall()
with (Path.home() / 'calls.jsonl').open('a') as log:
    print(json.dumps(entry), file=log)
if os.getenv('FAIL_RESTIC') == args[0]:
    print('fixture-sensitive-output', file=sys.stderr)
    sys.exit(9)
''')
        mock.chmod(0o755)
        self.env = {**os.environ, 'HOME': str(self.home), 'PATH': f'{tools}:{os.environ["PATH"]}',
                    'RESTIC_PASSWORD': uuid.uuid4().hex, 'PYTHONDONTWRITEBYTECODE': '1'}

    def cli(self, *args, **env):
        return sp.run([sys.executable, self.script, *args], env={**self.env, **env},
                      text=True, capture_output=True, check=False)

    def configure(self):
        self.config.write_text(json.dumps({'backup': {
            'repo': 'sftp:fixture:/backup', 'password_file': '~/password-file',
            'excludes': ['custom-cache'],
        }}))
        (self.home / 'password-file').touch(mode=0o600)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_unset_status_check_and_dry_run(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('not configured', result.stdout)
        self.configure()
        self.assertIn('no runs', self.cli('status').stdout)
        self.assertEqual(self.cli('--dry-run').returncode, 0)
        self.assertFalse(self.log.exists())
        self.assertFalse(self.state.exists())
        self.assertEqual(self.cli('check').returncode, 0)
        self.assertEqual(self.calls(), [{'args': ['check', '--read-data-subset=5%']}])
        self.assertFalse(self.state.exists())

    def test_run_snapshots_committed_wal_and_cleans_up(self):
        self.configure()
        for path in ('.t3/userdata/attachments', '.t3/userdata/secrets', 'dev', 'opt',
                     '.claude', '.config/gws', '.mcp-auth', '.ssh', '.local/share/atuin'):
            (self.home / path).mkdir(parents=True)
        settings = self.home / '.t3/userdata/settings.json'
        settings.touch()
        secret = self.repo / 'secrets.zsh'
        secret.touch()
        db = settings.with_name('statev2.sqlite')
        with closing(sqlite3.connect(db)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            live.execute('CREATE TABLE snapshot(value)')
            live.commit()
            live.execute("INSERT INTO snapshot VALUES ('committed')")
            live.commit()
            live.execute("INSERT INTO snapshot VALUES ('uncommitted')")
            result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        backup, forget, check = self.calls()
        self.assertEqual(backup['rows'], [['committed']])
        self.assertEqual(backup['mode'], 0o700)
        args = backup['args']
        dump = Path(backup['dump'])
        self.assertNotEqual(dump, db)
        self.assertFalse(dump.parent.exists())
        self.assertEqual(set(args[args.index('--') + 1:]), {
            'statev2.sqlite', str(settings), str(secret), *(str(self.home / name) for name in (
                '.t3/userdata/attachments', '.t3/userdata/secrets', 'dev', 'opt',
                '.claude', '.config/gws', '.mcp-auth', '.ssh', '.local/share/atuin',
            )),
        })
        self.assertEqual({arg.removeprefix('--exclude=') for arg in args if arg.startswith('--exclude=')}, {
            *(str(self.home / folder / '**' / pattern) for folder in ('dev', 'opt') for pattern in (
                'node_modules', '.venv', 'target', 'dist', '.astro', '.next', '.terraform', '.gradle',
                '__pycache__', 'build', 'coverage', '.cache', '*.tmp',
            )),
            'custom-cache', '/srv/media', str(self.home / '.local/share/strata'),
        })
        self.assertEqual(forget['args'], ['forget', '--prune', '--keep-daily', '14', '--keep-weekly', '8',
                                          '--keep-monthly', '6', '--tag', 'bench-backup', '--group-by', 'host,tags'])
        self.assertEqual(check['args'], ['check', '--read-data-subset=5%'])
        state = json.loads(self.state.read_text())
        self.assertEqual(set(state), {'timestamp', 'status', 'exit_code', 'duration_s'})
        self.assertEqual((state['status'], state['exit_code']), ('ok', 0))
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        self.assertIn('ok', self.cli('status').stdout)

    def test_failure_is_sanitized_and_skips_retention(self):
        self.configure()
        db = self.home / '.t3/userdata/statev2.sqlite'
        db.parent.mkdir(parents=True)
        with closing(sqlite3.connect(db)) as live:
            live.execute('CREATE TABLE snapshot(value)')
        result = self.cli(FAIL_RESTIC='backup')
        self.assertEqual(result.returncode, 9)
        self.assertNotIn('fixture-sensitive-output', result.stdout + result.stderr)
        self.assertEqual([entry['args'][0] for entry in self.calls()], ['backup'])
        self.assertFalse(Path(self.calls()[0]['dump']).parent.exists())
        self.assertEqual(self.cli('status').returncode, 1)
        state = json.loads(self.state.read_text())
        self.assertEqual((state['status'], state['exit_code']), ('failed', 9))


if __name__ == '__main__':
    unittest.main()
