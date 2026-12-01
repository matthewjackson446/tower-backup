"""Offline integration test using installed CLI and temporary local encrypted storage.

Run in the application image with --network none. No production mounts required.
"""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
import connections
import management
from app import BackupService, sha256

with tempfile.TemporaryDirectory(prefix='tower-storage-test-') as temp:
    root=Path(temp)
    source=root/'source';source.mkdir();(source/'sample.txt').write_text('Tower Backup offline integration sample')
    state=root/'state'
    service=BackupService(state,'/usr/local/bin/duplicacy',None,root/'restores')
    assert service.snapshot()['connections']==[]
    assert service.config['jobs']==[]
    # Exercise the real CLI init/list/backup/restore against a local temporary destination.
    # Only URL validation and source allowlist are substituted; no credentials or network mounts exist.
    profile={'name':'Offline integration','provider':'b2','url':str(root/'storage'),'mode':'initialize'}
    (root/'storage').mkdir()
    with patch.object(connections,'validate_profile',return_value=profile):
        thread=service.start_connection({'action':'add','confirm_initialize':True,'password':'offline-test-password',
                                       'B2_ID':'unused-local','B2_KEY':'unused-local'})
        thread.join(60)
    assert not thread.is_alive(), 'Connection initialization timed out'
    storage=next(k for k in service.connections if k!='onedrive')
    if service.connections[storage]['status']!='ready':
        for log in (state/'logs').glob('*.log'):print(log.read_text())
        raise AssertionError('Storage initialization failed')
    job={'id':'personal-test','name':'Sample','source':str(source),'storage':storage,'enabled':True}
    config=dict(service.config,jobs=[job])
    with patch.object(management,'SOURCE_ROOTS',[str(source)]):
        service.update_config(config,management.version(service.config))
        service.backup(job['id'])
        service.verify_restore(job['id'])
    assert service.state['jobs'][job['id']]['revision']==1
    assert service.connections[storage].get('restore_verified_at')
    service.set_schedule(True)
    assert service.state['schedule_enabled']
    restarted=BackupService(state,'/usr/local/bin/duplicacy',None,root/'restores')
    assert restarted.snapshot()['can_enable_schedule']
    assert restarted.config['jobs'][0]['id']==job['id']
    print('PASS: empty install, encrypted init, connection test, job creation, backup, checksum restore, schedule enablement and restart persistence.')
