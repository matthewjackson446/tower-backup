import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from app import BackupService
import management
import runtime_config

class FirstRunTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.service = BackupService(self.root/'state', 'unused', self.root/'missing.json', self.root/'restores')

    def test_empty_install_is_persistent_and_has_no_assumed_storage(self):
        snapshot = self.service.snapshot()
        self.assertEqual(snapshot['config']['jobs'], [])
        self.assertEqual(snapshot['connections'], [])
        self.assertFalse(snapshot['schedule_enabled'])
        self.assertFalse(snapshot['config']['cleanup_enabled'])
        self.assertFalse(snapshot['can_enable_schedule'])
        self.assertFalse(snapshot['setup_complete'])
        restarted = BackupService(self.root/'state','unused',None,self.root/'restores')
        self.assertEqual(restarted.snapshot()['connections'], [])

    def test_settings_can_be_saved_before_first_job(self):
        config = copy.deepcopy(self.service.config); config['time']='04:15'
        self.service.update_config(config, management.version(self.service.config))
        self.assertEqual(self.service.config['time'],'04:15')

    def test_schedule_needs_a_job_and_verified_destination(self):
        with self.assertRaises(ValueError): self.service.set_schedule(True)
        self.service.config['jobs']=[{'id':'personal-documents','source':str(self.root),'storage':'dest123'}]
        self.service.connections['dest123']={'status':'ready'}
        with self.assertRaises(ValueError): self.service.set_schedule(True)
        self.service.connections['dest123']['restore_verified_at']='2026-01-01T00:00:00+00:00'
        self.service.set_schedule(True)
        self.assertTrue(self.service.snapshot()['can_enable_schedule'])
        self.assertTrue(self.service.state['schedule_enabled'])

    def test_every_enabled_destination_must_be_verified(self):
        self.service.config['jobs']=[{'id':'one','source':str(self.root),'storage':'dest1'},
                                     {'id':'two','source':str(self.root),'storage':'dest2'}]
        self.service.connections={'dest1':{'restore_verified_at':'verified'},'dest2':{}}
        with self.assertRaises(ValueError): self.service.set_schedule(True)
        self.service.config['jobs'][1]['enabled']=False
        self.service.set_schedule(True)

    def test_host_configuration_has_safe_defaults_and_no_wildcards(self):
        with patch.dict(os.environ, {'ALLOWED_HOSTS':'backup.example,192.0.2.10'}):
            self.assertIn('backup.example',runtime_config.allowed_hosts())
            self.assertIn('localhost',runtime_config.allowed_hosts())
        with patch.dict(os.environ, {'ALLOWED_HOSTS':'*'}),self.assertRaises(ValueError):runtime_config.allowed_hosts()

    def test_invalid_source_root_configuration_fails(self):
        for value in ['[]','["/"]','["relative"]','"/sources"']:
            with self.subTest(value=value),patch.dict(os.environ,{'SOURCE_ROOTS':value}),self.assertRaises(ValueError):
                runtime_config.source_roots()

    def test_no_sample_job_reports_actionable_error(self):
        with self.assertRaisesRegex(ValueError,'Complete a backup'):self.service.verify_restore()

if __name__=='__main__':unittest.main()
