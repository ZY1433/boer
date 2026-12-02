"""Validate the exact text-only Harbor submission directory without modifying it."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "submission"
files = sorted(p for p in root.rglob("*") if p.is_file())
assert (root / "SKILL.md").is_file()
assert len(files) <= 50, "Too many files"
assert not any(p.is_symlink() for p in root.rglob("*")), "Symlink not allowed"
sizes = []
for path in files:
    data = path.read_bytes()
    assert len(data) <= 500_000, f"Oversized file: {path}"
    data.decode("utf-8")
    assert b"\x00" not in data, f"Binary file: {path}"
    sizes.append(len(data))
assert sum(sizes) <= 2_000_000, "Bundle too large"
print(json.dumps({"files": len(files), "bytes": sum(sizes), "utf8_text_only": True,
                  "paths": [str(p.relative_to(root)) for p in files]}, ensure_ascii=False, indent=2))
