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

    def test_failed_source_leaves_partial_without_products(self):
        (self.inputs/"plan.txt").unlink()
        call = self.deliver("failed")
        self.assertNotEqual(call.returncode, 0)
        self.assertIn("missing or out-of-root source", call.stderr)
        out = self.work/"failed"
        self.assertEqual(json.loads((out/"result.json").read_text())["status"], "partial")
        self.assertEqual([p.name for p in out.iterdir()], ["result.json"])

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
