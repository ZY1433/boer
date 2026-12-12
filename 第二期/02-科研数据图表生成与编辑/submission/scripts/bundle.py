"""Bind all companion artifacts to one export, including local replay scripts."""
import hashlib
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seal(folder, details):
    paths = [p for p in folder.iterdir() if p.is_file() and p.name != "checks.json"]
    paths.extend((folder / "replay").glob("*.py"))
    details["artifacts"] = {p.relative_to(folder).as_posix(): digest(p) for p in sorted(paths)}
    (folder / "checks.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def verify_bundle(folder, required=()):
    folder = Path(folder).resolve()
    report = json.loads((folder / "checks.json").read_text(encoding="utf-8-sig"))
    artifacts = report["artifacts"]
    for name in required:
        if name not in artifacts:
            raise ValueError("Not recorded in checks.json: " + name)
    for name, expected in artifacts.items():
        path = (folder / name).resolve()
        path.relative_to(folder)
        if not path.is_file() or digest(path) != expected:
            raise ValueError(f"Artifact changed after verification: {path}")
    return report
