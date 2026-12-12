"""Exercises an independent SVG author's text, viewport and edit constraints."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import fitz
from lxml import etree as ET

SCRIPTS = Path(__file__).resolve().parents[1]/"submission"/"scripts"
NS = "{http://www.w3.org/2000/svg}"


class ExternalEdit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.original = self.work/"original.svg"
        self.original.write_text('''<svg xmlns="http://www.w3.org/2000/svg" width="360px" height="160">
            <!-- coordinate reference -->
            <g id="layer" transform="translate(8 8)">
              <switch>
                <text systemLanguage="de" x="8" y="30"><tspan id="de">Spule</tspan></text>
                <text x="8" y="30" font-size="16"><tspan id="default">Coil</tspan></text>
              </switch>
              <text id="protected" x="10" y="105" font-size="16">Sensor</text>
            </g>
        </svg>''',encoding="utf-8")
        (self.work/"task.md").write_text("Rename Coil to Solenoid. Keep the sensor label.",encoding="utf-8")
        self.rule = {"id":"default","field":"#text","before":"Coil","after":"Solenoid"}
        self.case = {"case_id":"device","output_contract":["status","pdf","png","editable_file"],
                     "edit_contract":{"required":[self.rule],"preserve":[{"id":"protected"}],"only_listed":True}}
        self.plan = {"case_id":"device","original":"original.svg",
                     "sources":{"request":{"file":"task.md","lines":[1,1]}},
                     "changes":[dict(self.rule,refs=["request"])]}
        self.hand = {"language":"en","width_mm":90,"min_font_pt":7,"dpi":100,
                     "partial":{"status":"partial"},
                     "result":{"status":"complete","pdf":{"$file":"pdf"},
                               "png":{"$file":"png"},"editable_file":{"$file":"svg"}}}

    def deliver(self, name, ok=True):
        for part, content in zip(("case","plan","hand"),(self.case,self.plan,self.hand)):
            (self.work/(part+".json")).write_text(json.dumps(content),encoding="utf-8")
        run = subprocess.run([sys.executable,"-B",str(SCRIPTS/"deliver.py"),"edit","case.json",
                              "plan.json","hand.json",name],cwd=self.work,
                             capture_output=True, encoding="utf-8",errors="replace",timeout=90,
                             env=dict(os.environ,PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(run.returncode==0,ok,run.stderr)
        self.assertEqual(self.read(name,"result")["status"],"complete" if ok else "partial")
        return run.stderr

    def read(self, name, role):
        return json.loads((self.work/name/(role+".json")).read_text(encoding="utf-8"))

    def test_english_output_keeps_all_languages_in_source_and_checks_target(self):
        raw = self.original.read_bytes()
        self.deliver("ok")
        self.assertEqual(self.original.read_bytes(),raw)
        tree = ET.parse(str(self.work/"ok/figure.svg"))
        self.assertEqual(tree.getroot().get("viewBox"),"0 0 360 160")
        self.assertEqual([e.text for e in tree.iter(NS+"tspan")],["Spule","Solenoid"])
        with fitz.open(self.work/"ok/figure.pdf") as doc:
            self.assertAlmostEqual(doc[0].rect.width*25.4/72,90,places=2)
            self.assertEqual(doc[0].get_text().split(),["Solenoid","Sensor"])
        self.assertEqual(self.read("ok","export-check")["layout"]["edited_labels_checked"],1)
        self.hand["language"]="de-DE"
        self.assertIn("outside the selected language",self.deliver("wrong-language",False))
        self.plan["changes"][0].update(id="de",before="Spule",after="Magnet")
        self.rule.update(id="de",before="Spule",after="Magnet")
        self.deliver("de")
        with fitz.open(self.work/"de/figure.pdf") as doc:
            self.assertEqual(doc[0].get_text().split(),["Magnet","Sensor"])

    def test_inconsistent_viewport_and_legacy_pixel_scale(self):
        self.case["width_mm"]=100
        self.assertIn("width_mm differs",self.deliver("conflict",False))
        self.case.pop("width_mm")
        self.hand.pop("width_mm")
        self.deliver("px")
        with fitz.open(self.work/"px/figure.pdf") as doc:
            self.assertAlmostEqual(doc[0].rect.width,270,places=2)
        self.assertNotIn(b"viewBox", (self.work/"px/figure.svg").read_bytes())

    def test_strictest_print_limit_survives_handoff(self):
        # At 90 mm these two 16-unit labels print at 11.34 pt.
        for name, limits in (("work-order",self.case), ("recipe",self.plan)):
            with self.subTest(name=name), patch.dict(limits,min_font_pt=12):
                self.deliver(name,False)
                issues=self.read(name,"export-check")["layout"]["issues"]
                self.assertTrue(any(i["kind"]=="font_below_minimum" and i["required_pt"]==12
                                    for i in issues),issues)
        self.case["min_font_pt"]=11
        self.deliver("large-enough")
        self.assertEqual(self.read("large-enough","recipe")["min_font_pt"],11)

    def test_inherited_and_transitive_rendering_changes(self):
        raw = self.original.read_text(encoding="utf-8")
        raw = raw.replace("<!-- coordinate reference -->",'''<defs>
          <linearGradient id="shade"><stop id="tone" stop-color="red" offset="0"/></linearGradient>
          <rect id="symbol" width="20" height="10" fill="url(#shade)"/>
          <g id="icon"><use href="#symbol"/></g></defs>''')
        raw = raw.replace('<text id="protected"','<use id="indicator" href="#icon"/><text id="protected"')
        self.original.write_text(raw,encoding="utf-8")
        self.case["edit_contract"].update(only_listed=False,preserve=[{"id":"indicator"}])
        for i,(key,field,old,new) in enumerate([
                ("layer","transform","translate(8 8)","translate(9 8)"),
                ("tone","stop-color","red","blue"),("symbol","width","20","50")]):
            self.plan["changes"][1:] = [dict(id=key,field=field,before=old,after=new,refs=["request"])]
            self.assertIn("protected SVG",self.deliver(f"change{i}",False))


if __name__ == "__main__":
    unittest.main()
