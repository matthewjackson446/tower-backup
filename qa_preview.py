"""Disposable management UI QA with fictional data; no real backup process."""
import json
import tempfile
from pathlib import Path
from http.server import ThreadingHTTPServer
from datetime import datetime, timezone
import management
from app import BackupService, make_handler

with tempfile.TemporaryDirectory(prefix='backup-management-qa-') as temp:
    root = Path(temp)
    source = root / 'Documents'; source.mkdir(); (source / 'Family').mkdir()
    management.SOURCE_ROOTS[:] = [str(source)]
    service = BackupService(root/'state','unavailable',None,root/'restores')
    service.config['demo']=True
    def no_action(*args, **kwargs): raise ValueError('Preview only; no backup processes are available.')
    service.start=no_action
    service.start_connection=no_action
    print('Disposable management preview: http://127.0.0.1:8877',flush=True)
    ThreadingHTTPServer(('127.0.0.1',8877), make_handler(service)).serve_forever()
