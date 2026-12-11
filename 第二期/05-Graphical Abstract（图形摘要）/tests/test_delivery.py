"""Synthetic end-to-end and mutation checks; run with Python -B."""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from lxml import etree as ET

ROOT = Path(__file__).resolve().parents[1]/"submission"
sys.path.insert(0, str(ROOT/"scripts"))
from abstract import compose
from sources import read_json, resolve_sources, write_json


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.src = self.work/"materials"
        shutil.copytree(ROOT/"examples", self.src)
        self.plan = read_json(self.src/"abstract.json")
        self.csv = self.src/"inspection.csv"
        self.out = self.work/"out"

    def page(self):
        return compose(self.plan, resolve_sources(self.plan, self.src))

    def cmd(self, *args, ok=True):
        p = subprocess.run([sys.executable, "-B", str(ROOT/"scripts/run.py"), *map(str,args)],
                           env={**os.environ, "PYTHONUTF8":"1"}, capture_output=True, text=True)
        self.assertEqual(ok, p.returncode == 0, p.stderr)
        return p.stderr

    def make(self, mode="abstract", revision="v1", ok=True, more=()):
        write_json(self.src/"plan.json", self.plan)
        return self.cmd("make", mode, self.src/"case.json", self.src/"plan.json", self.src,
                        self.src/"fields.json", self.out, "--backend", "pymupdf",
                        "--revision", revision, *more, ok=ok)

    def test_same_source_yields_same_svg_and_keyed_rows_survive_reorder(self):
        original = ET.tostring(self.page().svg)
        header, a, b = self.csv.read_text().strip().splitlines()
        self.csv.write_text("\n".join((header,b,a)))
        self.assertEqual(original, ET.tostring(self.page().svg))
        self.assertEqual(self.page().elements["result-row-1"]["displayed"], "60.0% (18/30)")

    def test_denominator_alone_reverses_result_and_conclusion(self):
        first = self.page()
        self.csv.write_text(self.csv.read_text().replace("Matte,24,30", "Matte,24,60"))
        second = self.page()
        self.assertEqual(second.elements["result-row-2"]["displayed"], "40.0% (24/60)")
        def width(page):
            node, = page.svg.xpath("//*[@id='result-row-2']/*[local-name()='rect']")
            return float(node.get("width"))
        self.assertAlmostEqual(width(first), 2*width(second))
        self.assertIn("higher for Gloss than for Matte", second.elements["conclusion"]["text"])
        self.csv.write_text(self.csv.read_text().replace("Matte,24,60", "Matte,24,40"))
        self.assertIn("equal for", self.page().elements["conclusion"]["text"])

    def test_invalid_rows(self):
        data = self.csv.read_text()
        for replacement, message in (("Matte,24,0", "denominator"), ("Matte,31,30", "numerator"),
                                     ("Matte,NaN,30", "non-finite"), ("Gloss,24,30", "one row")):
            with self.subTest(replacement=replacement):
                self.csv.write_text(data.replace("Matte,24,30", replacement))
                with self.assertRaisesRegex(ValueError, message):
                    self.page()

    def test_signed_measurements_and_mixed_context(self):
        chart = self.plan["result"]["chart"]
        chart.update(kind="measurement", columns=dict(label="group", value="reading", unit="unit",
                                                      condition="condition", measure="measure"))
        data = "group,reading,unit,measure,condition\nGloss,-2,mm,Displacement,Loaded\nMatte,4,mm,Displacement,Loaded\n"
        self.csv.write_text(data)
        page = self.page()
        self.assertEqual(page.scale["domain"], ["-2","4"])
        self.assertLess(page.elements["result-row-1"]["end_x"], page.scale["zero_x"])
        self.assertGreater(page.elements["result-row-2"]["end_x"], page.scale["zero_x"])
        for bad, msg in (("4,cm,Displacement,Loaded","unit"), ("4,mm,Displacement,Idle","condition"),
                         ("4,mm,Thickness,Loaded","measure")):
            self.csv.write_text(data.replace("4,mm,Displacement,Loaded", bad))
            with self.assertRaisesRegex(ValueError, "mixed "+msg):
                self.page()

    def test_qualitative_association_rendered_without_arrowhead(self):
        self.plan["sources"]["observation"] = {"file":"notes.txt","lines":[6,6]}
        self.plan["result"] = {"relations":[dict(subject="Surface finish", predicate="Associated with",
                                                 object="Pass rate", kind="associate", refs=["observation"])]}
        self.plan["conclusion"] = dict(text="This comparison applies to this batch.", refs=["scope"])
        self.make()
        xml = ET.parse(str(self.out/"v1/master/figure.svg"))
        relation, = xml.xpath("//*[@id='relationship-1']")
        self.assertFalse(relation.xpath(".//*[local-name()='polygon']"))
        self.assertEqual(len(relation.xpath(".//*[local-name()='polyline']")), 1)

    def test_estimates_retain_source_intervals_and_cross_zero(self):
        import fitz
        (self.src/"load.txt").write_text("Compare coating offset under load.\nMeasure offset at the fixed load.\n"
                                         "Scope: the two specimens tested.", encoding="utf-8")
        self.plan["sources"] = {k:self.plan["sources"][k] for k in ("matte","gloss")}
        for i,role in enumerate(("question","method","scope"),1):
            self.plan["sources"][role] = dict(file="load.txt",lines=[i,i])
        self.plan.update(question=dict(text="How did coating offset differ under load?",refs=["question"]),
                         method=[dict(text="Measure offset at the fixed load.",refs=["method"])],
                         conclusion=dict(compare="two_groups",scope=dict(text="Scope: the two specimens tested.",refs=["scope"])))
        chart = self.plan["result"]["chart"]
        chart.update(kind="measurement",columns=dict(label="group",condition="condition",measure="measure",
                     value="estimate",unit="unit",low="lower",high="upper",interval="interval_type"))
        data = ("group,estimate,lower,upper,unit,interval_type,measure,condition\n"
                "Gloss,-1.0,-3.0,1.5,mm,95% CI,Offset,Loaded\nMatte,3.0,2.5,5.0,mm,95% CI,Offset,Loaded\n")
        self.csv.write_text(data,encoding="utf-8")
        self.make()
        with fitz.open(self.out/"v1/print/figure.pdf") as doc:
            page_text = " ".join(doc[0].get_text().split())
            for item in ("95% CI", "-1.0 mm", "[-3.0, 1.5]", "[2.5, 5.0]"):
                self.assertIn(item,page_text)
        record = read_json(self.out/"v1/master/provenance.json")
        self.assertEqual(record["scale"]["domain"], ["-3.0","5.0"])
        a,b = record["scale"]["range_svg"]
        xml = ET.parse(str(self.out/"v1/master/figure.svg"))
        wick, = xml.xpath("//*[@id='result-row-1-interval']")
        self.assertAlmostEqual(float(wick.get("x1")), a)
        self.assertAlmostEqual(float(wick.get("x2")), a+(b-a)*4.5/8)
        self.csv.write_text(data.replace("2.5,5.0","6.0,5.0"),encoding="utf-8")
        self.assertIn("interval", self.make(revision="invalid",ok=False))

    def test_five_groups_fit_requested_short_page(self):
        import fitz
        self.plan["size_mm"] = [180,70]
        chart = self.plan["result"]["chart"]
        groups = ["Gloss","Matte","Satin","Clear","Tint"]
        self.plan["conclusion"] = dict(text="Tint had the highest observed pass rate in this batch.",
                                       refs=["scope", *groups])
        self.csv.write_text("group,passed,inspected,measure,condition\n"+"".join(
            f"{group},{i},10,Pass rate,Fixed light\n" for i,group in enumerate(groups,1)),encoding="utf-8")
        chart["rows"] = groups
        for group in groups:
            self.plan["sources"][group] = dict(file="inspection.csv",select=["group",group])
        self.make()
        with fitz.open(self.out/"v1/print/figure.pdf") as doc:
            self.assertAlmostEqual(doc[0].rect.height*25.4/72,70,places=2)
            text = doc[0].get_text()
            for i,group in enumerate(groups,1):
                self.assertIn(group,text)
                self.assertIn(f"{10*i}.0% ({i}/10)",text)
        self.assertEqual(read_json(self.out/"v1/print/export-check.json")["layout"]["issues"],[])

    def test_missing_evidence_and_export_failure_keep_accurate_status(self):
        self.plan["sources"]["rule"]["quote"] = "different text"
        self.make(ok=False)
        record = read_json(self.out/"result.json")
        self.assertEqual(record["status"], "failed")
        self.assertIsNone(record["main_result"])
        del self.plan["sources"]["rule"]["quote"]
        self.make(revision="v2", more=("--require-font","UnavailableFace"), ok=False)
        record = read_json(self.out/"result.json")
        self.assertEqual(record["status"], "partial")
        self.assertTrue((self.out/record["main_result"]).is_file())
        self.assertIsNone(record["exports"]["pdf"])
        self.assertTrue(record["issues"])

    def test_contract_and_rendered_artifacts(self):
        import fitz
        from PIL import Image
        self.make(more=("--require-embedded-fonts",))
        candidate = read_json(self.out/"result.json")
        with fitz.open(self.out/candidate["exports"]["pdf"]) as doc:
            self.assertEqual(len(doc), 1)
            self.assertAlmostEqual(doc[0].rect.width*25.4/72, 180, places=1)
            text = doc[0].get_text()
            self.assertIn("60.0% (18/30)", text)
            self.assertIn("80.0% (24/30)", text)
        with Image.open(self.out/candidate["exports"]["png"]) as im:
            self.assertEqual(im.size, (2126,1182))
        candidate.update(status="completed", uncertainty=[])
        context = (self.src/"case.json", self.work/"candidate.json", self.out/"v1/run.json")
        write_json(context[1], candidate)
        self.cmd("finalize", *context)
        self.assertEqual(read_json(self.out/"result.json"), candidate)
        write_json(context[1], candidate | {"main_result":"v0/stale.svg"})
        self.assertIn("wrong artifact", self.cmd("finalize", *context, ok=False))
        write_json(context[1], {k:v for k,v in candidate.items() if k != "exports"})
        self.assertIn("missing contract", self.cmd("finalize", *context, ok=False))
        write_json(context[1], candidate)
        (self.out/candidate["exports"]["pdf"]).write_bytes(b"stale render")
        self.assertIn("changed since", self.cmd("finalize", *context, ok=False))

    def test_pixel_viewport_preserves_print_size_and_vector_coordinates(self):
        import fitz
        import export
        for width, height, view in (("1200","675",'viewBox="0 0 1200 675"'),
                                    ("1200px","675px",""), ("12.5in","675px","")):
            with self.subTest(width=width, height=height):
                svg = self.work/"original.svg"
                svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" {view}>'
                               '<rect x="120" y="100" width="200" height="35" fill="red"/>'
                               '<text x="120" y="200">Editable legend</text></svg>', encoding="utf-8")
                pdf = self.work/"test.pdf"
                before = svg.read_bytes()
                export.convert(svg, pdf, "pymupdf")
                with fitz.open(pdf) as doc:
                    self.assertAlmostEqual(doc[0].rect.width, 900, places=2)
                    self.assertAlmostEqual(doc[0].rect.height, 506.25, places=2)
                    rect = doc[0].get_drawings()[0]["rect"]
                    for got, wanted in zip(rect, [90,75,240,101.25]):
                        self.assertAlmostEqual(got, wanted, places=2)
                    self.assertIn("Editable legend", doc[0].get_text())
                self.assertEqual(svg.read_bytes(), before)

    def test_guarded_source_preserving_edit(self):
        self.make()
        original = self.src/"starter.svg"
        shutil.copyfile(self.out/"v1/master/figure.svg", original)
        xpath = "//*[@id='result-row-1']/*[local-name()='rect']"
        change = dict(xpath=xpath, field="fill", before="#09645c", after="#117a72", refs=["edit"])
        self.plan = dict(case_id="demo-optics", original="starter.svg", changes=[change],
                         sources={"edit":dict(file="notes.txt",lines=[7,7])})
        self.make("edit", "revision")
        after = ET.parse(str(self.out/"revision/master/figure.svg"))
        rect, = after.xpath(xpath)
        self.assertEqual(rect.get("fill"), "#117a72")
        rect.set("fill", change["before"])
        self.assertEqual(ET.tostring(after, method="c14n"), ET.tostring(ET.parse(str(original)), method="c14n"))
        change["before"] = "#abcdef"
        self.assertIn("expected", self.make("edit", "conflict", ok=False))
        self.assertFalse((self.out/"conflict/master/figure.svg").exists())

    def test_imported_bar_revision_keeps_signed_scale_and_actual_source(self):
        (self.src/"readings.csv").write_text("group,offset_mm\nFilm,-2\n",encoding="utf-8")
        (self.src/"diagram.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="240px" height="180px" viewBox="0 0 240 180">'
            '<g id="offset"><rect x="30" y="65" width="20" height="20" fill="#09645c"/>'
            '<text x="60" y="80">-2 mm</text></g></svg>', encoding="utf-8")
        self.plan = dict(case_id="demo-optics",original="diagram.svg",
                         sources={"edit":dict(file="notes.txt",lines=[7,7])},
                         changes=[dict(xpath="//*[@id='offset']/s:rect",field="fill",
                                       before="#09645c",after="#117a72",refs=["edit"])])
        spec = dict(case_id="demo-optics", sources={"film":dict(file="readings.csv",select=["group","Film"])},
                    elements={"offset":["film"]}, bars=[dict(id="offset",source="film",column="offset_mm",
                                                             axis="y",domain=[-4,4],range=[105,25])])
        path = self.src/"map.json"
        write_json(path,spec)
        self.make("edit",more=("--audit-map",path))
        audited = read_json(self.out/"v1/audit.json")
        self.assertEqual(audited["bar_checks"][0]["position"],65)
        self.assertEqual(audited["bar_checks"][0]["length"],20)
        self.plan["changes"].append(dict(xpath="//*[@id='offset']/s:rect",field="height",
                                         before="20",after="10",refs=["edit"]))
        self.assertIn("issues",self.make("edit","short",ok=False,more=("--audit-map",path)))
        self.assertIn("expected position",read_json(self.out/"short/audit.json")["issues"][0]["issue"])
        self.assertEqual(read_json(self.out/"result.json")["status"],"partial")


if __name__ == "__main__":
    unittest.main()
