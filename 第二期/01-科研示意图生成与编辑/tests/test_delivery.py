import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from lxml import etree as ET

SKILL = Path(__file__).resolve().parents[1]/"submission"


class Delivery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.inputs = self.work/"input"
        shutil.copytree(SKILL/"examples", self.inputs)
        self.case = {"case_id": "demo-optical-bench", "output_contract": {
            "fields": {"status": {"type": "string"}, "products": {"type": "array"}, "remarks": {"type": "string"}},
            "required_fields": ["status", "products"]}}
        self.handoff = {"files": {"svg": "editable/bench.svg"}, "dpi": 100,
                        "partial": {"status": "partial", "products": []},
                        "result": {"status": "done", "products": [{"$file": f} for f in ("svg","png","pdf")]}}
        self.save(self.inputs/"case.json", self.case)
        self.save(self.work/"delivery.json", self.handoff)

    @staticmethod
    def save(path, content):
        path.write_text(json.dumps(content), encoding="utf-8")

    def cmd(self, script, *args):
        return subprocess.run([sys.executable, str(SKILL/"scripts"/script), *map(str,args)], cwd=self.work,
                              capture_output=True, text=True, env=dict(os.environ, PYTHONUTF8="1"),
                              encoding="utf-8")

    def deliver(self, version, mode="build", recipe="bench.json"):
        return self.cmd("deliver.py", mode, self.inputs/"case.json", self.inputs/recipe,
                        self.work/"delivery.json", self.work/version)

    def test_build_reads_work_order_font_limit(self):
        self.case["min_font_pt"] = 7
        self.save(self.inputs/"case.json", self.case)
        self.save(self.work/"delivery.json", dict(self.handoff,min_font_pt=6))
        built = self.deliver("limited")
        self.assertEqual(built.returncode,0,built.stderr)
        recipe = json.loads((self.work/"limited/recipe.json").read_text(encoding="utf-8"))
        self.assertEqual(recipe["min_font_pt"],7)
        self.case["min_font_pt"] = 0
        self.save(self.inputs/"case.json", self.case)
        self.assertIn("min_font_pt must be",self.deliver("invalid").stderr)

    def test_complete_source_preserving_edit_and_nested_paths(self):
        case_id = self.case["case_id"]
        first = self.deliver("first")
        self.assertEqual(first.returncode, 0, first.stderr)
        svg = self.work/"first/editable/bench.svg"
        (self.inputs/"v1").mkdir()
        shutil.copyfile(svg, self.inputs/"v1/figure.svg")
        revision = json.loads((self.inputs/"revision.json").read_text())
        revision["case_id"] = case_id
        self.save(self.inputs/"revision.json", revision)
        second = self.deliver("second", "edit", "revision.json")
        self.assertEqual(second.returncode, 0, second.stderr)
        out = self.work/"second"
        actual = json.loads((out/"result.json").read_text())
        self.assertEqual(actual, {"case_id": case_id, "status": "done",
                                  "products": ["editable/bench.svg", "figure.png", "figure.pdf"]})
        self.assertTrue(all((out/p).stat().st_size > 0 for p in actual["products"]))
        edited = ET.parse(str(out/actual["products"][0]))
        self.assertEqual(edited.xpath("//*[@id='sample']")[0].attrib.pop("opacity"), "0.75")
        self.assertEqual(ET.tostring(edited, method="c14n"), ET.tostring(ET.parse(str(svg)), method="c14n"))
        self.assertNotEqual(self.deliver("second").returncode, 0)
        self.assertEqual(json.loads((out/"result.json").read_text()), actual)

    def test_independent_edit_contract_and_protected_subtree(self):
        self.assertEqual(self.deliver("base").returncode,0)
        shutil.copyfile(self.work/"base/editable/bench.svg",self.inputs/"old.svg")
        revision = json.loads((self.inputs/"revision.json").read_text())
        revision.update(case_id=self.case["case_id"],original="old.svg")
        required = {"xpath":"//s:text[text()='Lamp']","field":"#text","before":"Lamp","after":"Light"}
        self.case["edit_contract"] = {"required":[required],"preserve":[{"id":"sample"}],"only_listed":True}
        self.save(self.inputs/"case.json",self.case)
        def attempt(name,changes):
            revision["changes"] = [dict(change,refs=["request"]) for change in changes]
            self.save(self.inputs/"edit.json",revision)
            return self.deliver(name,"edit","edit.json")
        extra = {"id":"sample","field":"opacity","before":None,"after":"0.75"}
        self.assertIn("required edit",attempt("missing",[extra]).stderr)
        self.assertIn("protected SVG",attempt("protected",[required,extra]).stderr)
        self.assertIn("unrequested change",attempt("unlisted",[required,dict(extra,id="lamp")]).stderr)
        ok = attempt("valid",[required])
        self.assertEqual(ok.returncode,0,ok.stderr)
        record = json.loads((self.work/"valid/provenance.json").read_text())["record"]
        self.assertEqual(record["edit_verification"]["required_fields_checked"],1)

    def test_failed_source_leaves_partial_without_products(self):
        (self.inputs/"plan.txt").unlink()
        call = self.deliver("failed")
        self.assertNotEqual(call.returncode, 0)
        self.assertIn("missing or out-of-root source", call.stderr)
        out = self.work/"failed"
        self.assertEqual(json.loads((out/"result.json").read_text())["status"], "partial")
        self.assertEqual([p.name for p in out.iterdir()], ["result.json"])

    def test_retry_archives_partial_and_never_clobbers_manual_edits(self):
        self.handoff["dpi"] = 0
        self.save(self.work/"delivery.json",self.handoff)
        for target in ("again","modified"):
            self.assertNotEqual(self.deliver(target).returncode,0)
        first = self.work/"again"
        old = (first/"editable/bench.svg").read_bytes()
        previous = (first/"result.json").read_bytes()
        self.assertNotEqual(self.deliver("again").returncode,0)
        self.assertEqual(previous,(first/"result.json").read_bytes())
        self.assertEqual(old,(first/"editable/bench.svg").read_bytes())
        self.handoff["dpi"] = 100
        self.save(self.work/"delivery.json",self.handoff)
        external = self.work/"modified/editable/bench.svg"
        external.write_text("manual edits")
        self.assertIn("changed outside",self.deliver("modified").stderr)
        self.assertEqual(external.read_text(),"manual edits")
        good = self.deliver("again")
        self.assertEqual(good.returncode,0,good.stderr)
        backup, = first.glob("previous-*")
        self.assertEqual(old,(backup/"editable/bench.svg").read_bytes())
        self.assertEqual(previous,(backup/"result.json").read_bytes())
        self.assertEqual(json.loads((first/"result.json").read_text())["status"],"done")
        self.assertNotEqual(self.deliver("again").returncode,0)

    def test_parallel_signal_collision_repaired_before_completion(self):
        words = ["trace","reference","timing","status"]
        (self.inputs/"instrument.txt").write_text("The meter sends trace, reference, timing and status to the logger.")
        plan = dict(case_id=self.case["case_id"], layout="topology", title="Instrument signals",
                    width_mm=120, font="Helvetica", sources={"s":{"file":"instrument.txt","lines":[1,1]}},
                    nodes=[{"id":n,"lines":[n.title()],"refs":["s"]} for n in ("meter","logger")],
                    edges=[{"id":k,"from":"meter","to":"logger","kind":"flow","label":k,"refs":["s"]} for k in words])
        self.save(self.inputs/"bench.json",plan)
        result = self.deliver("parallel")
        self.assertEqual(result.returncode,0,result.stderr)
        out = self.work/"parallel"
        report = json.loads((out/"export-check.json").read_text())
        self.assertEqual(report["layout"]["issues"],[])
        self.assertEqual(report["native_connections_checked"],4)
        self.assertTrue(report["layout_retry"]["accepted"])
        self.assertIn("edge_through_text",{i["kind"] for i in report["layout_retry"]["initial_issues"]})
        saved = json.loads((out/"recipe.json").read_text())
        self.assertEqual(saved.pop("port_spacing"),32)
        self.assertEqual(saved,plan)
        self.assertEqual(json.loads((out/"result.json").read_text())["status"],"done")

    def test_split_and_join_with_channel_labels(self):
        # Same table at two print widths. Validate final artifacts, including
        # the transitions between portrait and landscape arrangements.
        names = ["Source","Splitter","Band A","Band B","Band C","Joiner","Logger"]
        (self.inputs/"labels.txt").write_text("\n".join(names),encoding="utf-8")
        self.save(self.work/"delivery.json", dict(self.handoff,dpi=300))
        for count in (2,3):
            bands = range(2,count+2)
            pairs = ([(0,1,"source")] + [(1,i,"to "+chr(i+63)) for i in bands]
                     + [(i,5,"via "+chr(i+63)) for i in bands] + [(5,6,"out")])
            rows = ["key,from,to,kind,label"]
            sources, nodes, edges = {}, [], []
            for i,(a,b,label) in enumerate(pairs):
                rows.append(f"{i},n{a},n{b},flow,{label}")
                sources[f"s{i}"] = {"file":"links.csv","select":["key",str(i)]}
                edges.append({"id":f"r{i}","from":f"n{a}","to":f"n{b}","kind":"flow","refs":[f"s{i}"]})
            (self.inputs/"links.csv").write_text("\n".join(rows),encoding="utf-8")
            for i,name in enumerate(names):
                if i==4 and count==2:
                    continue
                sources[f"l{i}"] = {"file":"labels.txt","lines":[i+1,i+1]}
                nodes.append({"id":f"n{i}","lines":[name],"refs":[f"l{i}"]})
            for mm in (92,150):
                for labeled in (False,True):
                    job = f"channels-{count}-{mm}-{labeled}"
                    with self.subTest(job=job):
                        links = [dict(e,label=p[2]) for e,p in zip(edges,pairs)] if labeled else edges
                        spec = dict(case_id=self.case["case_id"],title="Sensor channels",font="Helvetica",
                                    nodes=nodes,edges=links,layout="topology",sources=sources,
                                    width_mm=mm,min_font_pt=7)
                        self.save(self.inputs/"bench.json",spec)
                        rendered = self.deliver(job)
                        self.assertEqual(rendered.returncode,0,rendered.stderr)
                        out = self.work/job
                        check = json.loads((out/"export-check.json").read_text(encoding="utf-8"))
                        self.assertEqual(check["native_connections_checked"],len(pairs))
                        self.assertEqual(check["layout"]["issues"],[])
                        self.assertGreaterEqual(check["layout"]["minimum_pdf_font_pt"],6.99)
                        self.assertAlmostEqual(check["page_pt"][0]*25.4/72,mm,places=2)
                        svg = ET.parse(str(out/"editable/bench.svg"))
                        self.assertEqual({(n.get("data-from"),n.get("data-to")) for n in svg.xpath("//*[@data-from]")},
                                         {(e["from"],e["to"]) for e in links})
                        if labeled:
                            labels = svg.xpath("//*[local-name()='text']/text()")
                            for _,_,label in pairs:
                                self.assertEqual(labels.count(label),1)

    def test_contract_optional_and_nested_required(self):
        result = self.work/"result.json"
        self.save(result, {"case_id": self.case["case_id"], "summary": {"text": "observed"}})
        for contract, valid in [
            ({"type": "object", "properties": {"summary": {"type":"object"}, "extra": {"type":"string"}},
              "required": ["summary"]}, True),
            ({"summary": {"text": "description", "sources": []}}, False),
            ({"fields": [{"name":"summary","type":"array"}], "required": ["summary"]}, False),
        ]:
            self.case["output_contract"] = contract
            self.save(self.inputs/"case.json", self.case)
            check = self.cmd("check_result.py", self.inputs/"case.json", result, "input/bench.json")
            self.assertEqual(check.returncode == 0, valid, check.stderr)

    def test_stale_artifact_in_nested_result_leaves_partial(self):
        self.handoff["result"]["products"] = [{"path":"obsolete.svg","label":"diagram"}]
        self.save(self.work/"delivery.json", self.handoff)
        call = self.deliver("stale")
        self.assertNotEqual(call.returncode, 0)
        self.assertIn("obsolete.svg", call.stderr)
        self.assertEqual(json.loads((self.work/"stale/result.json").read_text())["status"], "partial")

    def test_visual_pdf_page_and_review(self):
        import fitz
        import hashlib
        pdf = self.inputs/"figure.pdf"
        with fitz.open() as document:
            document.new_page()
            document.save(pdf)
        recipe = json.loads((self.inputs/"bench.json").read_text())
        locator = {"file":"figure.pdf", "page":99, "locator":"panel A"}
        recipe["sources"]["path"] = locator
        for version in ("absent", "unreviewed", "reviewed"):
            self.save(self.inputs/"bench.json", recipe)
            result = self.deliver(version)
            if version == "absent":
                self.assertIn("outside 1..1", result.stderr)
                locator["page"] = 1
            elif version == "unreviewed":
                self.assertIn("needs review", result.stderr)
                locator["visual_review"] = {"sha256":hashlib.sha256(pdf.read_bytes()).hexdigest(),
                                            "observation":"Synthetic test acknowledgement of this page."}
            else:
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_existing_wrong_file_and_unused_visual_reference(self):
        plan = json.loads((self.inputs/"bench.json").read_text())
        plan["sources"]["unused"]={"file":"plan.txt","locator":"background material"}
        self.save(self.inputs/"bench.json",plan)
        self.handoff["result"]["editable_file"]={"$file":"png"}
        self.save(self.work/"delivery.json",self.handoff)
        self.assertIn("does not reference the published svg",self.deliver("wrong_type").stderr)
        self.handoff["result"]["editable_file"]={"$file":"svg"}
        self.save(self.work/"delivery.json",self.handoff)
        good = self.deliver("right_type")
        self.assertEqual(good.returncode,0,good.stderr)

    def test_read_case_keeps_files_fields_and_task(self):
        (self.inputs/"task.md").write_text("Inspect the optical path", encoding="utf-8")
        result = self.cmd("read_case.py", self.inputs/"case.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["task"], "Inspect the optical path")
        csv = next(item for item in data["materials"] if item["file"] == "components.csv")
        self.assertIn("role", csv["columns"])

    def test_visible_content_verified_independently_of_metadata(self):
        plan = json.loads((self.inputs/"bench.json").read_text())
        (self.inputs/"gain.csv").write_text("unit,gain\nAmber,4\nBlue,3\n")
        plan["panels"] = [{"chart":{"data_file":"gain.csv","x":"unit","y":"gain","ylabel":"Gain (dB)"}}]
        recipe = self.inputs/"bench.json"
        self.save(recipe, plan)
        result = self.deliver("master")
        self.assertEqual(result.returncode, 0, result.stderr)
        for i,(xpath,field,wrong) in enumerate([
                ("//*[@id='p1.lamp.text.1']", "text", "Lmp"),
                ("//*[@id='p1.layer-legend']/*[1]/*[1]", "fill", "red"),
                ("//*[@id='p1.beam']/*[local-name()='polygon']", "style", "opacity:0.0"),
                ("//*[@data-category='Blue']/*[1]", "height", "NaN"),
                ("//*[@data-category='Amber']/*[last()]", "text", "Blue"),
                ("//*[text()='Gain (dB)']", "text", "Gain (V)"),
                ("//*[@data-category='Blue']/*[last()]", "x", "40")]):
            svg = ET.parse(str(self.work/"master/editable/bench.svg"))
            node, = svg.xpath(xpath)
            if field == "text":
                node.text = wrong
            else:
                node.set(field, wrong)
            changed = self.work/"changed.svg"
            svg.write(str(changed))
            out = self.work/f"wrong-{i}"
            proc = self.cmd("export.py",changed,out,"--recipe",recipe,"--sources",self.inputs)
            self.assertNotEqual(proc.returncode,0)
            self.assertEqual(json.loads((out/"export-check.json").read_text())["status"],"failed")
        plan["palette"]["Source"] = plan["palette"]["Specimen"].upper()
        self.save(recipe, plan)
        self.assertIn("legend color shared",self.deliver("duplicate").stderr)

    def test_mixed_panels_read_csv_and_verify_rendered_bars(self):
        plan = json.loads((self.inputs/"bench.json").read_text())
        (self.inputs/"gain.csv").write_text("mode,gain\nLow,-2\nHigh,7\n")
        plan["panels"] = [{"figure":{"type":"chart","panel_label":"b"},
                           "chart":{"kind":"bar","data_file":"gain.csv","x":"mode","y":["gain"]}}]
        self.save(self.inputs/"bench.json", plan)
        call = self.deliver("combined")
        self.assertEqual(call.returncode, 0, call.stderr)
        out = self.work/"combined"
        svg = ET.parse(str(out/"editable/bench.svg"))
        self.assertEqual(svg.xpath("//@data-panel-label"), ["a","b"])
        self.assertEqual(svg.xpath("//@data-value"), ["-2","7"])
        self.assertEqual(json.loads((out/"export-check.json").read_text())["panels_checked"], 2)
        svg.xpath("//*[@data-value='7']/*[local-name()='rect']")[0].set("height","2")
        svg.write(str(self.inputs/"bad.svg"),encoding="utf-8")
        plan["original"] = "bad.svg"
        self.save(self.inputs/"audit.json",plan)
        audit = self.cmd("audit_svg.py",self.inputs/"audit.json",self.inputs,self.work/"bad-check.json")
        self.assertNotEqual(audit.returncode,0)
        self.assertIn("bar geometry",(self.work/"bad-check.json").read_text())
        plan["panels"][0]["chart"]["kind"]="unknown"
        self.save(self.inputs/"bench.json", plan)
        self.assertNotEqual(self.deliver("unsupported").returncode,0)
        self.assertEqual(json.loads((self.work/"unsupported/result.json").read_text())["status"],"partial")
