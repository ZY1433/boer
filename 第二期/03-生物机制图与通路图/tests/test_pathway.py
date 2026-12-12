"""Local behavioural checks; all fixtures are synthetic, outside the submission."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parents[1] / "submission"
sys.path.insert(0, str(HERE / "scripts"))

from draw import draw
from evidence import resolve_sources
from render import check

NS = {"s": "http://www.w3.org/2000/svg"}


class PathwayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copy(HERE / "examples/notes.txt", self.root)
        self.model = json.loads((HERE / "examples/model.json").read_text(encoding="utf-8"))

    def run_case(self, mode, model, out, *extra):
        plan = self.root / "plan.json"
        plan.write_text(json.dumps(model), encoding="utf-8")
        path = self.root / out
        result = subprocess.run([sys.executable, "-B", str(HERE / "scripts/pathway.py"), mode,
                                 str(plan), "--out", str(path), "--input-root", str(self.root),
                                 "--dpi", "96", *extra], capture_output=True)
        return result.returncode, json.loads((path / "audit.json").read_text(encoding="utf-8"))

    def test_edit_preserves_original_and_other_elements(self):
        source = self.root / "old.svg"
        source.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="180" height="60">'
                          '<defs><marker id="marker"/></defs><g id="group" transform="translate(8 24)">'
                          '<rect id="keep" width="12" height="12"/><text id="label" x="20">old</text>'
                          '</g></svg>', encoding="utf-8")
        original = source.read_bytes()
        plan = dict(case_id="edit", sources=self.model["sources"],
                    changes=[dict(op="text", id="label", old="old", new="revised", evidence=["s1"])])
        rc, report = self.run_case("edit", plan, "revision", "--original", "old.svg")
        self.assertEqual(rc, 0, report)
        self.assertEqual(source.read_bytes(), original)
        edited = ET.parse(self.root / "revision/figure.svg")
        self.assertEqual(edited.find(".//*[@id='label']").text, "revised")
        edited.find(".//*[@id='label']").text = "old"
        self.assertEqual(ET.tostring(edited.getroot()), ET.tostring(ET.fromstring(original)))
        plan["changes"][0]["old"] = "stale"
        rc, report = self.run_case("edit", plan, "stale", "--original", "old.svg")
        self.assertEqual((rc, report["status"]), (1, "failed"))

    def test_external_labels_without_ids_must_be_unambiguous(self):
        from patch_svg import patch
        original = self.root/"source.svg"
        original.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text>repeat</text>'
                            '<g id="panel"><text><tspan>repeat</tspan></text></g><text>unique</text></svg>')
        change = dict(op="text", old="repeat", new="changed", evidence=["s1"])
        plan = {"changes":[change]}
        sources = resolve_sources(self.model["sources"], self.root)
        with self.assertRaisesRegex(ValueError, "2 matching"):
            patch(original, plan, sources)
        change["id"] = "panel"
        raw, log = patch(original, plan, sources)
        self.assertEqual(list(ET.fromstring(raw).itertext()), ["repeat","changed","unique"])
        self.assertIn("element_index", log["changes"][0])
        del change["id"]
        change["old"] = "unique"
        self.assertEqual(list(ET.fromstring(patch(original, plan, sources)[0]).itertext()),
                         ["repeat","repeat","changed"])

    def test_draw_edit_round_trip_targets_real_text_and_shape(self):
        rc, audit = self.run_case("draw", self.model, "initial")
        self.assertEqual(rc, 0, audit)
        original = self.root/"initial/figure.svg"
        svg = ET.parse(original)
        ids = [e.get("id") for e in svg.iter() if e.get("id")]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertTrue(all(e.get("id") for e in svg.findall(".//s:text", NS)))
        plan = dict(case_id="toy", sources=self.model["sources"], changes=[
            dict(op="text", id="node-r", old="R", new="R (revised)", evidence=["s1"]),
            dict(op="attribute", id="node-r", name="fill", old="#ffffff", new="#173343", evidence=["s1"])])
        rc, audit = self.run_case("edit", plan, "edited", "--original", "initial/figure.svg")
        self.assertEqual((rc, audit["status"]), (0, "rendered"), audit)
        self.assertGreater(audit["comparison"]["changed_pixels"], 0)
        self.assertEqual(audit["comparison"]["outside_node_pixels"], 0)
        revised = ET.parse(self.root/"edited/figure.svg")
        self.assertEqual(revised.find(".//*[@id='title-node-r']").text, "R (revised) | s1")
        self.assertEqual(revised.find(".//*[@id='label1-node-r']").get("fill"), "#ffffff")
        self.assertEqual(revised.find(".//*[@id='shape-node-r']").get("fill"), "#173343")
        self.assertEqual(audit["changes"][1]["target_id"], "shape-node-r")
        self.assertEqual(audit["original_sources"]["s1"]["file"], "notes.txt")
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), audit["original_sha256"])

    def test_invisible_revision_is_flagged(self):
        source = self.root/"original.svg"
        source.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="70" height="60">'
                          '<g id="outer"><rect width="40" height="40" fill="#053061"/></g></svg>')
        plan = dict(case_id="test", sources=self.model["sources"], changes=[
            dict(op="attribute", id="outer", name="fill", old=None, new="#ff0000", evidence=["s1"])])
        rc, audit = self.run_case("edit", plan, "no-effect", "--original", source.name)
        self.assertEqual((rc, audit["status"]), (0, "review_required"), audit)
        self.assertEqual(audit["comparison"]["changed_pixels"], 0)
        self.assertTrue(any("no visible change" in s for s in audit["warnings"]))

    def test_batch_edit_reveals_masked_fill_and_preserves_unrelated_panel(self):
        import fitz
        source = self.root/"panels.svg"
        source.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="520" height="160">'
                          '<rect width="520" height="160" fill="white"/>'
                          '<g id="target" transform="translate(25,10)">'
                          '<rect id="chip" style="stroke:#222222; fill: #225588; stroke-width: 2" '
                          'fill="#225588" width="110" height="75"/>'
                          '<text id="caption" x="5" y="108" font-size="20">Stage I</text></g>'
                          '<g id="keep"><rect x="285" width="110" height="75" fill="#aa5533"/></g></svg>')
        initial = source.read_bytes()
        requests = [dict(op="text", id="caption", old="Stage I", new="Stage II", evidence=["s1"]),
                    dict(op="attribute", id="target", name="fill", old=None, new="#337744", evidence=["s1"])]
        plan = dict(case_id="panels", sources=self.model["sources"], changes=requests)
        rc, audit = self.run_case("edit", plan, "masked", "--original", source.name)
        self.assertEqual((rc, audit["status"]), (0, "review_required"))
        # The caption inherits the new colour even though the rectangle does not.
        self.assertEqual([c["visible"] for c in audit["comparison"]["change_checks"]], [True,True])
        self.assertEqual(audit["changes"][1]["paint_overrides"], ["chip"])
        self.assertTrue(any("override group fill (chip)" in s for s in audit["warnings"]))
        fixed = self.root/"fixed.svg"
        fixed.write_bytes(initial.replace(b'id="caption"', b'id="caption" fill="#111111"'))
        rc, audit = self.run_case("edit", plan, "hidden", "--original", fixed.name)
        self.assertEqual((rc, audit["status"]), (0, "review_required"))
        self.assertEqual([c["visible"] for c in audit["comparison"]["change_checks"]], [True,False])
        self.assertTrue(any("change 2 (target): no visible change" in s for s in audit["warnings"]))
        requests[1].update(id="chip", old="#225588")
        rc, audit = self.run_case("edit", plan, "corrected", "--original", source.name)
        self.assertEqual((rc, audit["status"]), (0, "rendered"), audit)
        self.assertEqual([c["visible"] for c in audit["comparison"]["change_checks"]], [True,True])
        self.assertEqual(initial, source.read_bytes())
        out = self.root/"corrected"
        svg = ET.parse(out/"figure.svg")
        chip = svg.find(".//*[@id='chip']")
        self.assertEqual(chip.get("style"), "stroke:#222222; fill: #337744; stroke-width: 2")
        self.assertEqual(chip.get("fill"), "#337744")
        keep = ".//*[@id='keep']"
        self.assertEqual(ET.tostring(svg.find(keep)), ET.tostring(ET.parse(source).find(keep)))
        self.assertLess(audit["comparison"]["changed_bounds_px"][2], 285)
        with fitz.open(out/"figure.pdf") as pdf:
            self.assertTrue(pdf[0].search_for("Stage II"))
            rgb = pdf[0].get_pixmap(dpi=96).pixel(50,30)
            self.assertTrue(all(abs(a-b) <= 1 for a,b in zip(rgb, (51,119,68))))
        self.assertEqual(fitz.Pixmap(str(out/"figure.png")).pixel(50,30)[:3], (51,119,68))

    def test_inline_paint_needs_matching_old_value(self):
        from patch_svg import update_attribute
        from xml.dom.minidom import parseString
        shape = parseString('<rect style="fill:#123456 !important;stroke:none"/>').documentElement
        for old in (None, "#111111"):
            with self.assertRaisesRegex(ValueError, "old inline fill mismatch"):
                update_attribute(shape, "fill", old, "#abcdef")
        update_attribute(shape, "fill", "#123456", "#abcdef")
        self.assertEqual(shape.getAttribute("style"), "fill:#abcdef !important;stroke:none")
        shape.setAttribute("style", "fill:white;fill:#abcdef")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            update_attribute(shape, "fill", "#abcdef", "red")

    def test_semantics_layout_and_export(self):
        self.model["lanes"][0].update(kind="compartment", evidence=["s1"])
        self.model["lanes"].append({"id":"other", "kind":"compartment", "label":"Second compartment", "evidence":["s2"]})
        self.model["nodes"].append(dict(id="state", kind="signal", label="S (later)",
                                        lane="other", column=2, evidence=["s2"]))
        self.model["edges"].extend([
            {"id":"branch", "from":"b", "to":"state", "kind":"transport", "evidence":["s2"]},
            {"id":"feedback", "from":"s", "to":"r", "kind":"activation", "evidence":["s2"]}])
        rc, report = self.run_case("draw", self.model, "drawn")
        self.assertEqual((rc, report["status"]), (0, "rendered"), report)
        out = self.root / "drawn"
        svg = ET.parse(out / "figure.svg")
        binding = svg.find(".//*[@id='edge-rb']")
        self.assertIsNone(binding.find("s:polygon", NS))
        inhib = svg.find(".//*[@id='edge-bs']")
        self.assertGreater(len(inhib.findall("s:line", NS)), 1)
        self.assertIsNotNone(inhib.find("s:polyline", NS))
        self.assertEqual(svg.find(".//*[@id='node-state']").get("data-lane"), "other")
        self.assertEqual(report["sources"]["s1"]["sha256"],
                         hashlib.sha256((self.root / "notes.txt").read_bytes()).hexdigest())
        w = int(svg.getroot().get("width"))
        self.assertAlmostEqual(report["export"]["pdf_points"][0], w*.75, delta=1)
        self.assertAlmostEqual(report["export"]["png_pixels"][0], w, delta=2)
        check(out / "figure.png", out / "figure.pdf", 96)
        sources = resolve_sources(self.model["sources"], self.root)
        self.assertEqual(draw(self.model, sources)[0], (out / "figure.svg").read_bytes())

    def test_wrong_evidence_dangling_edge_and_obstructed_route(self):
        sources = resolve_sources(self.model["sources"], self.root)
        self.model["edges"][0]["to"] = "s"
        self.assertFalse(any("crosses node b" in w for w in draw(self.model, sources)[1]))
        self.model["edges"][0]["via"] = [[400,176]]
        self.assertTrue(any("crosses node b" in w for w in draw(self.model, sources)[1]))
        self.model["edges"][0]["to"] = "missing"
        with self.assertRaises(ValueError):
            draw(self.model, sources)
        self.model["sources"][0]["quote"] = "absent text"
        with self.assertRaises(ValueError):
            resolve_sources(self.model["sources"], self.root)

    def test_parallel_relations_and_label_overrides(self):
        edges = self.model["edges"] = [
            dict(id=key, kind=kind, evidence=["s2"], **{"from":a, "to":b})
            for key, kind, a, b in [("bind","binding","r","b"), ("modify","modification","r","b"),
                                     ("reverse","activation","b","r")]]
        sources = resolve_sources(self.model["sources"], self.root)
        raw, warnings = draw(self.model, sources)
        self.assertEqual(warnings, [])
        svg = ET.fromstring(raw)
        groups = [svg.find(f".//*[@id='edge-{e['id']}']") for e in edges]
        paths = [g.find("s:polyline", NS).get("points").split() for g in groups]
        self.assertEqual(len({min(tuple(p),tuple(reversed(p))) for p in paths}),3)
        labels = [g.find("s:text", NS) for g in groups]
        self.assertEqual(len({(t.get("x"), t.get("y")) for t in labels}),3)
        for e in edges:
            e["label_at"] = [290,170]
        self.assertTrue(any("label overlaps" in w for w in draw(self.model, sources)[1]))

    def test_branch_labels_clear_nodes_in_exported_pdf(self):
        import fitz
        (self.root/"branches.txt").write_text(
            "Synthetic graph. A feeds parallel rows B1 to B5, which merge at C. C inhibits A.")
        source = dict(id="spec", file="branches.txt", locator="synthetic work order")
        node = dict(kind="protein", lane="panel", evidence=["spec"])
        for count in (2, 3, 4, 5):
            with self.subTest(count=count):
                nodes = [dict(node, id="a", label="A input", column=0),
                         dict(node, id="c", label="C output", column=2)]
                # The return path must work even when it is listed before all branches.
                edges = [{"id":"back", "from":"c", "to":"a", "kind":"inhibition",
                          "label":"Feedback inhibition", "evidence":["spec"]}]
                for i in range(1, count+1):
                    key = f"b{i}"
                    nodes.append(dict(node, id=key, label=f"Parallel branch B{i}", column=1))
                    edges.extend([
                        {"id":f"feed{i}", "from":"a", "to":key, "kind":"activation",
                         "label":f"Signal transfer {i}", "evidence":["spec"]},
                        {"id":f"merge{i}", "from":key, "to":"c", "kind":"conversion",
                         "label":f"Output channel {i}", "evidence":["spec"]}])
                plan = dict(self.model, nodes=nodes, edges=edges, sources=[source], uncertainty=[])
                name = f"branches{count}"
                rc, audit = self.run_case("draw", plan, name)
                self.assertEqual((rc, audit["status"]), (0, "rendered"), audit["warnings"])
                svg = ET.parse(self.root/name/"figure.svg")
                with fitz.open(self.root/name/"figure.pdf") as pdf:
                    scale = pdf[0].rect.width / float(svg.getroot().get("width"))
                    boxes = []
                    for item in nodes:
                        rect = svg.find(f".//*[@id='shape-node-{item['id']}']")
                        x, y, w, h = [float(rect.get(k))*scale for k in ("x","y","width","height")]
                        boxes.append(fitz.Rect(x, y, x+w, y+h))
                    for edge in edges:
                        [label] = pdf[0].search_for(edge["label"])
                        self.assertFalse(any(label.intersects(b) for b in boxes), edge["label"])
                        boxes.append(label)
                back = svg.find(".//*[@id='path-edge-back']").get("points").split()
                level = float(back[1].split(",")[1])*scale
                self.assertTrue(level < min(b.y0 for b in boxes[:len(nodes)]) or
                                level > max(b.y1 for b in boxes[:len(nodes)]))

    def test_long_node_text_fits_actual_pdf_without_clipping_or_resizing(self):
        import fitz
        wide = "AMMWMWMABCXYZ0123"
        reading = "Condition B · 0.82 ± 0.15 relative units"
        names = ["上游信号 α", wide, "标记单元 γ"]
        for n, name in zip(self.model["nodes"], names):
            n["label"] = name
        self.model["nodes"][1].update(value=reading, kind="synthetic output complex subtype")
        rc, audit = self.run_case("draw", self.model, "wide")
        self.assertEqual((rc, audit["status"]), (0, "rendered"), audit)
        svg = ET.parse(self.root/"wide/figure.svg")
        self.assertEqual(svg.find(".//*[@id='label1-node-b']").get("font-size"), "17")
        self.assertEqual(svg.find(".//*[@id='value-node-b']").text, reading)
        with fitz.open(self.root/"wide/figure.pdf") as pdf:
            page = pdf[0]
            scale = page.rect.width / float(svg.getroot().get("width"))
            for n in self.model["nodes"]:
                rect = svg.find(f".//*[@id='shape-node-{n['id']}']")
                x, y, w, h = [float(rect.get(k))*scale for k in ("x","y","width","height")]
                bounds = fitz.Rect(x+3, y, x+w-3, y+h)
                for expected in [n["label"]] + ([reading, n["kind"]] if n["id"] == "b" else []):
                    [box] = page.search_for(expected)
                    self.assertTrue(bounds.contains(box), (expected, bounds, box))
        self.assertTrue(audit["diagram"]["edges"]["rb"]["geometry_ok"])

    def test_directed_topology_excludes_binding_and_unconfirmed_links(self):
        links = [
            ("ab", "r", "b", "activation"), ("ba", "b", "r", "inhibition"),
            ("as", "r", "s", "activation"), ("sb", "s", "b", "binding"),
            ("sa", "s", "r", "activation"), ("duplicate", "r", "b", "activation")]
        self.model["edges"] = [{"id":key, "from":a, "to":b, "kind":kind,
                                "evidence":["s2"], "uncertain":key=="sa"} for key,a,b,kind in links]
        rc, audit = self.run_case("draw", self.model, "network")
        self.assertEqual(rc, 0, audit)
        topology = audit["diagram"]["topology"]
        self.assertEqual(topology["branches"], {"r":["b", "s"]})
        self.assertCountEqual(topology["cycle_edges"], ["ab", "ba", "duplicate"])
        self.assertCountEqual(topology["excluded_edges"], ["sb", "sa"])

    def test_nested_feedback_tracks_and_pinned_conflicts(self):
        sources = resolve_sources(self.model["sources"], self.root)
        node = self.model["nodes"][0]
        for count in range(5, 11):
            for inset in (1, 2):
                if count-1-2*inset < 2:
                    continue
                with self.subTest(count=count, inset=inset):
                    self.model["nodes"] = [dict(node, id=f"n{i}", label=f"N{i}", column=i)
                                           for i in range(count)]
                    edges = [{"id":f"e{i}", "from":f"n{i}", "to":f"n{i+1}", "kind":"activation",
                              "evidence":["s2"]} for i in range(count-1)]
                    for i in (0, inset):
                        edges.append({"id":f"f{i}", "from":f"n{count-i-1}", "to":f"n{i}",
                                      "kind":"inhibition", "evidence":["s2"]})
                    self.model["edges"] = edges
                    raw, warnings = draw(self.model, sources)
                    self.assertFalse(warnings)
                    svg = ET.fromstring(raw)
                    tracks = []
                    for edge in edges[-2:]:
                        line = svg.find(f".//*[@id='edge-{edge['id']}']/s:polyline", NS)
                        points = [list(map(float, p.split(","))) for p in line.get("points").split()]
                        tracks.append(points[1][1])
                        self.assertEqual(points[1][1], points[2][1])
                        edge["via"] = [[points[1][0], tracks[0]], [points[2][0], tracks[0]]]
                    self.assertNotEqual(*tracks)
                    _, pinned = draw(self.model, sources)
                    self.assertTrue(any("shares" in w and "edge f0" in w for w in pinned))

    def test_numeric_boundary_uses_same_color_in_plot_and_legend(self):
        self.model["scale"] = dict(variable="sample", unit="a.u.", bounds=[0], colors=["#efefef", "#142641"], evidence=["s2"])
        self.model["nodes"][0]["measurement"] = 0
        sources = resolve_sources(self.model["sources"], self.root)
        svg = ET.fromstring(draw(self.model, sources)[0])
        node = svg.find(".//*[@id='node-r']")
        actual = node.find("s:rect", NS).get("fill")
        self.assertEqual(actual, "#142641")
        self.assertEqual(node.find("s:text", NS).get("fill"), "#ffffff")
        self.assertTrue(any(el.get("fill") == actual for el in svg.find(".//*[@id='legend']").findall("s:rect", NS)))
        self.model["sources"][1]["lines"] = [1,1]
        with self.assertRaises(ValueError):
            resolve_sources(self.model["sources"], self.root)

    def test_transport_review_when_locations_unspecified_or_contradictory(self):
        edge = self.model["edges"][0]
        edge["kind"] = "transport"
        rc, report = self.run_case("draw", self.model, "draft")
        self.assertEqual((rc,report["status"]), (0,"review_required"))
        svg = ET.parse(self.root/"draft/figure.svg")
        g = svg.find(".//*[@id='edge-rb']")
        self.assertEqual(g.get("data-review"), "location-unresolved")
        self.assertIsNone(g.find("s:polyline", NS))  # no inferred arrowhead
        edge["from_lane"] = "elsewhere"
        rc, report = self.run_case("draw", self.model, "conflict")
        self.assertEqual((rc,report["status"]), (1,"failed"))
        self.assertIn("direction conflicts", report["error"])

    def table_model(self):
        shutil.copy(HERE/"examples/readings.tab.txt", self.root)
        return json.loads((HERE/"examples/quantified.json").read_text(encoding="utf-8"))

    def test_packaged_text_table_matches_runtime_tsv(self):
        self.assertEqual(list(HERE.rglob("*.tsv")), [])
        model = self.table_model()
        reference = model["sources"][1]
        original = resolve_sources([reference], self.root)[reference["id"]]
        tsv = self.root/"input.tsv"
        shutil.copy(self.root/reference["file"], tsv)
        supplied = resolve_sources([dict(reference, file=tsv.name)], self.root)[reference["id"]]
        self.assertEqual(original["sha256"], supplied["sha256"])
        self.assertEqual(original["resolved_cell"], supplied["resolved_cell"])

    def test_table_drives_export_and_missing_value_legend(self):
        model = self.table_model()
        rc, audit = self.run_case("draw", model, "measured")
        self.assertEqual((rc, audit["status"]), (0, "review_required"), audit)
        self.assertEqual(len(audit["warnings"]), 1)
        self.assertIn("ND", audit["warnings"][0])
        self.assertEqual(audit["diagram"]["nodes"]["b"]["legend"], "bin-1")
        self.assertEqual(audit["diagram"]["edges"]["bs"]["endpoint"], "bar")
        self.assertEqual(audit["diagram"]["edges"]["rb"]["endpoint"], "none")
        svg = ET.parse(self.root/"measured/figure.svg")
        for node, source, label, fill in [("r","r0","0.25 nM","#d2ece6"),
                                          ("b","b0","1.00 nM","#25615e"),("s","s0","ND","#e5e7eb")]:
            group = svg.find(f".//*[@id='node-{node}']")
            self.assertEqual(group.get("data-measurement-source"), source)
            self.assertEqual(group.find("s:rect", NS).get("fill"), fill)
            self.assertIn(label, [t.text for t in group.findall("s:text", NS)])
        self.assertIn("No bin assigned", list(svg.find(".//*[@id='legend']").itertext()))
        self.assertEqual(audit["sources"]["r0"]["resolved_cell"],
                         dict(record=2, column="signal", match={"entity":"R","condition":"control"},
                              text="0.25", unit="nM"))

    def test_edit_rechecks_actual_readout_symbol_and_legend(self):
        model = self.table_model()
        rc, audit = self.run_case("draw", model, "quantified")
        self.assertEqual(rc, 0, audit)
        plan = dict(case_id=model["case_id"], sources=model["sources"], changes=[
            dict(op="text", id="value-node-r", old="0.25 nM", new="2.50 nM", evidence=["notes"]),
            dict(op="attribute", id="swatch-bin-1", name="fill", old="#25615e", new="#aabbcc",
                 evidence=["notes"]),
            dict(op="attribute", id="tip-edge-bs", name="stroke", old="#9a3443", new="#000000",
                 evidence=["notes"])])
        rc, audit = self.run_case("edit", plan, "mismatch", "--original", "quantified/figure.svg")
        self.assertEqual((rc, audit["status"]), (0, "review_required"), audit)
        for expected in ("node-r: displayed value", "node-b: fill differs", "edge-bs: line colour", "ND"):
            self.assertTrue(any(expected in w for w in audit["warnings"]), audit["warnings"])

    def test_relation_and_legend_edits_checked_against_visible_geometry(self):
        self.model["nodes"][0]["class"] = "blue"
        self.model["palette"] = [dict(id="blue", fill="#DEF1FF", label="Input", evidence=["s1"])]
        self.model["edges"][0]["kind"] = "activation"
        rc, audit = self.run_case("draw", self.model, "key")
        self.assertEqual((rc, audit["status"]), (0, "rendered"), audit)
        svg = ET.parse(self.root/"key/figure.svg")
        tip = svg.find(".//*[@id='tip-edge-rb']")
        positions = tip.get("points")
        changes = [
            dict(op="attribute", id="tip-edge-rb", name="fill", old="#176454", new="#cc2200"),
            dict(op="attribute", id="tip-legend-edge-activation", name="fill", old="#176454", new="none"),
            dict(op="attribute", id="swatch-class-blue", name="style", old=None, new="fill:#ff0000"),
            dict(op="text", id="label-edge-rb", old="activation", new="Inhibition"),
            dict(op="attribute", id="tip-edge-rb", name="points", old=positions, new="80,70 90,75 80,80")]
        plan = dict(case_id="audit", sources=self.model["sources"],
                    changes=[dict(change, evidence=["s1"]) for change in changes])
        rc, audit = self.run_case("edit", plan, "bad-key", "--original", "key/figure.svg")
        self.assertEqual((rc, audit["status"]), (0, "review_required"), audit)
        for issue in ("endpoint fill differs", "legend endpoint fill differs", "node-r: fill differs",
                      "label contradicts", "endpoint geometry"):
            self.assertTrue(any(issue in w for w in audit["warnings"]), audit["warnings"])
        self.assertIn("rb", audit["diagram"]["topology"]["excluded_edges"])
        self.assertEqual(audit["diagram"]["legend"]["class-blue"]["fill"], "#ff0000")

    def test_copy_errors_fail_before_export(self):
        model = self.table_model()
        model["nodes"][0]["measurement"] = 2.50
        rc, audit = self.run_case("draw", model, "wrong-condition")
        self.assertEqual(rc, 1)
        self.assertIn("differs from source 0.25", audit["error"])
        self.assertFalse((self.root/"wrong-condition/figure.svg").exists())
        del model["nodes"][0]["measurement"]
        model["scale"]["unit"] = "uM"
        rc, audit = self.run_case("draw", model, "wrong-unit")
        self.assertEqual(rc, 1)
        self.assertIn("unit 'nM' differs", audit["error"])

    def test_table_ref_rejects_ambiguous_and_absent_cells(self):
        model = self.table_model()
        source = model["sources"][1]
        spec = source["cell"]
        for selector, col, reason in [
            ({"entity":"R"}, "signal", "multiple table records"),
            ({"entity":"X"}, "signal", "no table record"),
            ({"entity":"R","condition":"control"}, "nonexistent", "table column"),
        ]:
            with self.subTest(selector=selector,col=col), self.assertRaisesRegex(ValueError,reason):
                spec.update(match=selector,column=col)
                resolve_sources([source], self.root)
        spec["column"] = "signal"
        source["quote"] = "2.50"
        with self.assertRaisesRegex(ValueError, "quote differs"):
            resolve_sources([source], self.root)

    def test_csv_quoted_record_header_units_and_decimal_boundary(self):
        model = self.table_model()
        path = self.root/"quoted.csv"
        path.write_text('sample,signal [nM],comment\r\n"r,1",1e-1,"first\nsecond"\r\n', encoding="utf-8-sig")
        source = model["sources"][1]
        source.update(file=path.name,cell={"match":{"sample":"r,1"},"column":"signal [nM]","unit_in_header":True})
        model["scale"]["bounds"] = [0.1]
        sources = resolve_sources(model["sources"], self.root)
        model["nodes"][0]["measurement"] = 0.1
        raw, _ = draw(model, sources)
        r = ET.fromstring(raw).find(".//*[@id='node-r']")
        self.assertEqual(r.find("s:rect",NS).get("fill"), "#25615e")
        self.assertIn("1e-1 nM", list(r.itertext()))
        del source["cell"]["unit_in_header"]
        raw, warnings = draw(model, resolve_sources(model["sources"], self.root))
        self.assertTrue(any("source unit is unavailable" in w for w in warnings))
        self.assertNotIn("1e-1 nM",list(ET.fromstring(raw).find(".//*[@id='node-r']").itertext()))

    def test_duplicate_table_header_and_manual_table_review(self):
        model = self.table_model()
        source = model["sources"][1]
        path = self.root/"readings.tab.txt"
        path.write_text(path.read_text().replace("signal\tunit", "signal\tsignal", 1), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ambiguous table column"):
            resolve_sources([source], self.root)
        model = self.table_model()
        del model["sources"][1]["cell"]
        del model["nodes"][0]["measurement_source"]
        model["nodes"][0]["measurement"] = .25
        _, warnings = draw(model, resolve_sources(model["sources"], self.root))
        self.assertTrue(any("tabular measurement lacks a resolved cell" in w for w in warnings))

    def test_diagonal_arrow_clears_its_text(self):
        from draw import crosses, units
        self.model["lanes"].append({"id":"second","label":"Second panel"})
        self.model["nodes"][1]["lane"] = "second"
        edge = self.model["edges"][0]
        self.model["edges"] = [edge]
        edge["label"] = "Nuclear accumulation"
        svg, warnings = draw(self.model, resolve_sources(self.model["sources"], self.root))
        self.assertEqual(warnings, [])
        group = ET.fromstring(svg).find(".//*[@id='edge-rb']")
        line = group.find("s:polyline", NS)
        pts = [tuple(map(float, p.split(","))) for p in line.get("points").split()]
        text = group.find("s:text", NS)
        center = float(text.get("x")), float(text.get("y"))-5
        self.assertFalse(any(crosses(a,b,center,7.1*units(edge["label"]),16) for a,b in zip(pts,pts[1:])))

    def test_cross_compartment_labels_clear_membranes_and_lane_borders(self):
        examples = HERE/"examples"
        model = json.loads((examples/"feedback.json").read_bytes())
        raw, warnings = draw(model, resolve_sources(model["sources"], examples))
        self.assertFalse(warnings)
        svg = ET.fromstring(raw)
        boundaries = []
        for lane in svg.findall(".//*[@id='compartments']/s:g", NS):
            rect = lane.find("s:rect", NS)
            top = float(rect.get("y"))
            boundaries.extend([top, top+float(rect.get("height"))])
            boundaries.extend(float(line.get("y1")) for line in lane.findall("s:line", NS))
        for label in svg.findall(".//*[@id='interactions']/s:g/s:text", NS):
            y = float(label.get("y"))
            self.assertFalse(any(y-15 < b < y+5 for b in boundaries), label.text)

    def test_spanning_placement_matches_both_membrane_lines(self):
        self.model["lanes"][0].update(kind="membrane", evidence=["s1"])
        for n, pos in zip(self.model["nodes"], ("spanning", "upper-face", "lower-face")):
            n.update(placement=pos, placement_evidence=["s1"])
        self.model["edges"] = []
        sources = resolve_sources(self.model["sources"], self.root)
        raw, warnings = draw(self.model, sources)
        self.assertEqual(warnings, [])
        svg = ET.fromstring(raw)
        ys = [float(line.get("y1")) for line in svg.findall(".//*[@id='lane-panel']/s:line", NS)]
        rect = svg.find(".//*[@id='node-r']/s:rect", NS)
        top = float(rect.get("y"))
        self.assertLess(top, min(ys))
        self.assertGreater(top + float(rect.get("height")), max(ys))
        lower = svg.find(".//*[@id='node-s']/s:rect", NS)
        self.assertEqual(float(lower.get("y")), max(ys))
        self.model["nodes"][0].pop("placement_evidence")
        with self.assertRaisesRegex(ValueError, "evidence"):
            draw(self.model, sources)


if __name__ == "__main__":
    unittest.main()
