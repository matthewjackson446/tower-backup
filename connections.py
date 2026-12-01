"""Storage profiles. Public metadata is separate from protected credentials."""
import copy
import json
import os
from pathlib import Path
import re
import threading
import uuid
from datetime import datetime, timezone

PROVIDERS = {
    'one': {'name': 'OneDrive Personal', 'token': 'ONE_TOKEN', 'auth': 'https://duplicacy.com/one_start', 'example': 'one://tower-backup'},
    'odb': {'name': 'OneDrive Business', 'token': 'ODB_TOKEN', 'auth': 'https://duplicacy.com/odb_start', 'example': 'odb://tower-backup'},
    'gcd': {'name': 'Google Drive', 'token': 'GCD_TOKEN', 'auth': 'https://duplicacy.com/gcd_start', 'example': 'gcd://tower-backup'},
    's3': {'name': 'Amazon S3 / S3-compatible', 'fields': ['S3_ID', 'S3_SECRET'], 'example': 's3://us-east-1@amazon.com/bucket/tower'},
    'b2': {'name': 'Backblaze B2', 'fields': ['B2_ID', 'B2_KEY'], 'example': 'b2://bucket/tower'},
}

def now(): return datetime.now(timezone.utc).isoformat()

def write_json(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2), encoding='utf-8')
    os.chmod(temp, 0o600)
    temp.replace(path)

def validate_profile(data):
    provider = data.get('provider')
    if provider not in PROVIDERS: raise ValueError('Choose a supported storage provider.')
    name, url = data.get('name'), data.get('url')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80: raise ValueError('Enter a connection name.')
    # Duplicacy URLs are not HTTP URLs; @ is a region/drive identifier, never a password.
    if (not isinstance(url, str) or len(url) > 512 or not url.startswith(provider+'://') or
        not re.fullmatch(r'[A-Za-z0-9_./@!:-]+', url) or '..' in url.split('/') or
        not url.split('://', 1)[1] or ':' in url.split('://', 1)[1]):
        raise ValueError('Use the provider URL shown below, without passwords, query strings or parent paths.')
    if provider == 's3' and '/' not in url.split('://', 1)[1]: raise ValueError('Include the S3 bucket after the endpoint.')
    if data.get('mode') not in ('existing', 'initialize'): raise ValueError('Choose existing storage or initialize encrypted storage.')
    return {'name': name.strip(), 'provider': provider, 'url': url, 'mode': data['mode']}

class ConnectionsMixin:
    def load_connections(self):
        self.connections_file = self.root / 'connections.json'
        self.connection_secrets = self.root / 'connection-secrets'
        self.connection_secrets.mkdir(mode=0o700, exist_ok=True)
        self.connections = json.loads(self.connections_file.read_text()) if self.connections_file.exists() else {
            'onedrive': {'name': 'Imported OneDrive', 'provider': 'one', 'status': 'ready', 'legacy': True}}
        if not self.connections_file.exists() and not any(j.get('storage', 'onedrive') == 'onedrive' for j in self.config['jobs']):
            self.connections = {}
        for profile in self.connections.values():
            if profile.get('status') == 'testing': profile.update(status='error', error='Connection setup was interrupted. Retry the connection.')

    def public_connections(self):
        with self.state_lock:
            return [{'id': key, **copy.deepcopy(value)} for key, value in self.connections.items()]

    def connection_credentials(self, storage):
        path = self.connection_secrets / (storage + '.json')
        if path.exists(): return json.loads(path.read_text())
        if storage == 'onedrive': return self.credentials
        raise ValueError('Storage credentials are not configured.')

    def connection_repo(self, storage):
        if storage == 'onedrive':
            return self.root / 'repos' / next(j['id'] for j in self.config['jobs'] if j.get('storage', 'onedrive') == storage)
        return self.root / 'connections' / storage

    def make_credentials(self, data, provider, previous=None):
        values = dict(previous or {})
        password = data.get('password')
        if password:
            if not isinstance(password, str) or len(password) > 4096: raise ValueError('Invalid encryption password.')
            values['DUPLICACY_PASSWORD'] = password
        if not values.get('DUPLICACY_PASSWORD'): raise ValueError('Enter the storage encryption password and keep a separate recovery copy.')
        token_key = PROVIDERS[provider].get('token')
        token = data.get('token')
        if token_key and token:
            try: parsed = json.loads(token)
            except (ValueError, TypeError): raise ValueError('Choose a valid downloaded JSON token file.')
            if not isinstance(parsed, dict) or not isinstance(parsed.get('refresh_token'), str) or not parsed['refresh_token']:
                raise ValueError('The token file must contain a refresh_token.')
            path = self.connection_secrets / ('token-' + uuid.uuid4().hex + '.json')
            write_json(path, parsed)
            values['DUPLICACY_' + token_key] = str(path)
        if token_key and not values.get('DUPLICACY_' + token_key): raise ValueError('Choose the downloaded token file.')
        for key in PROVIDERS[provider].get('fields', []):
            value = data.get(key)
            if value:
                if not isinstance(value, str) or len(value) > 4096: raise ValueError('Invalid access credential.')
                values['DUPLICACY_' + key] = value
            if not values.get('DUPLICACY_' + key): raise ValueError('Enter all provider access credentials.')
        return values

    def start_connection(self, data):
        action = data.get('action')
        if action not in ('add', 'test', 'update'): raise ValueError('Unknown connection action.')
        if not self.lock.acquire(blocking=False): raise RuntimeError('Wait for the current operation to finish.')
        try:
            if action == 'add':
                profile = validate_profile(data)
                if profile['mode'] == 'initialize' and data.get('confirm_initialize') is not True:
                    raise ValueError('Confirm creation of an encrypted storage configuration at this destination.')
                if len(self.connections) >= 20: raise ValueError('Up to 20 connections are supported.')
                storage = 'dest' + uuid.uuid4().hex[:16]
                creds = self.make_credentials(data, profile['provider'])
                repo = self.root / 'connections' / storage
                repo.mkdir(parents=True, mode=0o700)
                self.connections[storage] = profile
            else:
                storage = data.get('id')
                if storage not in self.connections: raise ValueError('Connection not found.')
                profile = self.connections[storage]
                repo = self.connection_repo(storage)
                creds = self.connection_credentials(storage)
                if action == 'update': creds = self.make_credentials(data, profile['provider'], creds)
            original_status = profile.get('status')
            # Save initial credentials for retries; updates replace working credentials only after a successful test.
            if action == 'add': write_json(self.connection_secrets / (storage + '.json'), creds)
            self.stop_requested.clear()
            with self.state_lock:
                profile.update(status='testing', error=None)
                write_json(self.connections_file, self.connections)
                self.state['current_action'] = 'connection'
                self.state['active'] = {'label': 'Testing ' + profile['name'], 'started': now(), 'action': 'connection'}
                self.save()
        except Exception:
            self.lock.release()
            raise

        def worker():
            try:
                meta = repo / '.duplicacy'
                if profile.get('mode') == 'initialize' and not profile.get('initialized'):
                        # Retry interrupted setup in fresh metadata, without overwriting a usable repository.
                        staging = repo / ('setup-' + uuid.uuid4().hex)
                        staging.mkdir(mode=0o700)
                        self.run_cli(staging, ['init', '-e', '-storage-name', storage, 'tower-connection', profile['url']],
                                     'Initialize ' + profile['name'], timeout=300, credentials=creds, storage=storage)
                        prefs = json.loads((staging / '.duplicacy/preferences').read_text())
                        for pref in prefs:
                            pref.update(no_save_password=True, repository=str(repo))
                            pref.pop('keys', None)
                        meta.mkdir(mode=0o700, exist_ok=True)
                        write_json(meta / 'preferences', prefs)
                        profile['initialized'] = True
                elif not (meta / 'preferences').exists():
                        meta.mkdir(mode=0o700, exist_ok=True)
                        write_json(meta / 'preferences', [{'name': storage, 'id': 'tower-connection', 'storage': profile['url'],
                            'repository': str(repo), 'encrypted': True, 'no_backup': True, 'no_restore': True, 'no_save_password': True}])
                self.run_cli(repo, ['list', '-storage', storage, '-all'], 'Test connection ' + profile['name'],
                             timeout=300, credentials=creds, storage=storage)
                write_json(self.connection_secrets / (storage + '.json'), creds)
                profile.update(status='ready', tested_at=now(), error=None)
                self.state['last_error'] = None
            except Exception:
                # Do not propagate provider errors or supplied secrets into API metadata.
                profile.update(status='ready' if original_status == 'ready' else 'error',
                               error='Connection test failed. Working credentials were retained; see the operation log.', tested_at=now())
                self.state['last_error'] = 'Storage connection test failed. See its operation log.'
            finally:
                with self.state_lock:
                    write_json(self.connections_file, self.connections)
                    self.state['active'] = None
                    self.save()
                self.lock.release()
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return thread
