"""Validated, versioned dashboard configuration; no credentials in the API."""
import copy
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import runtime_config

SOURCE_ROOTS = runtime_config.source_roots()

def version(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()

def source_path(value, roots=None):
    roots = SOURCE_ROOTS if roots is None else roots
    if not isinstance(value, str) or '..' in value.split('/'):
        raise ValueError('Choose a folder inside an available backup source.')
    path = Path(value)
    resolved = path.resolve(strict=True)
    if not path.is_dir() or not any(resolved.is_relative_to(Path(r).resolve()) for r in roots):
        raise ValueError('This folder is outside the available read-only backup sources.')
    return str(path)

def validate(proposed, current, roots=None):
    roots = SOURCE_ROOTS if roots is None else roots
    if not isinstance(proposed, dict): raise ValueError('Expected a settings object.')
    result = copy.deepcopy(current)
    clock = proposed.get('time')
    if not isinstance(clock, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', clock):
        raise ValueError('Use a valid daily time, such as 02:00.')
    try: ZoneInfo(proposed.get('timezone', ''))
    except (ZoneInfoNotFoundError, ValueError, TypeError): raise ValueError('Choose a valid IANA timezone.')
    threads = proposed.get('threads', 4)
    if type(threads) is not int or not 1 <= threads <= 16: raise ValueError('Threads must be between 1 and 16.')
    retention = proposed.get('retention')
    if not isinstance(retention, list) or len(retention) != 3:
        raise ValueError('Retention needs maximum age, weekly threshold and daily threshold.')
    values = []
    for prefix, rule in zip(('0:', '7:', '1:'), retention):
        if not isinstance(rule, str) or not re.fullmatch(re.escape(prefix) + r'[1-9]\d{0,4}', rule):
            raise ValueError('Use positive retention days.')
        values.append(int(rule.split(':')[1]))
    if not 1 <= values[2] < values[1] < values[0] <= 36500:
        raise ValueError('Retention must be: all copies < daily copies < maximum age (up to 36500 days).')
    if type(proposed.get('cleanup_enabled', True)) is not bool: raise ValueError('Invalid cleanup setting.')
    jobs = proposed.get('jobs')
    if not isinstance(jobs, list) or not 0 <= len(jobs) <= 50: raise ValueError('Configure up to 50 jobs.')
    existing = {j['id']: j for j in current['jobs']}
    seen, cleaned = set(), []
    for job in jobs:
        if not isinstance(job, dict): raise ValueError('Invalid job.')
        jid, name, source = job.get('id'), job.get('name', job.get('id', '')), job.get('source')
        if not isinstance(jid, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', jid) or jid in seen:
            raise ValueError('Backup IDs must be unique lowercase letters, numbers, hyphens or underscores.')
        seen.add(jid)
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80: raise ValueError('Enter a job name (1–80 characters).')
        if jid in existing:
            if source != existing[jid]['source']: raise ValueError('Create a new job to change its source; existing history keeps its original source.')
        else:
            source_path(source, roots)
            if not jid.startswith('personal-'): raise ValueError('New job IDs must start with personal-.')
        storage = job.get('storage', 'onedrive')
        if not isinstance(storage, str) or not re.fullmatch(r'[a-z0-9]+', storage): raise ValueError('Invalid storage connection.')
        if jid in existing and storage != existing[jid].get('storage', 'onedrive'):
            raise ValueError('Create a new job to change its destination; existing snapshot history is preserved.')
        enabled = job.get('enabled', True)
        if type(enabled) is not bool: raise ValueError('Invalid job enabled setting.')
        excludes = job.get('excludes', [])
        if not isinstance(excludes, list) or len(excludes) > 100: raise ValueError('Use up to 100 exclusion patterns.')
        for pattern in excludes:
            if (not isinstance(pattern, str) or not pattern or len(pattern) > 256 or
                any(ord(c) < 32 for c in pattern) or pattern.startswith(('/', '+', '-', '@')) or
                '\\' in pattern or '..' in pattern.split('/')):
                raise ValueError('Use relative exclusion patterns, one per line, without a leading sign or parent paths.')
        entry = copy.deepcopy(existing.get(jid, {}))
        entry.update(id=jid, name=name.strip(), source=source, enabled=enabled, excludes=excludes, storage=storage)
        cleaned.append(entry)
    if not set(existing).issubset(seen): raise ValueError('Pause a job instead of deleting its backup history.')
    result.update(time=clock, timezone=proposed['timezone'], threads=threads, retention=retention,
                  cleanup_enabled=proposed.get('cleanup_enabled', True), jobs=cleaned)
    return result
