"""Public, illustrative cases only. Exercises the same commands used by Harbor."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from lxml import etree as ET
from PIL import Image

SKILL = Path(__file__).resolve().parents[1] / "submission"


class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        shutil.copytree(SKILL/"examples", self.root, dirs_exist_ok=True)

    def run_command(self, script, *args, success=True):
        call = subprocess.run([sys.executable, str(SKILL/"scripts"/script), *map(str, args)],
                              cwd=self.root, capture_output=True, text=True,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(call.returncode == 0, success, call.stderr)

    def recipe(self, file):
        return json.loads((self.root/file).read_text(encoding="utf-8"))

    def save(self, file, data):
        (self.root/file).write_text(json.dumps(data), encoding="utf-8")

    def build(self, version="v1", **kwargs):
        self.run_command("figure.py", "build", "bench.json", ".", version, **kwargs)

    def test_rebuild_follows_csv_and_legend(self):
        self.build()
        data = self.root/"components.csv"
        data.write_text(data.read_text().replace("Sample,Specimen", "Blank,Readout"))
        self.build("v2")
        doc = ET.parse(str(self.root/"v2/figure.svg"))
        self.assertEqual(doc.xpath("string(//*[@id='sample.text.1'])"), "Blank")
        self.assertEqual(doc.xpath("//*[@id='sample']/*[1]/@fill"), ["#cbd9f2"])
        self.assertEqual(doc.xpath("//*[@id='layer-legend']//*[local-name()='text']/text()"), ["Source","Readout"])
        self.assertEqual(self.recipe("v2/provenance.json")["sources"]["S"]["sha256"],
                         hashlib.sha256(data.read_bytes()).hexdigest())

    def test_ambiguous_or_missing_evidence(self):
        data = self.root/"components.csv"
        data.write_text(data.read_text() + "\nS,Other,Readout\n")
        self.build(success=False)
        self.assertFalse((self.root/"v1").exists())
        data.unlink()
        self.build(success=False)

    def test_topology_routes_over_intermediate_node_and_preserves_uncertainty(self):
        plan = self.recipe("bench.json")
        plan.update(layout="topology", groups=[])
        for node in plan["nodes"]:
            node.pop("box")
            node.pop("group", None)
        for edge in plan["edges"]:
            edge.pop("label_xy")
        plan["edges"].append(dict(id="possible", **{"from": "lamp", "to": "detector"},
                                  kind="associate", certainty="inferred", label="possible", refs=["path"]))
        self.save("bench.json", plan)
        self.build()
        self.run_command("export.py", "v1/figure.svg", "print", "--dpi", "100")
        doc = ET.parse(str(self.root/"v1/figure.svg"))
        line = doc.xpath("//*[@id='possible']/*[local-name()='polyline']")[0]
        points = [tuple(map(float, p.split(","))) for p in line.get("points").split()]
        self.assertEqual(len(points), 6)
        self.assertEqual(line.get("stroke-dasharray"), "6 4")
        middle = doc.xpath("//*[@id='sample']/*[local-name()='rect']")[0]
        self.assertLess(points[2][1], float(middle.get("y")))
        self.assertEqual(self.recipe("print/export-check.json")["layout"]["issues"], [])
        plan["edges"][-1].update({"from": "detector", "to": "lamp"})
        self.save("bench.json", plan)
        self.build("cycle")
        self.run_command("export.py", "cycle/figure.svg", "cycle-print", "--dpi", "100")
        record = self.recipe("cycle/provenance.json")["record"]["possible"]
        self.assertTrue(record["feedback"])
        self.assertEqual((record["from"],record["to"]), ("detector","lamp"))

    def test_opposite_effects_need_distinct_visible_conditions(self):
        plan = self.recipe("bench.json")
        (self.root/"settings.txt").write_text("The lamp activates at low power.\nThe lamp inhibits at high power.")
        plan["sources"].update(low={"file":"settings.txt","lines":[1,1]},high={"file":"settings.txt","lines":[2,2]})
        edge = dict(plan["edges"][0],kind="activate",refs=["low"])
        edge.pop("label")
        edge.pop("label_xy")
        second = dict(edge,id="opposite",kind="inhibit",refs=["high"])
        plan["edges"] = [edge, second]
        for name, low, high, ok in [("missing","","",False),("same","low","LOW",False),
                                    ("invented","low","unknown",False),("valid","low","high",True)]:
            edge["condition"],second["condition"] = low,high
            self.save("bench.json", plan)
            self.build(name, success=ok)
        doc = ET.parse(str(self.root/"valid/figure.svg"))
        self.assertEqual(doc.xpath("//*[@id='layer-relations']//*[local-name()='text']/text()"), ["low","high"])

    def test_relation_row_rejects_reversal_and_role_swap(self):
        (self.root/"edges.tsv").write_text("key\tup\tdown\trole\nlight\tlamp\tsample\tilluminates\n")
        plan = self.recipe("bench.json")
        plan["sources"]["beam-row"] = {"file": "edges.tsv", "select": ["key", "light"]}
        edge = plan["edges"][0]
        edge.update(refs=["beam-row"], evidence_row={"ref":"beam-row", "columns":{
            "from":"up", "to":"down", "label":"role"}})
        self.save("bench.json", plan)
        self.build()
        self.assertEqual(self.recipe("v1/provenance.json")["record"]["beam"]["relation_check"], "matched source row")
        table = self.root/"edges.tsv"
        original = table.read_text()
        table.write_text(original.replace("illuminates","reflects"))
        self.run_command("export.py","v1/figure.svg","stale","--recipe","bench.json","--sources",".",success=False)
        self.assertIn("label differs",self.recipe("stale/export-check.json")["connection_error"])
        table.write_text(original)
        edge.update({"from":"sample","to":"lamp"})
        self.save("bench.json", plan)
        self.build("reversed", success=False)
        edge.update({"from":"lamp","to":"sample","label":"reflects"})
        self.save("bench.json", plan)
        self.build("wrong_role", success=False)

    def test_literal_role_binding_checks_origin_and_whole_terms(self):
        (self.root/"evidence.txt").write_text("A Lamp illuminates the sample.")
        plan = self.recipe("bench.json")
        plan["sources"]["line"] = {"file":"evidence.txt","lines":[1,1]}
        edge = plan["edges"][0]
        edge.update(refs=["line"], evidence_terms={"ref":"line","from":["lamp"],"label":["illuminates"]})
        self.save("bench.json", plan)
        self.build()
        for change in ({"from":"detector"}, {"label":"preilluminates"}):
            bad = dict(edge, **change)
            plan["edges"][0] = bad
            self.save("bench.json", plan)
            self.build("bad", success=False)

    def test_signed_evidence_distinguishes_passive_reversal_and_negation(self):
        plan = self.recipe("bench.json")
        edge = plan["edges"][0]
        edge.update(kind="inhibit", label="inhibits", refs=["claim"])
        plan["sources"]["claim"] = {"file":"claim.txt", "lines":[1,1]}
        self.save("bench.json",plan)
        for i,(claim, valid) in enumerate([
                ("The sample is inhibited by the lamp.", True), ("The lamp activates the sample.", False),
                ("The sample inhibits the lamp.", False), ("The lamp does not inhibit the sample.", False)]):
            (self.root/"claim.txt").write_text(claim, encoding="utf-8")
            self.build(f"sign{i}", success=valid)
        self.assertEqual(self.recipe("sign0/provenance.json")["record"]["beam"]["effect_check"]["status"], "matched")
        edge.update(kind="activate")
        self.save("bench.json",plan)
        self.build("wrong_label",success=False)

    def test_literal_name_requires_source_or_alias(self):
        plan = self.recipe("bench.json")
        plan["nodes"][2]["lines"] = ["Detecotr"]
        self.save("bench.json",plan)
        self.build("typo",success=False)
        (self.root/"alias.txt").write_text("Detector alias: Sensor")
        plan["sources"]["alias"] = {"file":"alias.txt","lines":[1,1]}
        plan["nodes"][2]["refs"].append("alias")
        plan["nodes"][2]["lines"] = ["Sensor"]
        self.save("bench.json",plan)
        self.build("alias")

    def test_role_cross_check_uses_two_distinct_records(self):
        plan = self.recipe("bench.json")
        filename = "sensors.txt"
        (self.root/filename).write_text("Input reports pressure.\nOutput reports voltage.")
        plan["sources"].update(primary={"file":filename,"lines":[1,1]},second={"file":filename,"lines":[2,2]})
        a,b = plan["edges"]
        a.update(label="pressure",refs=["primary"])
        b.update({"label":"voltage", "from":"detector", "to":"sample", "refs":["second"]})
        self.save("bench.json",plan)
        self.build("valid")
        a["label"],b["label"] = b["label"],a["label"]
        self.save("bench.json",plan)
        self.build("swapped",success=False)
        a["refs"].append("second")
        b["refs"].append("primary")
        self.save("bench.json",plan)
        self.build("ambiguous")

    def test_directed_flow_cannot_disagree_with_cited_row_or_text(self):
        spec = self.recipe("bench.json")
        edge = spec["edges"][0]
        spec["sources"]["semantic"] = {"file":"claims.txt","lines":[1,1]}
        edge["refs"] = ["semantic"]
        edge.pop("label")
        self.save("bench.json",spec)
        for i,(claim,ok) in enumerate([
            ("The lamp sends a pulse to the sample.",True),
            ("The sample receives a pulse from the lamp.",True),
            ("The sample sends data to the lamp.",False),
            ("The lamp receives a signal from the sample.",False),
            ("The sample is inhibited by the lamp.",False)]):
            (self.root/"claims.txt").write_text(claim,encoding="utf-8")
            self.build("claim"+str(i),success=ok)
        spec["sources"]["semantic"] = {"file":"routes.csv","select":["k","a"]}
        self.save("bench.json",spec)
        for i,(row,ok) in enumerate([("Lamp,Sample,flow",True),("sample,lamp,flow",False),
                                     ("lamp,sample,inhibit",False),("lamp,detector,flow",False)]):
            (self.root/"routes.csv").write_text("k,from,to,kind\na,"+row+"\n",encoding="utf-8")
            self.build("row"+str(i),success=ok)

    def test_route_avoids_unrelated_box_and_rechecks_after_transform(self):
        spec = self.recipe("bench.json")
        spec["groups"] = []
        for node,box in zip(spec["nodes"],([20,78,110,44],[175,84,100,80],[340,78,110,44])):
            node["box"]=box
            node.pop("group",None)
        spec["edges"]=[{"id":"long","from":"lamp","to":"detector","refs":["path"],"kind":"flow"}]
        self.save("bench.json",spec)
        self.build()
        self.assertTrue(self.recipe("v1/provenance.json")["record"]["long"]["auto_detour"])
        self.run_command("export.py","v1/figure.svg","print","--dpi","80")
        doc=ET.parse(str(self.root/"v1/figure.svg"))
        middle=doc.xpath("//*[@id='sample']")[0]
        middle.set("transform","translate(0 -42)")
        doc.write(str(self.root/"moved.svg"))
        self.run_command("export.py","moved.svg","obstructed",success=False)
        self.assertIn("unrelated node sample",self.recipe("obstructed/export-check.json")["connection_error"])

    def test_edit_preserves_other_elements(self):
        self.build()
        self.run_command("figure.py", "edit", "revision.json", ".", "v2")
        first, second = [ET.parse(str(self.root/v/"figure.svg")) for v in ("v1", "v2")]
        target = second.xpath("//*[@id='sample']")[0]
        self.assertEqual(target.attrib.pop("opacity"), "0.75")
        self.assertEqual(ET.tostring(first, method="c14n"), ET.tostring(second, method="c14n"))
        edit = self.recipe("revision.json")
        edit["changes"][0]["before"] = "invalid"
        self.save("wrong.json", edit)
        self.run_command("figure.py", "edit", "wrong.json", ".", "v3", success=False)
        self.assertFalse((self.root/"v3").exists())

    def test_exports_and_result(self):
        self.build()
        self.run_command("export.py", "v1/figure.svg", "print")
        check = self.recipe("print/export-check.json")
        self.assertEqual(check["status"], "rendered")
        self.assertAlmostEqual(check["page_pt"][0]*25.4/72, 170, places=1)
        self.assertTrue((self.root/"print/figure.pdf").read_bytes().startswith(b"%PDF-"))
        with Image.open(self.root/"print/figure.png") as image:
            self.assertLessEqual(abs(image.width - 170*300/25.4), 1)
            self.assertAlmostEqual(image.info["dpi"][0], 300, delta=.1)
        self.save("case.json", {"case_id": "demo-optical-bench", "output_contract": ["source", "status"]})
        self.save("result.json", {"case_id": "demo-optical-bench","status":"example","source":"v1/figure.svg"})
        self.run_command("check_result.py", "case.json", "result.json", "v1/figure.svg", "print/figure.pdf")
        self.run_command("check_result.py", "case.json", "result.json", "print/missing.pdf", success=False)
        self.save("result.json", {"case_id":"demo-optical-bench", "status":"example"})
        self.run_command("check_result.py", "case.json", "result.json", "v1/figure.svg", success=False)

    def test_three_relation_endings(self):
        spec = self.recipe("bench.json")
        for kind in ("flow", "inhibit", "associate"):
            spec["edges"][0]["kind"] = kind
            self.save("bench.json", spec)
            self.build(kind)
            edge = ET.parse(str(self.root/kind/"figure.svg")).xpath("//*[@id='beam']")[0]
            names = [ET.QName(child).localname for child in edge]
            self.assertEqual("polygon" in names, kind == "flow")
            self.assertEqual("line" in names, kind == "inhibit")

    def test_quantity_matches_only_cited_condition_and_unit(self):
        (self.root/"values.txt").write_text("Lamp A: 520 nm\nLamp B: 999 nm\n", encoding="utf-8")
        spec = self.recipe("bench.json")
        spec["sources"]["A"] = {"file":"values.txt", "lines":[1,1]}
        spec["sources"]["B"] = {"file":"values.txt", "lines":[2,2]}
        lamp = spec["nodes"][0]
        lamp["refs"].append("A")
        for label, ok, version in [("520 nm", True, "valid"), ("999 nm", False, "wrong-row"),
                                   ("520 µm", False, "wrong-unit"), ("−520 nm", False, "wrong-sign")]:
            lamp["lines"] = [label]
            self.save("bench.json", spec)
            self.build(version, success=ok)
        checks = self.recipe("valid/provenance.json")["quantity_checks"]
        self.assertEqual(checks[0]["refs"], ["A"])
        self.assertEqual(checks[0]["status"], "matched")

    def test_table_header_and_edited_text(self):
        (self.root/"values.csv").write_text("key,value (nm)\nA,520\n", encoding="utf-8")
        self.build()
        edit = self.recipe("revision.json")
        edit["sources"]["reading"] = {"file":"values.csv", "select":["key","A"]}
        edit["changes"] = [{"id":"lamp.text.1","field":"#text","before":"Lamp","after":"Lamp 520 nm",
                            "refs":["reading"]}]
        self.save("edit.json", edit)
        self.run_command("figure.py", "edit", "edit.json", ".", "good")
        edit["changes"][0]["after"] = "Lamp 520 ms"
        self.save("edit.json", edit)
        self.run_command("figure.py", "edit", "edit.json", ".", "bad", success=False)

    def test_equivalent_units_and_compound_dimensions(self):
        spec = self.recipe("bench.json")
        (self.root/"measure.txt").write_text("520 nm; 2 × 10⁻³ mg mL⁻¹; 1,200 Hz", encoding="utf-8")
        spec["sources"]["reading"] = {"file":"measure.txt","lines":[1,1]}
        lamp = spec["nodes"][0]
        lamp["refs"].append("reading")
        for i,(label, ok) in enumerate([("0.52 µm", True), ("0.002 mg mL⁻¹", True),
                                        ("0.002 mg s⁻¹", False), ("200 Hz", False)]):
            lamp["lines"] = [label]
            self.save("bench.json", spec)
            self.build(f"reading-{i}", success=ok)
        record = self.recipe("reading-0/provenance.json")["quantity_checks"][0]
        self.assertEqual((record["status"], record["cited"]), ("equivalent", "520 nm"))

    def test_pdf_quote_is_located_on_named_page(self):
        self.build()
        self.run_command("export.py", "v1/figure.svg", "print")
        spec = self.recipe("bench.json")
        source = {"file":"print/figure.pdf","page":1,"quote":"illuminates"}
        spec["sources"]["paper"] = source
        spec["edges"][0]["refs"] = ["paper"]
        self.save("bench.json", spec)
        self.build("pdf-pass")
        source["page"] = 2
        self.save("bench.json", spec)
        self.build("pdf-fail", success=False)

    def test_fitted_lines_remain_editable_and_pass_render_audit(self):
        spec = self.recipe("bench.json")
        text = "Broad spectrum reference illumination lamp"
        spec["nodes"][0]["lines"] = [text]
        self.save("bench.json", spec)
        self.build()
        xml = ET.parse(str(self.root/"v1/figure.svg"))
        lines = xml.xpath("//*[@id='lamp']/*[local-name()='text']")
        self.assertGreater(len(lines), 1)
        self.assertEqual(" ".join(el.text for el in lines), text)
        self.run_command("export.py", "v1/figure.svg", "print")
        check = self.recipe("print/export-check.json")["layout"]
        self.assertEqual(check["issues"], [])
        self.assertGreaterEqual(check["node_frames"], 3)

    def test_render_flags_existing_svg_without_changing_it(self):
        self.build()
        svg = self.root/"v1/figure.svg"
        doc = ET.parse(str(svg))
        doc.xpath("//*[@id='lamp.text.1']")[0].text = "Broad spectrum reference illumination lamp"
        doc.write(str(svg), encoding="utf-8")
        self.run_command("export.py", svg, "broken", success=False)
        report = self.recipe("broken/export-check.json")
        self.assertEqual(report["status"], "needs_layout_fix")
        issues = {i["kind"] for i in report["layout"]["issues"] if i["target"] == "lamp.text.1"}
        self.assertIn("node_text_overflow", issues)
        self.assertIn("edge_through_text", issues)
        self.assertTrue((self.root/"broken/figure.png").is_file())

    def test_long_chain_folds_without_reversing_flow_and_preserves_print_size(self):
        names = ["Input","Gate","Lens","Filter","Mirror","Screen","Output","Camera","Signal"]
        plan = dict(case_id="fold", title="Signal path", width_mm=85, min_font_pt=7.5,
                    font="Helvetica", layout="topology", sources={"s":{"file":"notes.txt","lines":[1,1]}},
                    nodes=[dict(id=n, lines=[n], refs=["s"]) for n in reversed(names)],
                    edges=[{"id":f"step{i}", "from":a, "to":b, "kind":"flow", "label":"via", "refs":["s"]}
                           for i,(a,b) in enumerate(zip(names,names[1:]))])
        (self.root/"notes.txt").write_text(" via ".join(names))
        self.save("bench.json",plan)
        self.build()
        self.run_command("export.py","v1/figure.svg","render","--recipe","bench.json","--sources",".")
        report = self.recipe("render/export-check.json")
        self.assertEqual(report["native_connections_checked"],len(names)-1)
        self.assertGreaterEqual(report["layout"]["minimum_pdf_font_pt"],7.49)
        svg = ET.parse(str(self.root/"v1/figure.svg"))
        self.assertGreater(len(set(svg.xpath("//*[@id='layer-entities']/*/*[local-name()='rect']/@y"))),1)
        self.assertEqual(svg.xpath("//@data-to"),names[1:])
        self.run_command("export.py","v1/figure.svg","tiny","--min-font-pt","20",success=False)
        self.assertIn("font_below_minimum",{i["kind"] for i in self.recipe("tiny/export-check.json")["layout"]["issues"]})

    def test_fixed_width_branching_graph_keeps_ports_and_label_sizes(self):
        names=["Source","Gate","Left","Right","Merge","Readout"]
        links=[(0,1),(1,2),(1,3),(2,4),(3,4),(4,5)]
        spec=dict(case_id="narrow",title="Signal branches",layout="topology",width_mm=85,min_font_pt=7,
                  font="Helvetica",sources={"q":{"file":"path.txt","lines":[1,1]}},
                  nodes=[{"id":n,"lines":[n],"refs":["q"]} for n in names],
                  edges=[{"id":f"p{i}","from":names[a],"to":names[b],"kind":"flow","refs":["q"],
                          "label":"path"} for i,(a,b) in enumerate(links)])
        (self.root/"path.txt").write_text("Source to gate, left and right path, merge to readout.")
        self.save("bench.json",spec)
        self.build()
        self.run_command("export.py","v1/figure.svg","print","--recipe","bench.json","--sources",".")
        report=self.recipe("print/export-check.json")
        self.assertAlmostEqual(report["page_pt"][0]*25.4/72,85,places=2)
        self.assertGreaterEqual(report["layout"]["minimum_pdf_font_pt"],6.99)
        self.assertEqual(report["native_connections_checked"],len(links))
        doc=ET.parse(str(self.root/"v1/figure.svg"))
        for line in doc.xpath("//*[local-name()='polyline']"):
            path = [tuple(map(float,p.split(","))) for p in line.get("points").split()]
            self.assertGreater(path[-1][1],path[0][1])

    def test_overlapping_labels_on_generic_svg(self):
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 200 100">'
        svg += '<text id="a" x="30" y="50">Source</text><text id="b" x="32" y="51">Readout</text></svg>'
        (self.root/"arbitrary.svg").write_text(svg)
        self.run_command("export.py", "arbitrary.svg", "overlap", success=False)
        issues = self.recipe("overlap/export-check.json")["layout"]["issues"]
        self.assertTrue(any(i["kind"] == "text_overlap" and {i["target"], i["other"]} == {"a","b"}
                            for i in issues))

    def test_external_schematic_evidence_coverage(self):
        (self.root/"s.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><g id="lamp">'
                                        '<text>520 <tspan>nm</tspan></text></g></svg>')
        (self.root/"value.txt").write_text("520 nm")
        spec = dict(case_id="external", original="s.svg",sources={"s":{"file":"value.txt","lines":[1,1]}})
        self.save("map.json", spec)
        self.run_command("audit_svg.py","map.json",".","unchecked.json",success=False)
        self.assertEqual(self.recipe("unchecked.json")["status"],"review")
        spec["elements"] = {"lamp":["s"]}
        self.save("map.json", spec)
        self.run_command("audit_svg.py","map.json",".","pass.json")
        (self.root/"value.txt").write_text("540 nm")
        self.run_command("audit_svg.py","map.json",".","fail.json",success=False)
        self.assertEqual(self.recipe("fail.json")["issues"][0]["target"],"lamp")


if __name__ == "__main__":
    unittest.main()
