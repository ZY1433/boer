"""Run the synthetic example through the actual CLI, outside the submission package."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--run-dir", required=True, help="Fresh directory for work and actual generated example outputs")
args = parser.parse_args()
run = Path(args.run_dir).resolve()
work, output = run / "work", run / "output"
tool = ROOT / "submission/scripts/evidence.py"
commands = [
    ["init", "--case", ROOT / "examples/case.json", "--task", ROOT / "examples/task.md", "--work", work, "--output", output],
    ["index", "--work", work, "--source", ROOT / "examples/materials/config.toml", "--source", ROOT / "examples/materials/notes.md"],
    ["compose", "--work", work, "--output", output, "--ledger", ROOT / "examples/ledger.json", "--contract-values", ROOT / "examples/contract-values.json"],
    ["check", "--work", work, "--output", output],
]
traces = []
for command in commands:
    command = [sys.executable, "-B", "-X", "utf8", str(tool), *map(str, command)]
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=60)
    traces.append({"command": command, "exit_code": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr})
    if completed.returncode:
        print(completed.stderr or completed.stdout)
        raise SystemExit(completed.returncode)
run.mkdir(parents=True, exist_ok=True)
(run / "cli-trace.json").write_text(json.dumps(traces, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"example_only": True, "commands": len(traces), "output": str(output), "status": json.loads((output / "result.json").read_text(encoding="utf-8"))["status"]}))
