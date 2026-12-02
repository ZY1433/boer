"""Execute the documented CLI chain against the explicitly synthetic fixture."""
import json
import argparse
import subprocess
import sys
from pathlib import Path

project = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project / "submission/scripts"))
from evidence_graph import read, write

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--run-root", type=Path, default=project / "tests/synthetic-reference-run")
parser.add_argument("--report", type=Path, default=project / "tests/cli-reference-verification.json")
options = parser.parse_args()
root = options.run_root
script = project / "submission/scripts/evidence_graph.py"
commands = [
    ["inspect", "--case", root / "input/case.json", "--task", root / "input/task.md", "--out", root / "cli-output/result.json"],
    ["prepare", "--input-root", root / "input", "--spec", root / "work/source-map.json", "--out", root / "cli-work/corpus.json"],
    ["build", "--corpus", root / "cli-work/corpus.json", "--extraction", root / "work/extraction.json", "--out", root / "cli-work/graph.json"],
    ["validate", "--graph", root / "cli-work/graph.json"],
    ["verify-sources", "--graph", root / "cli-work/graph.json", "--input-root", root / "input", "--out", root / "cli-work/source-verification.json"],
    ["query", "--graph", root / "cli-work/graph.json", "--input-root", root / "input", "--requests", root / "work/requests.json", "--out", root / "cli-output/queries.json"],
    ["export", "--graph", root / "cli-work/graph.json", "--out", root / "cli-output"],
    ["finalize", "--case", root / "input/case.json", "--graph", root / "cli-work/graph.json", "--input-root", root / "input", "--queries", root / "cli-output/queries.json", "--payload", root / "work/payload.json", "--out", root / "cli-output/result.json"]
]
trace = []
for args in commands:
    command = [sys.executable, "-X", "utf8", "-B", str(script)] + [str(x) for x in args]
    result = subprocess.run(command, capture_output=True, encoding="utf-8")
    trace.append({"command":command,"returncode":result.returncode,"stdout":result.stdout,"stderr":result.stderr})
    print(args[0], result.returncode)
    if result.returncode:
        raise RuntimeError(result.stderr)
graph = read(root / "cli-output/graph.json")
import jsonschema  # Development verification only; not a submission dependency.
jsonschema.Draft202012Validator.check_schema(read(project / "submission/references/graph.schema.json"))
jsonschema.Draft202012Validator(read(project / "submission/references/graph.schema.json")).validate(graph)
queries = read(root / "cli-output/queries.json")
files = list((project / "submission").rglob("*"))
files = [p for p in files if p.is_file()]
assert len(files) <= 50
assert not any(p.is_symlink() for p in files)
assert max(p.stat().st_size for p in files) <= 500_000
assert sum(p.stat().st_size for p in files) <= 2_000_000
for p in files:
    p.read_text(encoding="utf-8")
report = {"notice":"SYNTHETIC ONLY, not official score or benchmark", "python":sys.version,
          "cli_trace":trace,"schema_validation":"passed with installed jsonschema (development only)",
          "query_results":[{"kind":q["request"]["kind"],"status":q["status"],"nodes":len(q["subgraph"]["nodes"]),"edges":len(q["subgraph"]["edges"]),"evidence":len(q["evidence"]),"source_verification":q["source_verification"]["status"]} for q in queries],
          "package":{"file_count":len(files),"total_bytes":sum(p.stat().st_size for p in files),"max_file_bytes":max(p.stat().st_size for p in files),"utf8":True,"symlinks":False}}
write(options.report, report)
print(json.dumps({"schema":"passed", "package":report["package"], "queries":report["query_results"]}, ensure_ascii=False, indent=2))
