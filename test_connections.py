import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import connections
import management
from app import BackupService

class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        config={'jobs':[{'id':'ssh','source':str(self.root)}],'time':'02:00','timezone':'UTC','retention':['0:365','7:30','1:7']}
        (self.root/'config.json').write_text(json.dumps(config))
        (self.root/'credentials.json').write_text(json.dumps({'DUPLICACY_PASSWORD':'original-password'}))
        self.service=BackupService(self.root,'unused',self.root/'credentials.json',self.root/'restores')
        self.data={'action':'add','provider':'b2','name':'Second copy','url':'b2://my-bucket/tower',
                   'mode':'existing','password':'test-encryption-secret','B2_ID':'test-key-id','B2_KEY':'test-access-secret'}

    def test_connect_existing_never_initializes_or_returns_secrets(self):
        self.service.run_cli=Mock(return_value='log')
        thread=self.service.start_connection(self.data);thread.join(3)
        storage=next(k for k in self.service.connections if k!='onedrive')
        self.assertEqual(self.service.connections[storage]['status'],'ready')
        self.assertEqual(self.service.run_cli.call_args.args[1],['list','-storage',storage,'-all'])
        response=json.dumps(self.service.snapshot())
        for value in ['test-encryption-secret','test-key-id','test-access-secret']:
            self.assertNotIn(value,response)
        restarted=BackupService(self.root,'unused',self.root/'credentials.json',self.root/'restores')
        self.assertEqual(restarted.connection_credentials(storage)['DUPLICACY_B2_KEY'],'test-access-secret')

    def test_failed_rotation_keeps_working_credentials(self):
        self.service.run_cli=Mock(side_effect=RuntimeError('provider rejected key'))
        self.service.connections['onedrive']['provider']='b2'
        previous={'DUPLICACY_PASSWORD':'original-password','DUPLICACY_B2_ID':'old-id','DUPLICACY_B2_KEY':'old-secret'}
        connections.write_json(self.service.connection_secrets/'onedrive.json',previous)
        thread=self.service.start_connection({'action':'update','id':'onedrive','B2_KEY':'wrong-key'});thread.join(3)
        self.assertEqual(self.service.connection_credentials('onedrive'),previous)
        self.assertEqual(self.service.connections['onedrive']['status'],'ready')
        self.assertIn('failed',self.service.connections['onedrive']['error'])

    def test_initialize_needs_explicit_confirmation(self):
        data=dict(self.data,mode='initialize')
        with self.assertRaisesRegex(ValueError,'Confirm'): self.service.start_connection(data)
        self.assertFalse(self.service.lock.locked())
        self.assertEqual(len(self.service.connections),1)

    def test_provider_urls_reject_credentials_local_paths_and_queries(self):
        for url in ['/etc','file:///state','b2://bucket/path?secret=oops','b2://user:pass@host','b2://bucket/../other']:
            with self.subTest(url=url),self.assertRaises(ValueError): connections.validate_profile(dict(self.data,url=url))

    def test_new_destination_is_immutable_and_requires_ready_connection(self):
        config=copy.deepcopy(self.service.config)
        config['jobs'][0]['storage']='unknown'
        with self.assertRaisesRegex(ValueError,'destination'): management.validate(config,self.service.config)

    def test_token_files_stay_in_secret_directory(self):
        values=self.service.make_credentials({'password':'test-password','token':json.dumps({'refresh_token':'private-token'})},'one')
        path=Path(values['DUPLICACY_ONE_TOKEN'])
        self.assertTrue(path.is_relative_to(self.service.connection_secrets))
        self.assertNotIn('private-token',json.dumps(self.service.snapshot()))

    def test_connection_test_is_serialized_with_backups(self):
        self.service.lock.acquire()
        try:
            with self.assertRaisesRegex(RuntimeError,'current operation'): self.service.start_connection(self.data)
        finally:self.service.lock.release()

    def test_unverified_second_storage_never_pruned(self):
        self.service.config['jobs'].append({'id':'newjob','source':str(self.root),'storage':'dest123'})
        self.service.connections['dest123']={'name':'Second copy','status':'ready'}
        self.service.state['restore_verified']=True
        self.service.backup=Mock();self.service.check=Mock();self.service.run_cli=Mock()
        self.service.nightly()
        calls=self.service.run_cli.call_args_list
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0].args[1][2],'onedrive')

    def test_secret_redaction_for_each_provider(self):
        text=self.service.redact('key=test-access-secret password=test-encryption-secret',
            {'DUPLICACY_B2_KEY':'test-access-secret','DUPLICACY_PASSWORD':'test-encryption-secret'})
        self.assertNotIn('test-access-secret',text);self.assertNotIn('test-encryption-secret',text)

    def test_new_destination_cleanup_only_targets_owned_snapshot_ids(self):
        self.service.config['jobs'].append({'id':'personal-copy','source':str(self.root),'storage':'dest123'})
        self.service.connections['dest123']={'name':'Second','status':'ready','restore_verified_at':'verified'}
        self.service.backup=Mock();self.service.check=Mock();self.service.run_cli=Mock()
        self.service.nightly()
        args=self.service.run_cli.call_args.args[1]
        self.assertIn('-id',args);self.assertIn('personal-copy',args);self.assertNotIn('-a',args)

if __name__=='__main__':unittest.main()
