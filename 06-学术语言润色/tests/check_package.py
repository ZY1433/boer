"""Check the actual submission tree against the published Harbor size contract."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "submission"
entries = sorted(root.rglob("*"))
assert all(not p.is_symlink() for p in entries), "symlink in submission"
files = [p for p in entries if p.is_file()]
assert len(files) <= 50
manifest = []
for path in files:
    raw = path.read_bytes()
    raw.decode("utf-8", errors="strict")
    assert b"\0" not in raw, f"binary/NUL content: {path}"
    assert len(raw) <= 500_000, f"oversize: {path}"
    manifest.append({"path": path.relative_to(root).as_posix(), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
assert sum(p["bytes"] for p in manifest) <= 2_000_000
assert (root / "SKILL.md").is_file()
print(json.dumps({"file_count": len(files), "bytes": sum(p["bytes"] for p in manifest), "utf8": True, "symlinks": False, "files": manifest}, indent=2))
