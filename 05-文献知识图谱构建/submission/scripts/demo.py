#!/usr/bin/env python3
"""Run the bundled SYNTHETIC interface example, never a formal case."""
import argparse
from pathlib import Path
from evidence_graph import read, write, prepare, build, query, export, finalize, inspect_case


def demo(out):
    out = Path(out)
    sample = read(Path(__file__).resolve().parents[1] / "references" / "synthetic-example.json")
    inputs, work, results = out / "input", out / "work", out / "output"
    write(inputs / "case.json", sample["case"])
    write(inputs / "corpus-manifest.json", sample["manifest"])
    (inputs / "task.md").write_text(sample["notice"], encoding="utf-8")
    for name, material in sample["materials"].items():
        write(inputs / name, material)
    inspect_case(inputs / "case.json", inputs / "task.md", results / "result.json")
    corpus = prepare(inputs, sample["spec"])
    write(work / "source-map.json", sample["spec"])
    write(work / "corpus.json", corpus)
    write(work / "extraction.json", sample["extraction"])
    write(work / "requests.json", sample["requests"])
    write(work / "payload.json", sample["payload"])
    graph = build(corpus, sample["extraction"])
    write(work / "graph.json", graph)
    queries = [query(graph, r, inputs) for r in sample["requests"]]
    write(results / "queries.json", queries)
    export(graph, results)
    write(results / "result.json", finalize(sample["case"], graph, queries, sample["payload"], results / "workflow.json", inputs))
    print(f"SYNTHETIC ONLY: {len(graph['nodes'])} nodes, {len(graph['edges'])} edges, {len(queries)} queries; {results}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    demo(parser.parse_args().out)
