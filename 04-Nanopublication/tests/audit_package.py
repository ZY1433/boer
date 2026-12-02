"""Audit only submission text resources, without adding build artifacts to it."""
import hashlib
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1] / 'submission'
files, errors = [], []
for path in sorted(root.rglob('*')):
    if path.is_symlink():
        errors.append('Symlink: ' + str(path))
    if not path.is_file():
        continue
    data = path.read_bytes()
    try:
        data.decode('utf-8')
    except UnicodeError:
        errors.append('Not UTF-8: ' + str(path))
    if len(data) > 500_000:
        errors.append('File above 500KB: ' + str(path))
    files.append({'path': path.relative_to(root).as_posix(), 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
total = sum(x['bytes'] for x in files)
if len(files) > 50 or total > 2_000_000:
    errors.append('Package limit exceeded')
print(json.dumps({'files': files, 'file_count': len(files), 'total_bytes': total, 'errors': errors}, ensure_ascii=False, indent=2))
sys.exit(bool(errors))
