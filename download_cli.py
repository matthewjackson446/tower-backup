"""Download the pinned official CLI with checksum validation."""
import hashlib
from pathlib import Path
import platform
import urllib.request

VERSION = '3.2.5'
BINARIES = {
    'x86_64': ('x64', '548526d462fb38c23f2bf62ea3b1177b8ad11cc1499fa3dbe092a607d68d84f5'),
    'aarch64': ('arm64', '9c27d8ba149e67d0bc58406c6b3218661d870cb07e265aec31563540f8f20598'),
}
if __name__ == '__main__':
    if platform.machine() not in BINARIES: raise SystemExit('Supported Linux architectures: x86_64 and aarch64.')
    arch, expected = BINARIES[platform.machine()]
    url = f'https://github.com/gilbertchen/duplicacy/releases/download/v{VERSION}/duplicacy_linux_{arch}_{VERSION}'
    with urllib.request.urlopen(url, timeout=120) as response: binary = response.read()
    if hashlib.sha256(binary).hexdigest() != expected: raise SystemExit('CLI checksum mismatch; refusing installation.')
    target = Path('/usr/local/bin/duplicacy')
    target.write_bytes(binary)
    target.chmod(0o755)
