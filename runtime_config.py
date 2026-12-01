"""Installer-controlled settings, separate from editable backup jobs."""
import json
import os
from pathlib import Path, PurePosixPath
import re

def source_roots():
    roots = json.loads(os.environ.get('SOURCE_ROOTS', '["/sources"]'))
    if not isinstance(roots, list) or not roots or any(not isinstance(p, str) or not (Path(p).is_absolute() or PurePosixPath(p).is_absolute()) or p == '/' for p in roots):
        raise ValueError('SOURCE_ROOTS must be a JSON array of absolute mounted source directories, excluding /.')
    return roots

def allowed_hosts():
    hosts = {value.strip().lower() for value in os.environ.get('ALLOWED_HOSTS', '').split(',') if value.strip()}
    if any(not re.fullmatch(r'[a-z0-9.:-]+', value) for value in hosts):
        raise ValueError('ALLOWED_HOSTS must contain hostnames or IP addresses, without schemes, paths or wildcards.')
    return hosts | {'localhost', '127.0.0.1', '::1'}
