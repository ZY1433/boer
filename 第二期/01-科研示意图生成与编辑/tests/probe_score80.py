"""Probe the public release on synthetic optical examples. No leaderboard score is estimated.

Use a fresh output directory. Optionally pass --peer SCRIPT PYTHON for the
small-mouse 490bae8 comparison. See the accompanying report for reproduction.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import fitz
from lxml import etree as ET
from PIL import Image

PEER_BLOB = "57b3cd5ee3f16b88f8a6b976a46607d8b4ce23bd"


def pdf_text(out):
    with fitz.open(out / "figure.pdf") as doc:
        return doc[0].get_text().splitlines()


def peer_size(root, chain, script, python):
    """Compare label sizes at equal print width, without altering the peer's PDF."""
    raw = script.read_bytes()
    if hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() != PEER_BLOB:
        raise ValueError("peer source differs from the pinned Git blob")
    ref = "input/chain.txt line 1"
    model = {
        "title": chain["title"],
        "nodes": [{"id": n["id"], "label": n["lines"][0], "source": ref} for n in chain["nodes"]],
        "edges": [{"from": e["from"], "to": e["to"], "kind": "flow", "source": ref} for e in chain["edges"]],
    }
    dest = root / "peer"
    proc = subprocess.run(
        [python.resolve(), "-B", script.resolve(), save(root / "peer.json", model), dest],
        cwd=root,
        env=dict(os.environ, MPLCONFIGDIR=str(root / "mpl-cache"), PYTHONUTF8="1"),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    if proc.returncode:
        raise ValueError(proc.stderr[-1200:])
    return sizes(dest, chain)


def sizes(dest, plan):
    labels = {node["lines"][0] for node in plan["nodes"]}
    with fitz.open(dest / "figure.pdf") as pdf, Image.open(dest / "figure.png") as raster:
        page = pdf[0]
        width = page.rect.width * 25.4 / 72
        spans = [
            s for b in page.get_text("dict")["blocks"] for line in b.get("lines", []) for s in line["spans"]
        ]
        nodes = [g for g in spans if g["text"].strip() in labels]
        assert sorted(g["text"].strip() for g in nodes) == sorted(labels)
        scale = plan["width_mm"] / width
        minimum = min(s["size"] for s in nodes)
        return {
            "width_mm": round(width, 2),
            "height_mm": round(page.rect.height * 25.4 / 72, 2),
            "png_dpi": round(raster.info["dpi"][0]),
            "minimum_label_pt": round(minimum, 2),
            "target_width_mm": plan["width_mm"],
            "pt_at_target": round(minimum * scale, 2),
            "nodes_below_threshold_at_target": sum(s["size"] * scale < plan["min_font_pt"] for s in nodes),
        }


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_observations(rows):
    """Fail on regressions in a candidate, while allowing the same probes on older baselines."""
    rejected = {
        "mistyped_entity", "wrong_visible_entity", "duplicate_colors", "legend_recolored",
        "wrong_sign", "wrong_sign_bound", "wrong_visible_category", "wrong_bar_height",
        "wrong_edit_target", "first_failure",
    }
    for key, row in rows.items():
        if key == "peer":
            continue
        if key in rejected:
            assert row["exit"] != 0 and (row.get("status") == "partial" or row.get("export") == "failed"), key
        else:
            assert row["exit"] == 0 and row["status"] == "complete" and row["layout"] == "checked", key
        if key.startswith("auto_"):
            assert row["nodes_below_threshold_at_target"] == 0, key
            assert abs(row["width_mm"] - row["target_width_mm"]) < 0.1 and row["png_dpi"] == 300, key
            assert row["connections"] == int(key.split("_")[1]) - 1, key
    assert "positive" in rows["first_failure"]["diagnosis"]
    assert "requested visible title" in rows["wrong_edit_target"]["diagnosis"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submission", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--peer", nargs=2, type=Path, metavar=("SCRIPT", "PYTHON"))
    parser.add_argument("--check", action="store_true", help="enforce candidate acceptance criteria")
    args = parser.parse_args()
    root = args.out.resolve()
    src = args.submission.resolve()
    root.mkdir(parents=True, exist_ok=False)
    inputs = root / "input"
    shutil.copytree(src / "examples", inputs)
    scripts = src / "scripts"
    rows = {}

    def call(name, *args):
        return subprocess.run(
            [sys.executable, "-B", str(scripts / name), *map(str, args)],
            cwd=root,
            env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )

    def run(label, recipe, mode="build", dpi=300, target=None):
        dest = root / (target or label)
        spec = {"case_id": recipe["case_id"], "output_contract": ["status", "editable_file", "pdf", "png"]}
        if mode == "edit":
            spec["task"] = (inputs / "request.txt").read_text(encoding="utf-8")
        case_path = save(inputs / (label + "-case.json"), spec)
        manifest = {
            "dpi": dpi,
            "partial": {"status": "partial"},
            "result": {
                "status": "complete",
                "editable_file": {"$file": "svg"},
                "pdf": {"$file": "pdf"},
                "png": {"$file": "png"},
            },
        }
        proc = call(
            "deliver.py",
            mode,
            case_path,
            save(root / (label + ".json"), recipe),
            save(root / (label + "-delivery.json"), manifest),
            dest,
        )
        result_path = dest / "result.json"
        row = {
            "exit": proc.returncode,
            "status": read(result_path).get("status") if result_path.is_file() else None,
        }
        if proc.returncode:
            errors = [
                s
                for s in proc.stderr.splitlines()
                if s.startswith(("figure:", "export.py: error:", "delivery:"))
            ]
            row["diagnosis"] = (errors or proc.stderr.splitlines())[0].replace(str(root), "<work>")[:235]
        if (dest / "export-check.json").is_file():
            report = read(dest / "export-check.json")
            row["layout"] = report.get("layout", {}).get("status")
            row["backend"] = report.get("backend")
            row["connections"] = report.get("native_connections_checked")
        rows[label] = row
        return dest

    def perturb(label, model, source, xpath, attr, replacement):
        svg = ET.parse(str(source / "figure.svg"))
        matches = svg.xpath(xpath)
        assert len(matches) == 1, (label, len(matches))
        before = matches[0].text if attr == "#text" else matches[0].get(attr)
        assert before and before != replacement
        if attr == "#text":
            matches[0].text = replacement
        else:
            matches[0].set(attr, replacement)
        svg_path = inputs / (label + ".svg")
        svg.write(str(svg_path), encoding="utf-8", xml_declaration=True)
        case = save(root / (label + ".json"), model)
        out = root / label
        proc = call("export.py", svg_path, out, "--recipe", case, "--sources", inputs, "--dpi", "300")
        report = read(out / "export-check.json")
        rows[label] = {
            "exit": proc.returncode,
            "export": report["status"],
            "connection_error": report.get("connection_error"),
            "layout": report.get("layout", {}).get("status"),
        }
        rows[label].update(before=before, after=replacement)
        if proc.returncode == 0 and attr == "#text":
            rows[label].update(
                before_count_in_pdf=pdf_text(out).count(before),
                after_count_in_pdf=pdf_text(out).count(replacement),
            )

    # Test both authoring-time errors and mutations after a correct build.
    bench = read(inputs / "bench.json")
    original = run("control", bench)
    assert rows["control"]["status"] == "complete"
    assert "Detector" in pdf_text(original)
    perturb("wrong_visible_entity", bench, original, "//*[@id='detector.text.1']", "#text", "Detecotr")
    changed = deepcopy(bench)
    changed["nodes"][2]["lines"] = ["Detecotr"]
    out = run("mistyped_entity", changed)
    if (out / "figure.pdf").is_file():
        rows["mistyped_entity"]["rendered_typo"] = "Detecotr" in pdf_text(out)
    changed = deepcopy(bench)
    changed["palette"]["Source"] = changed["palette"]["Specimen"]
    dupe = run("duplicate_colors", changed)
    if (dupe / "figure.svg").is_file():
        tree = ET.parse(str(dupe / "figure.svg"))
        colors = tree.xpath("//*[@id='layer-legend']//*[local-name()='rect']/@fill")
        rows["duplicate_colors"].update(legend_categories=len(colors), distinct_colors=len(set(colors)))
    perturb(
        "legend_recolored",
        bench,
        original,
        "//*[@id='layer-legend']/*[1]/*[local-name()='rect']",
        "fill",
        "#cbd9f2",
    )

    # Contrast term checks on prose with a second, structured source for the very same relation.
    (inputs / "switch.txt").write_text("The switch inhibits the lamp.", encoding="utf-8")
    edge = {
        "id": "command",
        "from": "sender",
        "to": "lamp",
        "kind": "inhibit",
        "label": "inhibits",
        "refs": ["mode"],
        "evidence_terms": {"ref": "mode", "from": ["switch"], "to": ["lamp"], "label": ["inhibits"]},
    }
    model = {
        "case_id": "switch",
        "title": "Lamp control",
        "layout": "topology",
        "font": "Helvetica",
        "width_mm": 150,
        "sources": {
            "mode": {"file": "switch.txt", "lines": [1, 1], "quote": "The switch inhibits the lamp."}
        },
        "nodes": [
            {"id": "sender", "lines": ["Switch"], "refs": ["mode"]},
            {"id": "lamp", "lines": ["Lamp"], "refs": ["mode"]},
        ],
        "edges": [edge],
    }
    correct = run("correct_sign", model)
    assert rows["correct_sign"]["status"] == "complete"
    assert ET.parse(str(correct / "figure.svg")).xpath("//*[@id='command']/*[local-name()='line']")
    edge["kind"] = "activate"
    out = run("wrong_sign", model)
    if (out / "figure.svg").is_file():
        tree = ET.parse(str(out / "figure.svg"))
        rows["wrong_sign"].update(
            arrowheads=len(tree.xpath("//*[@id='command']/*[local-name()='polygon']")),
            visible_label=tree.xpath("string(//*[@id='command']/*[local-name()='text'])"),
        )
    edge["kind"] = "inhibit"
    (inputs / "relations.csv").write_text(
        "id,from,to,kind,label\ncommand,sender,lamp,inhibit,inhibits\n", encoding="utf-8"
    )
    bound = deepcopy(model)
    bound["sources"]["row"] = {"file": "relations.csv", "select": ["id", "command"]}
    relation = bound["edges"][0]
    relation["refs"].append("row")
    relation["evidence_row"] = {"ref": "row", "columns": {k: k for k in ["from", "to", "kind", "label"]}}
    run("correct_sign_bound", bound)
    assert rows["correct_sign_bound"]["status"] == "complete"
    relation["kind"] = "activate"
    run("wrong_sign_bound", bound)
    # Change only the on-screen tick or only the bar height, never the CSV.
    (inputs / "control.csv").write_text("mode,signal\nIdle,2\nActive,7\n", encoding="utf-8")
    model["panels"] = [
        {
            "figure": {"type": "chart", "panel_label": "b"},
            "chart": {
                "data_file": "control.csv",
                "kind": "bar",
                "x": "mode",
                "y": ["signal"],
                "xlabel": "Mode",
                "ylabel": "Signal",
            },
        }
    ]
    out = run("panel_control", model)
    assert pdf_text(out).count("Idle") == pdf_text(out).count("Active") == 1
    perturb(
        "wrong_visible_category",
        model,
        out,
        "//*[@data-category='Idle']/*[local-name()='text' and text()='Idle']",
        "#text",
        "Active",
    )
    perturb(
        "wrong_bar_height", model, out, "//*[@data-category='Idle']/*[local-name()='rect']", "height", "100"
    )
    # Both edit recipes cite the same request. Only one touches the requested object.
    shutil.copyfile(out / "figure.svg", inputs / "to-edit.svg")
    (inputs / "request.txt").write_text(
        "Change the title to 'Lamp test'. Keep all category labels intact.", encoding="utf-8"
    )
    edit = {
        "case_id": "edit",
        "original": "to-edit.svg",
        "sources": {"req": {"file": "request.txt", "lines": [1, 1]}},
        "changes": [
            {
                "xpath": "//*[@data-category='Idle']/s:text[text()='Idle']",
                "field": "#text",
                "before": "Idle",
                "after": "Other",
                "refs": ["req"],
            }
        ],
    }
    for name in ("wrong_edit_target", "correct_edit_target"):
        if name == "correct_edit_target":
            edit["changes"][0].update(
                xpath="//s:text[text()='Lamp control']", before="Lamp control", after="Lamp test"
            )
        edited = run(name, edit, "edit")
        if (edited / "figure.pdf").is_file():
            words = pdf_text(edited)
            rows[name].update(
                requested_title_present="Lamp test" in words,
                original_labels_unchanged=words.count("Idle") == words.count("Active") == 1,
            )
    assert (
        rows["correct_edit_target"]["requested_title_present"]
        and rows["correct_edit_target"]["original_labels_unchanged"]
    )

    # Chain length and physical width are varied independently.
    labels = ["Lamp", "Filter", "Sample", "Detector", "Display"]
    (inputs / "chain.txt").write_text(
        "Then follows the optical signal path: " + " to ".join(labels) + ".", encoding="utf-8"
    )
    chain = {
        "case_id": "print",
        "title": "Optical signal path",
        "layout": "topology",
        "width_mm": 85,
        "min_font_pt": 6.5,
        "font": "Helvetica",
        "sources": {"path": {"file": "chain.txt", "lines": [1, 1]}},
        "nodes": [{"id": k, "lines": [k], "refs": ["path"]} for k in labels],
        "edges": [
            {"id": f"step{i}", "from": a, "to": b, "kind": "flow", "refs": ["path"]}
            for i, (a, b) in enumerate(zip(labels, labels[1:]))
        ],
    }

    def measure(name, plan):
        out = run(name, plan)
        if (out / "figure.pdf").is_file():
            rows[name].update(sizes(out, plan))

    for mm in (85, 170):
        for n in range(2, 6):
            measure(
                f"auto_{n}_{mm}mm",
                dict(chain, width_mm=mm, nodes=chain["nodes"][:n], edges=chain["edges"][: n - 1]),
            )
    if args.peer:
        rows["peer"] = peer_size(root, chain, *args.peer)
    folded = deepcopy(chain)
    folded.pop("layout")
    folded["canvas"] = [450, 230]
    for n, (x, y) in zip(folded["nodes"], [(15, 45), (170, 45), (325, 45), (325, 160), (170, 160)]):
        n["box"] = [x, y, 110, 48]
    folded["groups"] = [
        {"id": "scheme", "label": "Optical signal path", "box": [4, 4, 442, 222], "refs": ["path"]}
    ]
    for n in folded["nodes"]:
        n["group"] = "scheme"
    measure("folded_85mm", folded)
    tight = deepcopy(folded)
    # Preserve the aspect ratio of the five-node auto layout in ddf44c4.
    height = 570 * 165 / 1508
    tight["canvas"] = [570, height]
    tight["groups"][0]["box"] = [2, 2, 566, height - 4]
    for i, n in enumerate(tight["nodes"]):
        n["box"] = [13 + 114 * i, 30, 88, 27]
    measure("tight_85mm", tight)

    # The directory protection should not be mistaken for a geometry failure.
    work = run("first_failure", bench, dpi=0)
    run("same_dir_retry", bench, dpi=300, target=work.name)
    run("new_dir_retry", bench, dpi=300)
    save(root / "findings.json", rows)
    if args.check:
        check_observations(rows)
    print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
