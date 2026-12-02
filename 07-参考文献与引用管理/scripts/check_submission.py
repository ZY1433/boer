"""Check Harbor package constraints without modifying the package."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "submission"
files = []
for path in root.rglob("*"):
    if path.is_symlink():
        raise SystemExit(f"Symlink forbidden: {path}")
    if not path.is_file():
        continue
    data = path.read_bytes()
    data.decode("utf-8")
    if b"\x00" in data or len(data) > 500_000:
        raise SystemExit(f"Non-text or oversized: {path}")
    files.append({"path": path.relative_to(root).as_posix(), "bytes": len(data),
                  "sha256": hashlib.sha256(data).hexdigest()})
total = sum(item["bytes"] for item in files)
assert (root / "SKILL.md").is_file(), "Missing SKILL.md"
assert len(files) <= 50, "More than 50 files"
assert total <= 2_000_000, "Package larger than 2MB"
print(json.dumps({"status": "pass", "file_count": len(files), "total_bytes": total, "files": files},
                 ensure_ascii=False, indent=2))
