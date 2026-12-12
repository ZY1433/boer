"""Compare one unpacked submission against 14 print and editing tasks, offline.

Supply network.svg, spectrum.svg and rotate.svg from the URLs below. Run without
--check for a descriptive baseline. The candidate must meet all expectations.
network.svg  https://upload.wikimedia.org/wikipedia/commons/e/e4/Artificial_neural_network.svg
spectrum.svg  https://upload.wikimedia.org/wikipedia/commons/c/cf/EM_Spectrum_Properties_edit.svg
rotate.svg  https://www.w3.org/TR/SVG11/images/coords/RotateScale.svg
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import fitz
from lxml import etree as ET
from PIL import Image

SOURCES = {
    "network": (
        "077c0f9983131f20dbe4f450555a5b0a4b80f20e728052f9f219231d378b2f0e",
        "tspan3018",
        "Latent",
        "text3012",
        85,
        8,
    ),
    "spectrum": (
        "37243d880291e44eb44d47d90d1447c880a43991cd04bb2be25c99a17c6f2876",
        "trsvg1",
        "Towers",
        "trsvg65",
        181,
        5,
    ),
    "rotate": (
        "be624e45c4e3865a119dae648b7898c9503aa58da498db2d48173f2307f9ee8e",
        None,
        "UVW (rotate)",
        None,
        120,
        6,
    ),
}
SVG = "{http://www.w3.org/2000/svg}"


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


REJECTIONS = {
    "moved_parent": "protected SVG",
    "changed_reference": "protected SVG",
    "csv_reverse": "direction or effect",
    "csv_wrong_sign": "direction or effect",
}


def matches(name, row):
    """Check artifacts and failure causes independently of a 'complete' flag."""
    if name in REJECTIONS:
        return row["exit"] != 0 and row["status"] == "partial" and REJECTIONS[name] in row.get("reason", "")
    if row["status"] != "complete" or row["exit"] or row.get("issues") != []:
        return False
    if not row["physical_pass"] or row["png_dpi"] != 120:
        return False
    if name in SOURCES:
        if not (row["new_text_found"] and row["other_xml_unchanged"]):
            return False
        if name == "spectrum":
            return row["switch_count"] == 57 and row["spectrum_colors"] > 10
        return True
    if name == "protected_clean":
        return row["new_text_found"]
    if name in {"csv_flow", "csv_inhibition"}:
        return row["correct_terminals"]
    if name in {"clear", "obstacle"}:
        return not row["clock_crossed"] and (name != "clear" or row["route_points"] == 2)
    if name in {"branch_85", "branch_170"}:
        return row["edges"] == 6
    raise ValueError(f"No test oracle for {name}")


def run(scripts, sources, work):
    work.mkdir(exist_ok=False, parents=True)
    tests = {}

    def deliver(name, mode, plan, width, minimum, contract=None, task="Use the supplied device specification."):
        root = work / name
        root.mkdir(exist_ok=True)
        case = {"case_id": name, "output_contract": ["status", "pdf", "png", "editable_file"]}
        if contract is not None:
            case["edit_contract"] = contract
        hand = {
            "result": {
                "status": "complete",
                "editable_file": {"$file": "svg"},
                "pdf": {"$file": "pdf"},
                "png": {"$file": "png"},
            },
            "partial": {"status": "partial"},
            "dpi": 120,
            "min_font_pt": minimum,
            "width_mm": width,
            "language": "en",
        }
        (root / "task.md").write_text(task, encoding="utf8")
        save(root / "case.json", case)
        save(root / "plan.json", dict(plan, case_id=name, width_mm=width, min_font_pt=minimum))
        save(root / "hand.json", hand)
        cmd = [
            sys.executable,
            "-B",
            str(scripts / "deliver.py"),
            mode,
            "case.json",
            "plan.json",
            "hand.json",
            "out",
        ]
        proc = subprocess.run(
            cmd,
            cwd=root,
            encoding="utf8",
            errors="replace",
            capture_output=True,
            timeout=120,
            env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"),
        )
        out = root / "out"
        result = read(out / "result.json")
        row = tests[name] = {"status": result["status"], "exit": proc.returncode}
        if (out / "export-check.json").exists():
            report = read(out / "export-check.json")
            row["backend"] = report.get("backend")
            row["issues"] = [i["kind"] for i in report.get("layout", {}).get("issues", [])]
        if proc.returncode:
            row["reason"] = next(
                (s for s in proc.stderr.splitlines() if s.startswith("figure:")),
                "not rendered or layout rejected",
            )[:240]
        else:
            assert result["case_id"] == name and result["status"] == "complete"
            for field in ("pdf", "png", "editable_file"):
                assert (out / result[field]).stat().st_size > 0
            with fitz.open(out / result["pdf"]) as doc:
                assert len(doc) == 1
                page = doc[0]
                spans = [
                    s
                    for b in page.get_text("dict")["blocks"]
                    for line in b.get("lines", [])
                    for s in line["spans"]
                    if s["text"].strip()
                ]
                row["width_mm"] = round(page.rect.width * 25.4 / 72, 2)
                row["minimum_pt"] = round(min(s["size"] for s in spans), 3)
                row["physical_pass"] = (
                    abs(row["width_mm"] - width) <= 0.05 and row["minimum_pt"] >= minimum - 0.02
                )
                if mode == "edit":
                    row["new_text_found"] = plan["changes"][0]["after"] in page.get_text()
            with Image.open(out / result["png"]) as im:
                row["png_dpi"] = round(im.info["dpi"][0])
                assert abs(im.width - row["width_mm"] * 120 / 25.4) < 2
        return out, row

    refs = {"req": {"file": "task.md", "lines": [1, 1]}}
    for name, (digest, key, new, keep, mm, minimum) in SOURCES.items():
        root = work / name
        root.mkdir()
        path = root / "input.svg"
        shutil.copyfile(sources / (name + ".svg"), path)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
        before = ET.parse(str(path), ET.XMLParser(resolve_entities=False, no_network=True))

        def node(tree):
            return tree.xpath("//*[@id=$k]", k=key)[0] if key else next(tree.iter(SVG + "text"))

        old = node(before).text
        selector = {"id": key} if key else {"xpath": "(//s:text)[1]"}
        rule = dict(selector, field="#text", before=old, after=new)
        preserve = {"id": keep} if keep else {"xpath": "(//s:text)[2]"}
        contract = {"required": [rule], "preserve": [preserve], "only_listed": True}
        edit = {"original": path.name, "sources": refs, "changes": [dict(rule, refs=["req"])]}
        out, row = deliver(
            name,
            "edit",
            edit,
            mm,
            minimum,
            contract,
            f"Rename {old.strip()} to {new} for the English diagram. Set final print width to {mm} mm. Keep all other drawing elements unchanged.",
        )
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
        if (out / "figure.svg").is_file():
            after = ET.parse(str(out / "figure.svg"), ET.XMLParser(resolve_entities=False, no_network=True))
            assert node(after).text == new
            row["switch_count"] = len(list(after.iter(SVG + "switch")))
            row["editable_text_count"] = len(list(after.iter(SVG + "text")))
            node(after).text = old
            for attr in ("width", "height", "viewBox"):
                if attr in before.getroot().attrib:
                    after.getroot().set(attr, before.getroot().get(attr))
                else:
                    after.getroot().attrib.pop(attr, None)
            row["other_xml_unchanged"] = ET.tostring(before, method="c14n") == ET.tostring(after, method="c14n")
        if name == "spectrum" and (out / "figure.png").is_file():
            with Image.open(out / "figure.png") as im:
                band = im.crop(
                    (
                        round(im.width * 315 / 675),
                        round(im.height * 240 / 400),
                        round(im.width * 450 / 675),
                        round(im.height * 255 / 400),
                    )
                ).convert("RGB")
                row["spectrum_colors"] = sum(
                    max(rgb) - min(rgb) > 64 for _, rgb in band.getcolors(maxcolors=band.width * band.height)
                )

    # A protected symbol has an inherited position and a shared definition.
    original = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
         width="100mm" height="45mm" viewBox="0 0 320 144">
      <defs><g id="symbol"><rect id="shared" width="24" height="12" fill="#136496"/></g></defs>
      <g id="mount" transform="translate(30 36)">
        <use id="fixed" xlink:href="#symbol"/><text x="0" y="45" font-size="16">Meter</text>
      </g><text id="caption" x="140" y="90" font-size="16">Desk</text></svg>"""
    for name, extra in (
        ("protected_clean", []),
        ("moved_parent", [("mount", "transform", "translate(30 36)", "translate(42 36)")]),
        ("changed_reference", [("shared", "fill", "#136496", "#e91635")]),
    ):
        root = work / name
        root.mkdir()
        (root / "source.svg").write_text(original, encoding="utf-8")
        rules = [
            {"id": k, "field": f, "before": old, "after": new}
            for k, f, old, new in [("caption", "#text", "Desk", "Bench"), *extra]
        ]
        plan = {"original": "source.svg", "sources": refs, "changes": [dict(r, refs=["req"]) for r in rules]}
        deliver(
            name,
            "edit",
            plan,
            100,
            7,
            {"required": rules[:1], "preserve": [{"id": "fixed"}]},
            "Rename Desk to Bench and keep the fixed indicator unchanged.",
        )

    for name, reverse, kind in (
        ("csv_flow", False, "flow"),
        ("csv_reverse", True, "flow"),
        ("csv_wrong_sign", False, "flow"),
        ("csv_inhibition", False, "inhibit"),
    ):
        root = work / name
        root.mkdir()
        expected = "flow" if name in {"csv_flow", "csv_reverse"} else "inhibit"
        (root / "route.csv").write_text(f"key,from,to,kind\nr,probe,reader,{expected}\n", encoding="utf-8")
        nodes = [{"id": k, "lines": [k.title()], "refs": ["r"]} for k in ("probe", "reader")]
        edge = {
            "id": "r1",
            "from": "reader" if reverse else "probe",
            "to": "probe" if reverse else "reader",
            "kind": kind,
            "refs": ["r"],
        }
        plan = {
            "title": "Sensor link",
            "layout": "topology",
            "font": "Helvetica",
            "nodes": nodes,
            "edges": [edge],
            "sources": {"r": {"file": "route.csv", "select": ["key", "r"]}},
        }
        out, row = deliver(name, "build", plan, 120, 7)
        if row["exit"] == 0:
            svg = ET.parse(str(out / "figure.svg"))
            group = svg.xpath("//*[@id='r1']")[0]
            terminal = SVG + ("line" if expected == "inhibit" else "polygon")
            row["correct_terminals"] = (
                group.get("data-from") == "probe"
                and group.get("data-to") == "reader"
                and group.get("data-kind") == expected
                and group.find(terminal) is not None
            )

    for name in ("obstacle", "clear"):
        nodes = [
            {"id": k, "lines": [k.title()], "refs": ["req"], "box": box}
            for k, box in (
                ("probe", [20, 78, 110, 44]),
                ("clock", [175, 84 if name == "obstacle" else 146, 100, 80]),
                ("reader", [340, 78, 110, 44]),
            )
        ]
        edge = {"id": "signal", "from": "probe", "to": "reader", "kind": "flow", "refs": ["req"]}
        plan = {
            "title": "Telemetry",
            "canvas": [470, 246],
            "nodes": nodes,
            "edges": [edge],
            "sources": refs,
            "font": "Helvetica",
        }
        out, row = deliver(
            name,
            "build",
            plan,
            100,
            7,
            task="The probe transmits a signal to the reader. The clock is independent.",
        )
        if (out / "figure.svg").is_file():
            svg = ET.parse(str(out / "figure.svg"))
            route = svg.xpath("//*[@id='signal']/*[local-name()='polyline']")[0]
            pts = [tuple(map(float, p.split(","))) for p in route.get("points").split()]
            x, y, b, h = nodes[1]["box"]
            row["route_points"] = len(pts)
            row["clock_crossed"] = any(
                x + 0.5 < a + (c - a) * i / 500 < x + b - 0.5 and y + 0.5 < d + (f - d) * i / 500 < y + h - 0.5
                for (a, d), (c, f) in zip(pts, pts[1:])
                for i in range(501)
            )

    for mm in (85, 170):
        names = ["Emitter", "Splitter", "Filter", "Mirror", "Combiner", "Receiver"]
        nodes = [{"id": n, "lines": [n], "refs": ["req"]} for n in names]
        edges = [
            {"id": "r" + str(i), "from": names[a], "to": names[b], "kind": "flow", "refs": ["req"]}
            for i, (a, b) in enumerate([(0, 1), (1, 2), (1, 3), (2, 4), (3, 4), (4, 5)])
        ]
        plan = {
            "title": "Two optical paths",
            "layout": "topology",
            "font": "Helvetica",
            "nodes": nodes,
            "edges": edges,
            "sources": refs,
        }
        out, row = deliver(
            f"branch_{mm}",
            "build",
            plan,
            mm,
            7,
            task="Emitter to splitter. Parallel filter and mirror paths rejoin the combiner before the receiver.",
        )
        if (out / "figure.svg").is_file():
            doc = ET.parse(str(out / "figure.svg"))
            row["edges"] = len(doc.xpath("//*[@data-from]"))
            assert {(g.get("data-from"), g.get("data-to")) for g in doc.xpath("//*[@data-from]")} == {
                (e["from"], e["to"]) for e in edges
            }
    if len(tests) != 14 or not REJECTIONS.keys() <= tests.keys():
        raise RuntimeError("incomplete test set")
    for name, row in tests.items():
        row["pass"] = matches(name, row)
    save(work / "summary.json", tests)
    for name, row in tests.items():
        print(
            name,
            "PASS" if row["pass"] else "FAIL",
            row["status"],
            row.get("width_mm", ""),
            row.get("reason", ""),
            row.get("clock_crossed", ""),
        )
    return tests


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submission", type=Path)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--check", action="store_true", help="fail on any unexpected outcome")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run with assertions enabled")
    tests = run(args.submission.resolve() / "scripts", args.sources.resolve(), args.output.resolve())
    failed = [name for name, row in tests.items() if not row["pass"]]
    print(f"{len(tests) - len(failed)}/{len(tests)} matched")
    if args.check and failed:
        sys.exit(f"unexpected outcomes: {', '.join(failed)}")
