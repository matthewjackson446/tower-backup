"""Personal backup dashboard. Standard library only; Duplicacy CLI does the backups."""
import copy
import management
import connections
import runtime_config
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from zoneinfo import ZoneInfo


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def sha256(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def read_progress(root, active):
    """Parse the CLI's real estimate; its speed includes data reused from storage."""
    result = {'percent': None, 'rate': None, 'remaining_seconds': None,
              'phase': 'Preparing', 'elapsed_seconds': max(0, int((datetime.now(timezone.utc) -
                        datetime.fromisoformat(active['started'])).total_seconds())),
              'stale': False, 'updated_seconds_ago': None}
    label = active.get('label', '')
    if label.startswith('Check'): result['phase'] = 'Checking snapshots'
    elif label.startswith('Restore'): result['phase'] = 'Restoring files'
    elif label.startswith('Snapshots'): result['phase'] = 'Reading snapshots'
    elif label.startswith('Retention'): result['phase'] = 'Applying retention policy'
    if not active.get('log'): return result
    try:
        log = root / 'logs' / active['log']
        with log.open('rb') as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            lines = f.read().decode(errors='replace').splitlines()
        age = max(0, int(time.time() - log.stat().st_mtime))
        result.update(updated_seconds_ago=age, stale=age > 90)
    except OSError:
        return result
    for line in reversed(lines):
        if 'UPLOAD_PROGRESS' not in line: continue
        match = re.search(r',\s*([0-9.]+\s*[KMGT]?B/s)\s+(\d+):(\d{2}):(\d{2})\s+([0-9.]+)%\s*$', line)
        if match:
            rate, hours, minutes, seconds, percent = match.groups()
            value = float(percent)
            if not 0 <= value <= 100: break
            result.update(percent=value, rate=rate,
                          remaining_seconds=int(hours)*3600+int(minutes)*60+int(seconds),
                          phase='Finalising snapshot' if value == 100 else 'Backing up changed data')
        break
    latest = lines[-1] if lines else ''
    if 'ONEDRIVE_RETRY' in latest:
        result.update(phase='Waiting for OneDrive retry', rate=None, remaining_seconds=None)
    elif result['percent'] is None and any('BACKUP_INDEXING' in line for line in lines):
        result['phase'] = 'Scanning files'
    if result['stale']:
        result.update(rate=None, remaining_seconds=None)
    return result


def previous_duration(root, history, label):
    for item in history:
        if item.get('label') != label or item.get('code') != 0:
            continue
        started = item.get('started')
        if not started:
            try:
                with (root / 'logs' / item['log']).open() as f:
                    first = f.readline()
                match = re.match(r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})', first)
                if not match: continue
                started = datetime.strptime(match.group(1), '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc).isoformat()
            except (OSError, ValueError, KeyError):
                continue
        seconds = int((datetime.fromisoformat(item['finished']) - datetime.fromisoformat(started)).total_seconds())
        if seconds > 0: return seconds
    return None


class BackupService(connections.ConnectionsMixin):
    def __init__(self, root, cli, credentials, restores):
        self.root, self.cli, self.restores = Path(root), str(cli), Path(restores)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.allowed_hosts = runtime_config.allowed_hosts()
        config_path = self.root / 'config.json'
        if not config_path.exists():
            atomic_json(config_path, {'jobs': [], 'time': '02:00', 'timezone': os.environ.get('TZ', 'UTC'),
                                     'retention': ['0:365', '7:30', '1:7'], 'threads': 4, 'cleanup_enabled': False})
        self.config = json.loads(config_path.read_text())
        ZoneInfo(self.config['timezone'])
        self.credentials = json.loads(Path(credentials).read_text()) if credentials and Path(credentials).is_file() else {}
        self.lock, self.state_lock = threading.Lock(), threading.RLock()
        self.stop_requested = threading.Event()
        self.csrf = secrets.token_urlsafe(32)
        self.state_file = self.root / 'status.json'
        self.state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {
            'jobs': {j['id']: {'last_success': j.get('last_success'), 'status': 'overdue'}
                     for j in self.config['jobs']},
            'schedule_enabled': False, 'restore_verified': False, 'history': []}
        if self.state.get('active'):
            self.state['last_error'] = 'The previous operation was interrupted by a restart.'
            for job in self.state['jobs'].values():
                if job.get('status') == 'running':
                    job['status'] = 'interrupted'
        self.state['active'] = None
        for job in self.config['jobs']:
            self.state['jobs'].setdefault(job['id'], {'status': 'overdue', 'last_success': None})
        (self.root / 'logs').mkdir(exist_ok=True)
        self.restores.mkdir(exist_ok=True)
        self.load_connections()
        self.save()

    def save(self):
        with self.state_lock:
            atomic_json(self.state_file, self.state)

    def snapshot(self):
        with self.state_lock:
            result = copy.deepcopy(self.state)
            result['config'] = copy.deepcopy(self.config)
        result['config_version'] = management.version(result['config'])
        result['source_roots'] = management.SOURCE_ROOTS
        result['stop_requested'] = self.stop_requested.is_set()
        now = datetime.now(ZoneInfo(result['config']['timezone']))
        hour, minute = map(int, result['config']['time'].split(':'))
        nxt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if nxt <= now or result.get('last_scheduled_date') == now.date().isoformat():
            nxt += timedelta(days=1)
        result['next_run'] = nxt.isoformat() if result['schedule_enabled'] and any(j.get('enabled', True) for j in result['config']['jobs']) else None
        for job in result['jobs'].values():
            last = job.get('last_success')
            job['overdue'] = not last or (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds() > 36 * 3600
        if result.get('active'):
            result['active']['progress'] = read_progress(self.root, result['active'])
            progress = result['active']['progress']
            # Historical timing is explicitly an approximation, never a percentage.
            if progress['remaining_seconds'] is None:
                prior = previous_duration(self.root, result['history'], result['active']['label'])
                if prior is not None:
                    progress['previous_duration_seconds'] = prior
                    progress['historical_remaining_seconds'] = max(0, prior - progress['elapsed_seconds'])
        destinations = {j.get('storage', 'onedrive') for j in self.config['jobs'] if j.get('enabled', True)}
        result['can_enable_schedule'] = bool(destinations) and all(self.storage_verified(d) for d in destinations)
        result['restore_verified'] = result['can_enable_schedule']
        result['setup_complete'] = bool(self.config['jobs']) and bool(self.connections)
        result['recovery_directory'] = str(self.restores)
        result['connections'] = self.public_connections()
        result['providers'] = connections.PROVIDERS
        result['csrf'] = self.csrf
        return result

    def update_config(self, proposed, expected):
        if not self.lock.acquire(blocking=False):
            raise RuntimeError('Wait for the current operation to finish before changing settings.')
        try:
            with self.state_lock:
                if expected != management.version(self.config):
                    raise ValueError('Settings changed in another window. Reload settings before saving.')
                config = management.validate(proposed, self.config)
                for job in config['jobs']:
                    destination = self.connections.get(job.get('storage', 'onedrive'))
                    if not destination or destination.get('status') != 'ready':
                        raise ValueError('Choose a successfully tested storage connection.')
                # Keep a protected rollback copy before committing the new configuration.
                atomic_json(self.root / 'config.previous.json', self.config)
                atomic_json(self.root / 'config.json', config)
                self.config = config
                for job in config['jobs']:
                    self.state['jobs'].setdefault(job['id'], {'status': 'overdue', 'last_success': None})
                # A settings edit takes effect at the next scheduled time, not as an immediate catch-up.
                local_now = datetime.now(ZoneInfo(config['timezone']))
                if local_now.strftime('%H:%M') >= config['time']:
                    self.state['last_scheduled_date'] = local_now.date().isoformat()
                enabled = [j for j in config['jobs'] if j.get('enabled', True)]
                if not enabled or not all(self.storage_verified(j.get('storage', 'onedrive')) for j in enabled):
                    self.state['schedule_enabled'] = False
                self.state['config_updated_at'] = utcnow()
                self.save()
        finally:
            self.lock.release()

    def browse(self, path=None):
        if not path:
            return {'path': None, 'folders': [r for r in management.SOURCE_ROOTS if Path(r).is_dir()]}
        management.source_path(path)
        folders = []
        for child in sorted(Path(path).iterdir(), key=lambda p: p.name.casefold()):
            if child.is_symlink() or not child.is_dir(): continue
            try: management.source_path(str(child))
            except (ValueError, OSError): continue
            folders.append(str(child))
            if len(folders) >= 500: break
        return {'path': path, 'folders': folders, 'limited': len(folders) == 500}

    def prepare_repo(self, job):
        # Revalidate at execution time too: a folder could have become an escaping symlink.
        management.source_path(job['source'])
        meta = self.root / 'repos' / job['id'] / '.duplicacy'
        if not (meta / 'preferences').exists():
            template = next((self.root / 'repos' / j['id'] / '.duplicacy' / 'preferences'
                             for j in self.config['jobs']
                             if j.get('storage', 'onedrive') == job.get('storage', 'onedrive') and (self.root / 'repos' / j['id'] / '.duplicacy' / 'preferences').exists()), None)
            storage = job.get('storage', 'onedrive')
            if storage != 'onedrive': template = self.connection_repo(storage) / '.duplicacy' / 'preferences'
            if template is None: raise RuntimeError('No configured storage is available.')
            prefs = json.loads(template.read_text())
            for pref in prefs:
                pref.update(id=job['id'], repository=job['source'], no_backup=False, no_restore=True, no_save_password=True)
                pref.pop('keys', None)
                pref.pop('filters', None)
            meta.mkdir(parents=True, exist_ok=True, mode=0o700)
            atomic_json(meta / 'preferences', prefs)
        # Only exclusions are supported, so unspecified files remain included.
        filters = meta / 'filters'
        temporary = meta / 'filters.tmp'
        temporary.write_text(''.join('-' + p + '\n' for p in job.get('excludes', [])), encoding='utf-8')
        temporary.replace(filters)

    def request_stop(self):
        with self.state_lock:
            if not self.state.get('active'): raise ValueError('No operation is running.')
            self.stop_requested.set()

    def job(self, job_id):
        return next(j for j in self.config['jobs'] if j['id'] == job_id)

    def redact(self, line, credentials=None):
        for value in (credentials or {}).values():
            if isinstance(value, str) and len(value) > 3: line = line.replace(value, '[redacted]')
        password = self.credentials.get('DUPLICACY_PASSWORD', '')
        if password:
            line = line.replace(password, '[redacted]')
        return re.sub(r'(?i)((?:access_token|refresh_token|authorization)["\s:=]+)[^\s",]+', r'\1[redacted]', line)

    def run_cli(self, cwd, args, label, timeout=24 * 3600, credentials=None, storage=None):
        if self.stop_requested.is_set(): raise RuntimeError('Stopped after the previous step; remaining work was skipped.')
        name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:8] + '.log'
        log = self.root / 'logs' / name
        storage = storage or (args[args.index('-storage') + 1] if '-storage' in args else 'onedrive')
        credentials = credentials if credentials is not None else self.connection_credentials(storage)
        env = {k: v for k, v in os.environ.items() if not k.startswith('DUPLICACY_')}
        env.update(credentials)
        # Named storage credentials use a storage-specific prefix in Duplicacy.
        for key, value in credentials.items():
            if key.startswith('DUPLICACY_'):
                env['DUPLICACY_' + storage.upper() + '_' + key[len('DUPLICACY_'):]] = value
        with self.state_lock:
            self.state['active'] = {'label': label, 'log': name, 'started': utcnow(), 'action': self.state.get('current_action')}
            self.save()
        # No shell, no credential values in command arguments. CLI writes only into mounted state.
        with log.open('w') as out:
            proc = subprocess.Popen([self.cli, '-log', '-background', *args], cwd=cwd, env=env,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True)
            timer = threading.Timer(timeout, proc.kill)
            timer.daemon = True
            timer.start()
            try:
                for line in proc.stdout:
                    out.write(self.redact(line, credentials))
                    out.flush()
                code = proc.wait()
            finally:
                timer.cancel()
                proc.stdout.close()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        with self.state_lock:
            self.state['history'] = ([{'label': label, 'code': code, 'log': name, 'finished': utcnow(), 'started': self.state['active']['started']}]
                                     + self.state['history'])[:100]
            self.save()
        if code:
            raise RuntimeError(f'{label} failed (exit {code}); see log {name}.')
        return name

    def backup(self, job_id):
        job = self.job(job_id)
        state = self.state['jobs'][job_id]
        with self.state_lock:
            state['status'] = 'running'
            self.save()
        try:
            self.prepare_repo(job)
            name = self.run_cli(self.root / 'repos' / job_id,
                                ['backup', '-storage', job.get('storage', 'onedrive'), '-threads', str(self.config.get('threads', 4)), '-stats'],
                                'Backup ' + job_id)
            text = (self.root / 'logs' / name).read_text()
            revisions = re.findall(r'at revision (\d+) completed', text)
            if not revisions:
                raise RuntimeError('CLI exited without a backup completion record; inspect ' + name)
            with self.state_lock:
                state.update(status='success', last_success=utcnow(), revision=int(revisions[-1]), log=name)
                stats = re.search(r'BACKUP_STATS Files:.*?; ([0-9,]+) new,', text)
                if stats: state['new_files'] = int(stats.group(1).replace(',', ''))
        except Exception:
            with self.state_lock:
                state['status'] = 'failed'
            raise
        finally:
            self.save()

    def storage_jobs(self):
        return {j.get('storage', 'onedrive'): j['id'] for j in self.config['jobs']}

    def check(self):
        for storage, job_id in self.storage_jobs().items():
            self.prepare_repo(self.job(job_id))
            label = 'Check snapshots' if storage == 'onedrive' else 'Check ' + self.connections[storage]['name']
            self.run_cli(self.root / 'repos' / job_id, ['check', '-storage', storage, '-all'], label)
        self.state['last_check'] = utcnow()
        self.save()

    def restore(self, job_id, revision, relative):
        job = self.job(job_id)
        if not isinstance(revision, int) or revision < 1:
            raise ValueError('Choose a positive snapshot revision.')
        # Exact file restoration only; exclude wildcards, traversal, and option injection.
        if not re.fullmatch(r'[A-Za-z0-9_./ ()@+-]+', relative) or relative.startswith(('/', '-')) or '..' in relative.split('/'):
            raise ValueError('Use a relative file path without wildcards or parent-directory components.')
        dest = self.restores / (job_id + '-' + uuid.uuid4().hex[:12])
        dest.mkdir(mode=0o700)
        meta = dest / '.duplicacy'
        meta.mkdir(mode=0o700)
        prefs = json.loads((self.root / 'repos' / job_id / '.duplicacy/preferences').read_text())
        for pref in prefs:
            pref.update(repository=str(dest), no_restore=False, no_backup=True, no_save_password=True)
        atomic_json(meta / 'preferences', prefs)
        self.run_cli(dest, ['restore', '-storage', job.get('storage', 'onedrive'), '-r', str(revision), '-ignore-owner', '--', relative],
                     'Restore ' + job_id, timeout=6 * 3600)
        restored = dest / relative
        if not restored.is_file() or not restored.resolve().is_relative_to(dest.resolve()):
            raise RuntimeError('The requested file was not restored inside its isolated destination.')
        self.state['last_restore'] = {'directory': str(dest), 'revision': revision, 'job': job_id, 'finished': utcnow()}
        self.save()
        return restored

    def storage_verified(self, storage):
        if storage == 'onedrive' and self.state.get('restore_verified'): return True
        return bool(self.connections.get(storage, {}).get('restore_verified_at'))

    def verify_restore(self, job_id=None):
        if job_id is None:
            eligible = [j for j in self.config['jobs'] if self.state['jobs'].get(j['id'], {}).get('revision')]
            eligible.sort(key=lambda j: self.storage_verified(j.get('storage', 'onedrive')))
            if not eligible: raise ValueError('Complete a backup before testing a restore.')
            job_id = eligible[0]['id']
        job = self.job(job_id)
        revision = self.state['jobs'][job_id].get('revision')
        if not revision:
            raise RuntimeError('Complete a backup of this folder before testing a restore.')
        source = Path(job['source'])
        candidates = [p for p in source.rglob('*') if p.is_file() and not p.is_symlink()
                      and 0 < p.stat().st_size < 1024 * 1024
                      and re.fullmatch(r'[A-Za-z0-9_./ ()@+-]+', p.relative_to(source).as_posix())]
        if not candidates:
            raise RuntimeError('No suitable small file was found for the sample restore.')
        original = min(candidates, key=lambda p: p.stat().st_size)
        expected = sha256(original)
        restored = self.restore(job_id, revision, original.relative_to(source).as_posix())
        if sha256(restored) != expected:
            raise RuntimeError('Sample restore checksum differs from the current source file.')
        storage = job.get('storage', 'onedrive')
        if storage == 'onedrive': self.state.update(restore_verified=True, restore_verified_at=utcnow())
        self.connections[storage]['restore_verified_at'] = utcnow()
        connections.write_json(self.connections_file, self.connections)
        self.save()

    def nightly(self):
        failures = []
        jobs = [j for j in self.config['jobs'] if j.get('enabled', True)]
        if not jobs: raise ValueError('Enable at least one backup job before running all backups.')
        for job in jobs:
            if self.stop_requested.is_set(): raise RuntimeError('Stopped after the previous step; checks and cleanup were skipped.')
            try:
                self.backup(job['id'])
            except Exception as exc:
                failures.append(str(exc))
        if failures:
            raise RuntimeError('Cleanup skipped. ' + ' '.join(failures))
        self.check()
        # Preserve existing retention policy, only after successful backups/check and a verified restore.
        if self.config.get('cleanup_enabled', True):
            for storage, job_id in self.storage_jobs().items():
                verified = self.storage_verified(storage)
                if not verified: continue
                targets = [j['id'] for j in self.config['jobs'] if j.get('storage', 'onedrive') == storage]
                for target in targets:
                    args = ['prune', '-storage', storage, '-id', target]
                    for keep in self.config['retention']: args.extend(['-keep', keep])
                    label = 'Retention cleanup' if storage == 'onedrive' else 'Retention ' + self.connections[storage]['name']
                    self.run_cli(self.root / 'repos' / job_id, args, label)
        self.state['last_nightly_success'] = utcnow()
        self.save()

    def start(self, action, job_id=None, revision=None, path=None):
        if action not in ('nightly', 'backup', 'check', 'snapshots', 'restore', 'verify'):
            raise ValueError('Unknown action.')
        if action in ('backup', 'snapshots', 'restore'):
            self.job(job_id)
        if not self.lock.acquire(blocking=False):
            raise RuntimeError('Another backup operation is running.')
        self.stop_requested.clear()
        with self.state_lock:
            self.state['current_action'] = action
            self.state['active'] = {'label': 'Starting ' + action, 'started': utcnow(), 'action': action}
            self.save()

        def worker():
            try:
                if action == 'nightly': self.nightly()
                elif action == 'backup': self.backup(job_id)
                elif action == 'check': self.check()
                elif action == 'verify': self.verify_restore(job_id)
                elif action == 'restore': self.restore(job_id, revision, path)
                elif action == 'snapshots':
                    self.prepare_repo(self.job(job_id))
                    args = ['list', '-storage', self.job(job_id).get('storage', 'onedrive')]
                    if revision is not None:
                        if not isinstance(revision, int) or revision < 1:
                            raise ValueError('Invalid revision.')
                        args += ['-r', str(revision), '-files']
                    self.run_cli(self.root / 'repos' / job_id, args, 'Snapshots ' + job_id, timeout=1800)
                self.state['last_error'] = None
            except Exception as exc:
                self.state['last_error'] = self.redact(str(exc))
                self.state['last_error_at'] = utcnow()
            finally:
                with self.state_lock:
                    self.state['active'] = None
                    self.save()
                self.lock.release()
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return thread

    def set_schedule(self, enabled):
        with self.state_lock:
            if enabled and not all(self.storage_verified(j.get('storage', 'onedrive')) for j in self.config['jobs'] if j.get('enabled', True)):
                raise ValueError('Verify a sample restore before enabling the nightly schedule.')
            if enabled and not any(j.get('enabled', True) for j in self.config['jobs']):
                raise ValueError('Enable at least one backup job first.')
            self.state['schedule_enabled'] = bool(enabled)
            if enabled and self.state.get('last_nightly_success'):
                local_zone = ZoneInfo(self.config['timezone'])
                last = datetime.fromisoformat(self.state['last_nightly_success']).astimezone(local_zone)
                if last.date() == datetime.now(local_zone).date():
                    self.state['last_scheduled_date'] = last.date().isoformat()
            self.save()

    def scheduler(self):
        while True:
            with self.state_lock:
                now = datetime.now(ZoneInfo(self.config['timezone']))
                due = now.strftime('%H:%M') >= self.config['time']
                today = now.date().isoformat()
                if self.state['schedule_enabled'] and any(j.get('enabled', True) for j in self.config['jobs']) and due and self.state.get('last_scheduled_date') != today:
                    # Record the day only once work was accepted; edits and this decision are serialized.
                    try:
                        self.start('nightly')
                    except RuntimeError:
                        pass
                    else:
                        self.state['last_scheduled_date'] = today
                        self.save()
            time.sleep(20)


def make_handler(service):
    class Handler(BaseHTTPRequestHandler):
        def trusted_host(self):
            # Reject DNS rebinding through attacker-controlled hostnames.
            host = urlparse('http://' + self.headers.get('Host', '')).hostname
            return host is not None and host.lower() in service.allowed_hosts

        def respond(self, status, value, content_type='application/json'):
            body = json.dumps(value).encode() if content_type == 'application/json' else value
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.trusted_host():
                return self.respond(403, {'error': 'Untrusted hostname.'})
            parsed = urlparse(self.path)
            if parsed.path == '/api/status':
                return self.respond(200, service.snapshot())
            if parsed.path == '/api/folders':
                try: return self.respond(200, service.browse(parse_qs(parsed.query).get('path', [None])[0]))
                except (ValueError, OSError) as exc: return self.respond(400, {'error': str(exc)})
            if parsed.path == '/api/log':
                name = parse_qs(parsed.query).get('name', [''])[0]
                if not re.fullmatch(r'[0-9TZ]+-[a-f0-9]{8}\.log', name):
                    return self.respond(400, {'error': 'Invalid log name.'})
                try:
                    with (service.root / 'logs' / name).open('rb') as f:
                        f.seek(0, 2)
                        f.seek(max(0, f.tell() - 128 * 1024))
                        value = f.read().decode(errors='replace')
                    return self.respond(200, {'text': value})
                except FileNotFoundError:
                    return self.respond(404, {'error': 'Log not found.'})
            files = {'/': ('index.html', 'text/html; charset=utf-8'),
                     '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                     '/icon.svg': ('icon.svg', 'image/svg+xml'),
                     '/icon.png': ('icon.png', 'image/png'),
                     '/style.css': ('style.css', 'text/css; charset=utf-8')}
            if parsed.path in files:
                name, mime = files[parsed.path]
                return self.respond(200, (Path(__file__).parent / name).read_bytes(), mime)
            self.respond(404, {'error': 'Not found.'})

        def do_POST(self):
            # The installer's private-network bind is the access boundary; CSRF blocks cross-site actions.
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if size < 0 or size > 131072: raise ValueError('Request too large.')
                body = self.rfile.read(size)
            except ValueError as exc:
                return self.respond(400, {'error': str(exc)})
            if not self.trusted_host() or self.headers.get('X-CSRF-Token') != service.csrf:
                return self.respond(403, {'error': 'Reload the dashboard and try again.'})
            if self.headers.get('Origin') not in (None, 'http://' + self.headers.get('Host', '')):
                return self.respond(403, {'error': 'Cross-origin requests are not allowed.'})
            try:
                data = json.loads(body)
                if not isinstance(data, dict): raise ValueError('Expected a JSON object.')
                if self.path == '/api/run':
                    service.start(data['action'], data.get('job'), data.get('revision'), data.get('path'))
                elif self.path == '/api/connection':
                    service.start_connection(data)
                elif self.path == '/api/config':
                    service.update_config(data['config'], data['version'])
                elif self.path == '/api/stop':
                    service.request_stop()
                elif self.path == '/api/schedule':
                    if not isinstance(data.get('enabled'), bool): raise ValueError('Expected enabled boolean.')
                    service.set_schedule(data['enabled'])
                else:
                    return self.respond(404, {'error': 'Not found.'})
                self.respond(202, {'ok': True})
            except (ValueError, KeyError, StopIteration, RuntimeError, TypeError, OSError) as exc:
                self.respond(400, {'error': str(exc) or 'Invalid backup selection.'})

        def log_message(self, *_):
            pass
    return Handler


if __name__ == '__main__':
    os.umask(0o077)
    service = BackupService(os.environ.get('STATE_DIR', '/state'),
                            os.environ.get('CLI_PATH', '/usr/local/bin/duplicacy'),
                            os.environ.get('CREDENTIALS_PATH', '/run/secrets/credentials.json'),
                            os.environ.get('RESTORE_DIR', '/restores'))
    threading.Thread(target=service.scheduler, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', 8080), make_handler(service)).serve_forever()
