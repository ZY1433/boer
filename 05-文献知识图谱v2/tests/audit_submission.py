"""Check the official text-only packaging limits, entrypoint and resource links."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "submission"


def main():
    entries = list(BUNDLE.rglob("*"))
    assert all(not p.is_symlink() for p in entries), "symlinks are not allowed"
    files = [p for p in entries if p.is_file()]
    assert len(files) <= 50, "too many files"
    total = 0
    for path in files:
        raw = path.read_bytes()
        raw.decode("utf-8")
        assert b"\x00" not in raw, f"binary content: {path}"
        assert len(raw) <= 500_000, f"oversize file: {path}"
        total += len(raw)
        if path.suffix == ".md":
            for link in re.findall(r"\]\(([^)]+)\)", raw.decode("utf-8")):
                if "://" not in link and not link.startswith("#"):
                    target = (path.parent / link.split("#")[0]).resolve()
                    assert target.is_relative_to(BUNDLE.resolve()) and target.is_file(), f"broken link: {path}: {link}"
    assert total <= 2_000_000, "bundle exceeds total limit"
    skill = (BUNDLE / "SKILL.md").read_text(encoding="utf-8")
    front = skill.split("---", 2)[1]
    assert re.search(r"^name: [a-z0-9-]{1,63}$", front, re.M)
    assert re.search(r"^description: .+", front, re.M)
    print(f"PASS: {len(files)} UTF-8 text files; {total} bytes; no symlinks; valid local resource links")


if __name__ == "__main__":
    main()
