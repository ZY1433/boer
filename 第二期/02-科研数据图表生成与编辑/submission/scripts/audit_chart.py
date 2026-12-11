"""Independently replay a delivered chart against its source files and inspect the final SVG."""
import argparse
from pathlib import Path
import tempfile

from chart import build, digest, load_json, verify_svg, write_json


def audit(bundle, source_root):
    bundle = bundle.resolve()
    previous = load_json(bundle / "mapping.json")
    for panel in previous:
        path = (source_root / panel["source"]).resolve()
        path.relative_to(source_root.resolve())
        if digest(path) != panel["sha256"]:
            raise ValueError(f"Source version changed: {panel['source']}")
    with tempfile.TemporaryDirectory() as scratch:
        rerun = Path(scratch)
        build(bundle / "spec.json", source_root, rerun)
        expected = load_json(rerun / "mapping.json")
        if expected != previous:
            raise ValueError("Row mapping or layout differs from an independent source reread and rebuild")
        count = verify_svg(bundle / "figure.svg", expected)
        if (rerun / "figure.svg").read_bytes() != (bundle / "figure.svg").read_bytes():
            raise ValueError("Final SVG differs from deterministic replay of the recipe")
        saved = load_json(bundle / "checks.json")
        for name in ("figure.png", "figure.pdf", "figure.svg", "spec.json", "mapping.json"):
            if digest(bundle / name) != saved["artifacts"][name]:
                raise ValueError(f"Artifact changed since export: {name}")
        return dict(status="pass", byte_identical_svg=True, verified_source_marks=count,
                    reread_sources=sorted({p["source"] for p in expected}),
                    svg_sha256=digest(bundle / "figure.svg"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--input", type=Path, default=Path("/input"))
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        result = audit(args.bundle, args.input)
    except (OSError, ValueError, KeyError, AttributeError) as error:
        result = dict(status="fail", error=str(error))
    if args.report:
        write_json(args.report, result)
    print(result)
    raise SystemExit(0 if result["status"] == "pass" else 1)
