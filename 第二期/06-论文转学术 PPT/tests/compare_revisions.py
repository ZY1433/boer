"""Paired build checks from the same synthetic paper and two public source PDFs."""
import argparse
import copy
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from pptx import Presentation
from paper_benchmark import ATTENTION, RESNET, RESNET_SHA, DIGESTS, adapters, crop_figure, sha, templates, write

ROOT = Path(__file__).resolve().parents[1]


def variants(plans):
    def change(name, kind, edit, expected):
        p = copy.deepcopy(plans[kind])
        edit(p)
        return name, p, expected

    def swap_models(p):
        series = p["slides"][1]["blocks"][1]["series"]
        series[0]["name"], series[1]["name"] = series[1]["name"], series[0]["name"]

    def swap_cells(p):
        rows = p["slides"][2]["blocks"][1]["rows"]
        rows[1][1], rows[2][1] = rows[2][1], rows[1][1]

    yield from ((k, v, None) for k,v in plans.items())
    yield change("swap_language", "attention", lambda p: p["slides"][1]["blocks"][1]["categories"].reverse(),
                 "axis mismatch")
    yield change("swap_model", "attention", swap_models, "axis mismatch")
    yield change("reverse_resnet", "resnet", lambda p: p["slides"][1]["title"].update(
        text="加深网络使两种模型的错误率都下降"), "mixed change")
    yield change("reverse_time", "example", lambda p: p["slides"][1]["title"].update(
        text="Median error rose from 12 ms to 18 ms"), "reversed")
    yield change("swap_cells", "example", swap_cells, "expected 18ms")
    yield change("invent_notes", "example", lambda p: p["slides"][1].update(
        notes="Median error reached 120 ms in 40 sensors."), "number/unit")
    yield change("white_crop", "example", lambda p: p["evidence"]["figure"].update(
        crop=[.075,.65,.68,.85]), "blank")
    yield change("wrong_unit", "example", lambda p: p["slides"][1]["title"].update(
        text="Median error fell from 18 ms to 12 s"), "number/unit")
    yield change("fake_quote", "example", lambda p: p["evidence"]["result"].update(
        quote="median error rose from 12 ms to 18 ms after alignment."), "quote absent")


def permutations(plan):
    chart = plan["slides"][1]["blocks"][1]
    def bindings(block):
        return {(s["name"], cat): pt["value"] for s in block["series"]
                for cat, pt in zip(block["categories"], s["points"], strict=True)}
    gold = bindings(chart)
    for order in itertools.permutations([pt for s in chart["series"] for pt in s["points"]]):
        for reverse_rows, reverse_cols in itertools.product((False, True), repeat=2):
            variant = copy.deepcopy(plan)
            c = variant["slides"][1]["blocks"][1]
            if reverse_rows:
                c["series"].reverse()
            if reverse_cols:
                c["categories"].reverse()
            for i, series in enumerate(c["series"]):
                series["points"] = list(order[2*i:2*i+2])
            yield variant, bindings(c), bindings(c) != gold


def worker(version, package, root):
    sys.path.insert(0, str(package/"scripts"))
    from sources import read
    from deck import build
    from result import install
    folder = root/version
    folder.mkdir()
    plans = read(root/"plans.json")
    path = folder/"plan.json"
    result = {"scripts": {p.name: sha(p) for p in sorted((package/"scripts").glob("*.py"))},
              "cases": {}, "charts": {}}
    for name, plan, expected in variants(plans):
        write(path, plan)
        out = folder/name
        try:
            build(path, out)
        except ValueError as exc:
            if not expected or expected not in str(exc):
                raise
            result["cases"][name] = {"blocked": True, "reason": str(exc)}
        else:
            assert len(Presentation(out/"presentation.pptx").slides) == 3
            result["cases"][name] = {"blocked": False}
    write(folder/"case-b.json", {"case_id": "B", "output_contract": {"required_fields": ["status", "main_result"]}})
    write(folder/"draft.json", {"case_id": "B", "status": "partial", "main_result": {"path": "presentation.pptx"}})
    try:
        install(folder/"case-b.json", folder/"draft.json", folder/"example", ["presentation.pptx", "evidence.json"])
        result["case_mismatch_blocked"] = False
    except ValueError as exc:
        if "case_id" not in str(exc):
            raise
        result["case_mismatch_blocked"] = True
    write(folder/"report.json", result)
    print(version, [name for name,row in result["cases"].items() if row["blocked"]], flush=True)
    for paper in ("attention", "resnet"):
        counts = dict(wrong=0, blocked_wrong=0, valid=0, blocked_valid=0)
        for i, (plan, wanted, bad) in enumerate(permutations(plans[paper])):
            write(path, plan)
            counts["wrong" if bad else "valid"] += 1
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                out = Path(tmp)
                try:
                    build(path, out)
                except ValueError as exc:
                    if "axis mismatch" not in str(exc):
                        raise
                    counts["blocked_wrong" if bad else "blocked_valid"] += 1
                else:
                    page = Presentation(out/"presentation.pptx").slides[1]
                    chart = next(s.chart for s in page.shapes if s.has_chart)
                    got = {(s.name, c.label): v for s in chart.series
                           for c,v in zip(chart.plots[0].categories, s.values, strict=True)}
                    if got != wanted:
                        raise ValueError(f"Chart round-trip mismatch {paper}/{i}")
        result["charts"][paper] = counts
        write(folder/"report.json", result)
        print(version, paper, counts, flush=True)


def run(baseline, papers, root):
    root.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(baseline/"examples"))
    from make_example import generate
    generate(root/"src")
    p = json.loads((root/"src"/"plan.json").read_text(encoding="utf8"))
    for obj in [p["template"], *p["sources"].values()]:
        obj["path"] = str(root/"src"/obj["path"])
    plans = {"example": p}
    template, _ = templates(root)
    for key, spec, digest in (("resnet", RESNET, RESNET_SHA), ("attention", ATTENTION, DIGESTS["paper"])):
        paper = papers/(key+".pdf")
        if sha(paper) != digest:
            raise ValueError(f"unexpected {paper.name} revision")
        folder = root/key
        folder.mkdir()
        image, crop = crop_figure(paper, folder, spec)
        plans[key] = adapters(paper, template, image, crop, True, spec)["own"]
    write(root/"plans.json", plans)
    procs = [subprocess.Popen([sys.executable, "-B", __file__, "--baseline", package,
                              "--out", root, "--worker", name])
             for name, package in [("published", baseline), ("candidate", ROOT/"submission")]]
    if any([proc.wait() for proc in procs]):
        raise RuntimeError("a comparison worker failed")
    result = {key: json.loads((root/key/"report.json").read_text(encoding="utf8"))
              for key in ["published","candidate"]}
    write(root/"comparison.json", result)
    current = result["candidate"]
    assert sum(r["blocked"] for r in current["cases"].values()) == 9 and current["case_mismatch_blocked"]
    assert all(row == {"wrong": 92, "blocked_wrong": 92, "valid": 4, "blocked_valid": 0}
               for row in current["charts"].values())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--baseline", type=Path, required=True, help="published submission directory")
    cli.add_argument("--papers", type=Path, help="attention.pdf and resnet.pdf")
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--worker", choices=("published", "candidate"))
    args = cli.parse_args()
    if args.worker:
        worker(args.worker, args.baseline.resolve(), args.out.resolve())
    else:
        run(args.baseline.resolve(), args.papers.resolve(), args.out.resolve())
