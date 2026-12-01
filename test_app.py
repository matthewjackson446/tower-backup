import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError

spec = importlib.util.spec_from_file_location('backup_app', Path(__file__).with_name('app.py'))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        original_source_path = app.management.source_path
        source_patch = patch.object(app.management, 'source_path', side_effect=lambda value: original_source_path(value, [str(self.source)]))
        source_patch.start()
        self.addCleanup(source_patch.stop)
        (self.root / 'config.json').write_text(json.dumps({
            'jobs': [{'id': 'ssh', 'source': str(self.source)}, {'id': 'files', 'source': str(self.source)}],
            'time': '02:00', 'timezone': 'Europe/London', 'retention': ['0:365', '7:30', '1:7']}))
        (self.root / 'credentials.json').write_text(json.dumps({'DUPLICACY_PASSWORD': 'test-password'}))
        for job in ('ssh', 'files'):
            meta = self.root / 'repos' / job / '.duplicacy'
            meta.mkdir(parents=True)
            (meta / 'preferences').write_text(json.dumps([{'repository': str(self.source), 'no_restore': True}]))
        self.service = app.BackupService(self.root, 'unused-cli', self.root / 'credentials.json', self.root / 'restores')

    def test_failure_attempts_other_jobs_and_never_prunes(self):
        self.service.backup = Mock(side_effect=[RuntimeError('offline'), None])
        self.service.check = Mock()
        self.service.run_cli = Mock()
        self.service.state['restore_verified'] = True
        with self.assertRaisesRegex(RuntimeError, 'Cleanup skipped'):
            self.service.nightly()
        self.assertEqual(self.service.backup.call_count, 2)
        self.service.check.assert_not_called()
        self.service.run_cli.assert_not_called()

    def test_check_failure_never_prunes(self):
        self.service.backup = Mock()
        self.service.check = Mock(side_effect=RuntimeError('missing chunk'))
        self.service.run_cli = Mock()
        self.service.state['restore_verified'] = True
        with self.assertRaises(RuntimeError): self.service.nightly()
        self.service.run_cli.assert_not_called()

    def test_prune_requires_verified_restore(self):
        self.service.backup = Mock()
        self.service.check = Mock()
        self.service.run_cli = Mock()
        self.service.nightly()
        self.service.run_cli.assert_not_called()
        self.service.state['restore_verified'] = True
        self.service.nightly()
        args = self.service.run_cli.call_args.args[1]
        self.assertEqual(args, ['prune', '-storage', 'onedrive', '-id', 'files', '-keep', '0:365', '-keep', '7:30', '-keep', '1:7'])
        self.assertEqual(self.service.run_cli.call_count, 2)

    def test_zero_exit_without_completion_does_not_mark_success(self):
        (self.root / 'logs' / 'incomplete.log').write_text('No completion record')
        self.service.run_cli = Mock(return_value='incomplete.log')
        with self.assertRaisesRegex(RuntimeError, 'completion record'): self.service.backup('ssh')
        self.assertEqual(self.service.state['jobs']['ssh']['status'], 'failed')
        self.assertIsNone(self.service.state['jobs']['ssh']['last_success'])

    def test_overlapping_operations_rejected(self):
        entered, release = threading.Event(), threading.Event()
        def blocking():
            entered.set()
            release.wait(3)
        self.service.nightly = blocking
        thread = self.service.start('nightly')
        self.assertTrue(entered.wait(1))
        try:
            with self.assertRaisesRegex(RuntimeError, 'Another'): self.service.start('check')
        finally:
            release.set()
            thread.join(3)
        self.assertFalse(self.service.lock.locked())

    def test_restore_rejects_traversal_wildcards_and_options(self):
        self.service.run_cli = Mock()
        for path in ('../secret', '/etc/passwd', 'folder/../../secret', '*', '-overwrite', 'a;touch file', 'folder/[abc]'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.service.restore('ssh', 1, path)
        self.service.run_cli.assert_not_called()

    def test_restore_is_separate_and_does_not_modify_source(self):
        original = self.source / 'sample.txt'
        original.write_text('original')
        def restore(cwd, args, *unused, **kwargs):
            (cwd / 'sample.txt').write_text('restored')
        self.service.run_cli = Mock(side_effect=restore)
        restored = self.service.restore('ssh', 29, 'sample.txt')
        self.assertEqual(original.read_text(), 'original')
        self.assertTrue(restored.is_relative_to(self.root / 'restores'))
        prefs = json.loads((restored.parent / '.duplicacy/preferences').read_text())[0]
        self.assertFalse(prefs['no_restore'])
        self.assertTrue(prefs['no_backup'])

    def test_checksum_mismatch_does_not_verify(self):
        (self.source / 'sample.txt').write_text('original')
        wrong = self.root / 'wrong.txt'
        wrong.write_text('wrong')
        self.service.state['jobs']['ssh']['revision'] = 30
        self.service.restore = Mock(return_value=wrong)
        with self.assertRaisesRegex(RuntimeError, 'checksum'): self.service.verify_restore()
        self.assertFalse(self.service.state['restore_verified'])

    def test_schedule_cannot_start_without_verified_restore(self):
        with self.assertRaises(ValueError): self.service.set_schedule(True)
        self.assertFalse(self.service.state['schedule_enabled'])

    def test_restart_surfaces_interrupted_operation(self):
        self.service.state['active'] = {'label': 'Backup ssh'}
        self.service.state['jobs']['ssh']['status'] = 'running'
        self.service.save()
        restarted = app.BackupService(self.root, 'unused', self.root / 'credentials.json', self.root / 'restores')
        self.assertIsNone(restarted.state['active'])
        self.assertEqual(restarted.state['jobs']['ssh']['status'], 'interrupted')
        self.assertIn('interrupted', restarted.state['last_error'])

    def test_named_storage_credentials_are_passed_without_shell_or_arguments(self):
        process = Mock()
        process.stdout = Mock()
        process.stdout.__iter__ = Mock(return_value=iter(['INFO done\n']))
        process.wait.return_value = 0
        process.poll.return_value = 0
        with patch.object(app.subprocess, 'Popen', return_value=process) as launch:
            self.service.run_cli(self.root, ['list', '-storage', 'onedrive'], 'Test')
        args, kwargs = launch.call_args
        self.assertEqual(kwargs['env']['DUPLICACY_ONEDRIVE_PASSWORD'], 'test-password')
        self.assertNotIn('test-password', args[0])
        self.assertIn('-background', args[0])
        self.assertNotIn('shell', kwargs)

    def test_progress_uses_real_cli_estimates(self):
        name = 'progress.log'
        (self.root / 'logs' / name).write_text('2026-11-23 15:14:00.000 INFO UPLOAD_PROGRESS Skipped chunk 318 size 1576825, 14.84MB/s 00:45:37 9.4%\n')
        value = app.read_progress(self.root, {'label': 'Backup backups', 'started': app.utcnow(), 'log': name})
        self.assertEqual(value['percent'], 9.4)
        self.assertEqual(value['rate'], '14.84MB/s')
        self.assertEqual(value['remaining_seconds'], 2737)

    def test_scan_and_check_do_not_invent_percentages(self):
        (self.root / 'logs' / 'scan.log').write_text('INFO BACKUP_INDEXING Indexing folder\n')
        value = app.read_progress(self.root, {'label': 'Backup ssh', 'started': app.utcnow(), 'log': 'scan.log'})
        self.assertEqual(value['phase'], 'Scanning files')
        self.assertIsNone(value['percent'])
        self.assertIsNone(value['remaining_seconds'])
        check = app.read_progress(self.root, {'label': 'Check snapshots', 'started': app.utcnow()})
        self.assertEqual(check['phase'], 'Checking snapshots')
        self.assertIsNone(check['percent'])

    def test_retry_hides_outdated_rate_and_eta(self):
        (self.root / 'logs' / 'retry.log').write_text('INFO UPLOAD_PROGRESS Uploaded chunk 1 size 20, 6.00MB/s 01:00:00 20.0%\nINFO ONEDRIVE_RETRY Response code: 503; retry after 10000 milliseconds\n')
        value = app.read_progress(self.root, {'label': 'Backup ssh', 'started': app.utcnow(), 'log': 'retry.log'})
        self.assertEqual(value['percent'], 20)
        self.assertEqual(value['phase'], 'Waiting for OneDrive retry')
        self.assertIsNone(value['rate'])
        self.assertIsNone(value['remaining_seconds'])

    def test_stale_progress_does_not_claim_current_speed(self):
        path = self.root / 'logs' / 'stale.log'
        path.write_text('INFO UPLOAD_PROGRESS Uploaded chunk 1 size 20, 6.00MB/s 01:00:00 20.0%\n')
        old = app.time.time() - 120
        app.os.utime(path, (old, old))
        value = app.read_progress(self.root, {'label': 'Backup ssh', 'started': app.utcnow(), 'log': 'stale.log'})
        self.assertTrue(value['stale'])
        self.assertEqual(value['percent'], 20)
        self.assertIsNone(value['rate'])
        self.assertIsNone(value['remaining_seconds'])

    def test_malformed_progress_remains_indeterminate(self):
        (self.root / 'logs' / 'bad.log').write_text('INFO UPLOAD_PROGRESS strange output 900.0%\n')
        value = app.read_progress(self.root, {'label': 'Backup ssh', 'started': app.utcnow(), 'log': 'bad.log'})
        self.assertIsNone(value['percent'])
        self.assertIsNone(value['remaining_seconds'])

    def test_historical_estimate_uses_previous_successful_run(self):
        (self.root / 'logs' / 'old.log').write_text('2026-11-24 02:00:00.000 INFO STORAGE_SET Ready\n')
        history = [{'label': 'Check snapshots', 'code': 1, 'finished': '2026-11-24T03:00:00+00:00', 'log': 'missing.log'},
                   {'label': 'Check snapshots', 'code': 0, 'finished': '2026-11-24T02:10:00+00:00', 'log': 'old.log'}]
        self.assertEqual(app.previous_duration(self.root, history, 'Check snapshots'), 600)
        self.assertIsNone(app.previous_duration(self.root, history, 'Restore ssh'))

    def test_no_change_backup_records_zero_new_files(self):
        (self.root / 'logs' / 'unchanged.log').write_text('INFO BACKUP_END Backup for folder at revision 32 completed\nINFO BACKUP_STATS Files: 3 total, 2K bytes; 0 new, 0 bytes\n')
        self.service.run_cli = Mock(return_value='unchanged.log')
        self.service.backup('ssh')
        self.assertEqual(self.service.state['jobs']['ssh']['new_files'], 0)
        self.assertEqual(self.service.state['jobs']['ssh']['status'], 'success')

    def test_secret_redaction(self):
        result = self.service.redact('test-password access_token=abc refresh_token=xyz')
        for secret in ('test-password', 'abc', 'xyz'): self.assertNotIn(secret, result)

    def test_http_rejects_csrf_and_log_traversal(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), app.make_handler(self.service))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = 'http://127.0.0.1:' + str(server.server_port)
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(base + '/api/run', data=b'{"action":"nightly"}', method='POST'))
            self.assertEqual(error.exception.code, 403)
            error.exception.close()
            with self.assertRaises(HTTPError) as error:
                urlopen(base + '/api/log?name=../credentials.json')
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(base + '/api/status', headers={'Host': 'attacker.example'}))
            self.assertEqual(error.exception.code, 403)
            error.exception.close()
            with urlopen(base + '/') as response:
                self.assertEqual(response.status, 200)
                self.assertIn(b'Tower', response.read())
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__': unittest.main()
