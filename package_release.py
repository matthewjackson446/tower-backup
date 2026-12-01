"""Package only explicitly reviewed files, without Git history or private state."""
import hashlib
from pathlib import Path, PurePosixPath
import sys
import zipfile

root = Path(__file__).resolve().parent
version = (root/'VERSION').read_text().strip()
destination = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root.parent / f'tower-backup-{version}-source.zip'
names = (root/'release-files.txt').read_text(encoding='utf-8').splitlines()
if len(set(names)) != len(names): raise SystemExit('Duplicate release file.')
with zipfile.ZipFile(destination, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
    for name in names:
        relative = PurePosixPath(name)
        if not name or relative.is_absolute() or '..' in relative.parts or '.git' in relative.parts:
            raise SystemExit('Unsafe release path.')
        source = root / name
        if source.is_symlink() or not source.is_file(): raise SystemExit('Missing or linked release file: '+name)
        entry = zipfile.ZipInfo(f'tower-backup-{version}/'+name, (2026,12,1,0,0,0))
        entry.external_attr = (0o100755 if name.endswith('.sh') else 0o100644) << 16
        entry.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(entry, source.read_bytes())
digest = hashlib.sha256(destination.read_bytes()).hexdigest()
destination.with_suffix(destination.suffix+'.sha256').write_text(digest+'  '+destination.name+'\n',encoding='utf-8')
print(f'Packaged {len(names)} reviewed files: {destination.name}\nSHA256 {digest}')
