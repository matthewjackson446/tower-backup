import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import management
from app import BackupService


class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        self.config = {'jobs': [{'id': 'ssh', 'source': str(self.source)}], 'time': '02:00',
                       'timezone': 'Europe/London', 'retention': ['0:365', '7:30', '1:7']}
        (self.root / 'config.json').write_text(json.dumps(self.config))
        (self.root / 'credentials.json').write_text('{}')
        meta = self.root / 'repos/ssh/.duplicacy'
        meta.mkdir(parents=True)
        (meta / 'preferences').write_text(json.dumps([{'id':'ssh', 'name':'onedrive', 'repository':str(self.source), 'storage':'one://existing'}]))
        self.service = BackupService(self.root, 'unused', self.root / 'credentials.json', self.root / 'restores')

    def test_save_persists_and_preserves_previous_config(self):
        proposed = copy.deepcopy(self.config)
        proposed.update(time='03:15', threads=8, cleanup_enabled=False)
        self.service.update_config(proposed, management.version(self.config))
        saved = json.loads((self.root / 'config.json').read_text())
        self.assertEqual(saved['time'], '03:15')
        self.assertFalse(saved['cleanup_enabled'])
        self.assertEqual(json.loads((self.root / 'config.previous.json').read_text()), self.config)
        restarted = BackupService(self.root, 'unused', self.root / 'credentials.json', self.root / 'restores')
        self.assertEqual(restarted.config, saved)
        self.assertIn('last_scheduled_date', restarted.state)

    def test_stale_and_busy_edits_do_not_change_files(self):
        with self.assertRaisesRegex(ValueError, 'another window'):
            self.service.update_config(self.config, 'old-version')
        self.service.lock.acquire()
        try:
            with self.assertRaisesRegex(RuntimeError, 'current operation'):
                self.service.update_config(self.config, management.version(self.config))
        finally: self.service.lock.release()
        self.assertEqual(json.loads((self.root / 'config.json').read_text()), self.config)

    def test_invalid_time_zone_threads_and_retention_rejected(self):
        for field, value in [('time', '25:00'), ('timezone', '../invalid'), ('threads', True),
                             ('threads', 0), ('retention', ['0:7','7:30','1:365']),
                             ('retention', ['0:0','7:30','1:7'])]:
            proposed = dict(self.config, **{field:value})
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                management.validate(proposed, self.config)

    def test_existing_source_and_history_cannot_be_removed(self):
        proposed = copy.deepcopy(self.config)
        proposed['jobs'][0]['source'] = '/etc'
        with self.assertRaisesRegex(ValueError, 'new job'): management.validate(proposed, self.config)
        proposed['jobs'] = []
        with self.assertRaises(ValueError): management.validate(proposed, self.config)

    def test_new_job_stays_in_allowed_source_and_has_unique_identity(self):
        sub = self.source / 'documents'; sub.mkdir()
        proposed = copy.deepcopy(self.config)
        proposed['jobs'].append({'id':'personal-docs','name':'Documents','source':str(sub), 'excludes':['cache/','*.tmp']})
        saved = management.validate(proposed, self.config, [str(self.source)])
        self.service.config = saved
        with patch.object(management, 'source_path', return_value=str(sub)):
            self.service.prepare_repo(saved['jobs'][1])
        meta = self.root / 'repos/personal-docs/.duplicacy'
        pref = json.loads((meta / 'preferences').read_text())[0]
        self.assertEqual(pref['id'], 'personal-docs')
        self.assertEqual(pref['repository'], str(sub))
        self.assertEqual(pref['storage'], 'one://existing')
        self.assertEqual((meta / 'filters').read_text(), '-cache/\n-*.tmp\n')
        proposed['jobs'][1]['source'] = str(self.root)
        with self.assertRaises(ValueError): management.validate(proposed, self.config, [str(self.source)])

    def test_filter_injection_and_parent_paths_rejected(self):
        for value in ['cache/\n+*', '@secrets', '../secret', '/absolute', '-*', 'a\x00b']:
            proposed = copy.deepcopy(self.config)
            proposed['jobs'][0]['excludes'] = [value]
            with self.subTest(value=value), self.assertRaises(ValueError): management.validate(proposed, self.config)

    def test_paused_jobs_are_skipped_and_cleanup_can_be_disabled(self):
        self.service.config['jobs'].append({'id':'paused','source':str(self.source),'enabled':False})
        self.service.config['cleanup_enabled'] = False
        self.service.state['restore_verified'] = True
        self.service.backup = Mock(); self.service.check = Mock(); self.service.run_cli = Mock()
        self.service.nightly()
        self.service.backup.assert_called_once_with('ssh')
        self.service.check.assert_called_once()
        self.service.run_cli.assert_not_called()

    def test_stop_after_step_skips_remaining_jobs_and_cleanup(self):
        self.service.state['active'] = {'label':'Backup ssh'}
        self.service.backup = Mock(side_effect=lambda jid:self.service.request_stop())
        self.service.check = Mock(side_effect=lambda:self.service.run_cli(self.root, [], 'Check'))
        with self.assertRaisesRegex(RuntimeError, 'Stopped'): self.service.nightly()
        self.assertNotIn('last_nightly_success', self.service.state)

    def test_all_paused_does_not_report_success(self):
        self.service.config['jobs'][0]['enabled'] = False
        self.service.state['schedule_enabled'] = True
        self.assertIsNone(self.service.snapshot()['next_run'])
        with self.assertRaisesRegex(ValueError, 'Enable'): self.service.nightly()
        self.service.state['restore_verified'] = True
        with self.assertRaises(ValueError): self.service.set_schedule(True)

    def test_browsing_rejects_outside_paths(self):
        with self.assertRaises((ValueError, OSError)): self.service.browse(str(self.root))

if __name__ == '__main__': unittest.main()
