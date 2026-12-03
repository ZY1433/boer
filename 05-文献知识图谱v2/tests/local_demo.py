"""Execute the complete synthetic CLI flow, including an incremental update."""
import csv
import json
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "submission/scripts/evidence_graph.py"
EXAMPLES = ROOT / "submission/examples"
OUT = ROOT / ".tmp/demo"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    receipt = {"notice": "SYNTHETIC local invocation only; not a formal evaluation", "python": platform.python_version(), "commands": []}

    def run(*args):
        command = [sys.executable, "-B", str(SCRIPT)] + [str(a) for a in args]
        start = time.perf_counter()
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        receipt["commands"].append({"argv": command, "exit_code": proc.returncode,
                                    "seconds": round(time.perf_counter() - start, 4), "stdout": proc.stdout.strip(), "stderr": proc.stderr.strip()})
        save(OUT / "run-receipt.json", receipt)
        if proc.returncode:
            raise RuntimeError(proc.stderr)
        print(proc.stdout.strip())

    run("catalog", "--corpus", EXAMPLES / "corpus.json", "--source-root", EXAMPLES, "--out", OUT / "paragraphs.json")
    corpus = load(EXAMPLES / "corpus.json")
    records = load(EXAMPLES / "records.json")
    save(OUT / "corpus-initial.json", dict(corpus, sources=corpus["sources"][:1]))
    save(OUT / "records-initial.json", {"nodes": records["nodes"][:3], "edges": records["edges"][:2]})
    run("build", "--corpus", OUT / "corpus-initial.json", "--records", OUT / "records-initial.json",
        "--source-root", EXAMPLES, "--out", OUT / "graph-initial.json")
    run("build", "--corpus", EXAMPLES / "corpus.json", "--records", EXAMPLES / "records.json", "--source-root", EXAMPLES,
        "--base", OUT / "graph-initial.json", "--out", OUT / "graph.json")
    run("query", "--graph", OUT / "graph.json", "--specs", EXAMPLES / "queries.json", "--out", OUT / "queries.json")
    run("export", "--graph", OUT / "graph.json", "--out-dir", OUT)
    run("finalize", "--case", EXAMPLES / "case.json", "--graph", OUT / "graph.json", "--queries", OUT / "queries.json",
        "--answers", EXAMPLES / "answers.json", "--out", OUT / "result.json")
    run("build", "--corpus", EXAMPLES / "corpus.json", "--records", EXAMPLES / "records.json", "--source-root", EXAMPLES,
        "--base", OUT / "graph.json", "--out", OUT / "graph-repeated.json")
    graph = load(OUT / "graph.json")
    queries = load(OUT / "queries.json")
    final = load(OUT / "result.json")
    assert graph == load(OUT / "graph-repeated.json"), "Repeat changed graph"
    assert len(graph["nodes"]) == 5 and len(graph["edges"]) == 5
    assert graph["redirects"] == {"m-b": "m-a", "y-b": "y-a"}
    assert len(graph["change_records"]) == 2
    assert [q["status"] for q in queries["results"]] == ["ok", "ok", "ok", "no_result"]
    assert set(load(EXAMPLES / "case.json")["output_contract"]["required"]) <= set(final)
    for kind in ("nodes", "edges"):
        with (OUT / (kind + ".csv")).open(encoding="utf-8", newline="") as handle:
            assert len(list(csv.DictReader(handle))) == len(graph[kind])
    receipt["observed"] = {"nodes": len(graph["nodes"]), "edges": len(graph["edges"]), "revisions": len(graph["change_records"]),
                           "queries": len(queries["results"]), "query_statuses": [q["status"] for q in queries["results"]],
                           "idempotent": True, "case_id": final["case_id"], "source_hashes": {s["id"]: s["sha256"] for s in graph["sources"]}}
    save(OUT / "run-receipt.json", receipt)
    print(json.dumps(receipt["observed"], ensure_ascii=False))
    print("Synthetic invocation receipt: " + str(OUT / "run-receipt.json"))


if __name__ == "__main__":
    main()
