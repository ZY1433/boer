"""Exercise recipe errors, source-preserving editing and the actual installed CLI."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from lxml import etree as ET

BASE = Path(__file__).resolve().parents[1]/"submission"
EXAMPLE = BASE/"examples"
sys.path.insert(0,str(BASE/"scripts"))
from finish import finish
from check_result import check, initial_result
from draw import branch_caption, fit_lines, render, width
from geometry import audit_layout
from model import analyze
from routing import node_ports
from sources import read_json, resolve_sources
from svg_edit import assign, edit, verify_scope
from stage_layout import place_stages
from verify_topology import route_review, verify
from compare_checks import variants


def build(spec):
    return analyze(spec,resolve_sources(spec,EXAMPLE),EXAMPLE)


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.spec = read_json(EXAMPLE/"loop.json")

    def test_reversed_source_ports(self):
        e = self.spec["edges"][0]
        e["from"],e["to"] = e["to"],e["from"]
        with self.assertRaisesRegex(ValueError,"connection table differs"):
            build(self.spec)
        del self.spec["connection_table"]
        with self.assertRaisesRegex(ValueError,"port direction"):
            build(self.spec)

    def test_missing_source_row(self):
        self.spec["edges"].pop()
        with self.assertRaisesRegex(ValueError,"missing"):
            build(self.spec)

    def test_connection_cites_its_own_source_row(self):
        _,_,table = build(self.spec)
        self.assertEqual(table["bindings"]["F1"], {"candidate_line_ends":[2],"matching_refs":{"F1":[2]}})
        self.spec["edges"][0]["refs"] = ["units","F2"]
        with self.assertRaisesRegex(ValueError,"F1: cited row"):
            build(self.spec)
        # Text citations may supplement an independently matched table row.
        self.spec["edges"][0]["refs"] = ["units"]
        self.assertEqual(build(self.spec)[2]["bindings"]["F1"]["candidate_line_ends"],[2])

    def test_rendered_evidence_mapping(self):
        routes,_,_ = build(self.spec)
        for item in ("F1","pump"):
            xml = render(self.spec,routes)
            xml.xpath("//*[@id=$key]",key=item)[0].set("data-sources","F2")
            with self.subTest(item=item), self.assertRaisesRegex(ValueError,"rendered source refs differ"):
                verify(self.spec,xml,EXAMPLE)

    def test_visible_ink_and_labels_must_match(self):
        routes,_,_ = build(self.spec)
        mutations = [
            ("R1","/*[local-name()='path']","remove",None),
            ("R1","/*[local-name()='path']","d","M 0,0"),
            ("F1","","display","none"),
            ("F1","/*[local-name()='polyline']","stroke","#ff0000"),
            ("tank","","transform","translate(0 15)"),
            ("pump.text.1","","text","Wrong pump"),
            ("layer.connections","","style","opacity:0"),
            ("layer.legend","/*[local-name()='text'][1]","text","Gas"),
        ]
        for key, selector, field, value in mutations:
            with self.subTest(key=key,field=field):
                xml = render(self.spec,routes)
                target, = xml.xpath("//*[@id=$key]"+selector,key=key)
                if field == "remove":
                    target.getparent().remove(target)
                elif field == "text":
                    target.text = value
                else:
                    target.set(field,value)
                with self.assertRaisesRegex(ValueError,key):
                    verify(self.spec,xml,EXAMPLE)

    def test_wrong_quantity_and_unit(self):
        for value in ("21 mL/min","12 L/min"):
            self.spec["nodes"][1]["lines"][-1] = value
            with self.assertRaisesRegex(ValueError,"unsupported"):
                build(self.spec)

    def test_route_is_independent_of_step_order(self):
        del self.spec["connection_table"]
        # This fixture deliberately declares three both-way ports/steps.
        for n in self.spec["nodes"]:
            for p in n["ports"].values():
                p[1] = "both"
        for e in self.spec["edges"][:3]:
            e["kind"] = "sequence"
        with self.assertRaisesRegex(ValueError,"cyclic step precedence"):
            build(self.spec)
        self.spec["edges"][2]["kind"] = "return"
        build(self.spec)

    def test_two_outlets_on_same_face_and_swapped_drawing(self):
        outlets = self.spec["nodes"][2]["ports"]
        outlets.update(reject=["E","out",0.25],filtrate=["E","out",0.75])
        routes,_,_ = build(self.spec)
        self.assertEqual(routes["R1"][0],(698,109))
        self.assertEqual(routes["F3"][0],(698,147))
        xml = render(self.spec,routes)
        self.assertEqual(verify(self.spec,xml,EXAMPLE)["checked_edges"],4)
        self.assertIn("filter.reject → tank.return", "".join(xml.getroot().itertext()))
        line = xml.xpath("//*[@id='F3']/*[local-name()='polyline']")[0]
        coords = line.get("points").split()
        line.set("points"," ".join(["698,109",*coords[1:]]))
        with self.assertRaisesRegex(ValueError,"F3: rendered endpoints"):
            verify(self.spec,xml,EXAMPLE)

    def test_off_center_port_ends_on_visible_curved_or_sloped_surface(self):
        n = self.spec["nodes"][0]
        n["ports"]["return"] = ["N","in",0.25]
        for shape,top in (("vessel",100-10*(.75**.5)),("decision",109),("milestone",90)):
            n["shape"] = shape
            with self.subTest(shape=shape):
                routes,_,_ = build(self.spec)
                self.assertAlmostEqual(routes["R1"][-1][0],78)
                self.assertAlmostEqual(routes["R1"][-1][1],top)
                verify(self.spec,render(self.spec,routes),EXAMPLE)

    def test_invalid_port_positions(self):
        n = self.spec["nodes"][2]
        for fraction in (False,0,1,float("nan"),"0.3"):
            n["ports"]["reject"] = ["E","out",fraction]
            with self.subTest(fraction=fraction), self.assertRaisesRegex(ValueError,"port fraction"):
                node_ports(n)
        n["ports"].update(reject=["E","out",0.25],filtrate=["E","out",0.25])
        with self.assertRaisesRegex(ValueError,"overlapping ports"):
            build(self.spec)

    def test_overlap(self):
        self.spec["nodes"][1]["box"] = self.spec["nodes"][0]["box"]
        with self.assertRaisesRegex(ValueError,"overlapping units"):
            build(self.spec)

    def test_wrap_preserves_mixed_labels(self):
        lines,size = fit_lines(["Stage 1","Capture a reference image"],164,59,"capture")
        self.assertEqual(" ".join(lines),"Stage 1 Capture a reference image")
        self.assertGreaterEqual(size,11)
        lines,_ = fit_lines(["参考图采集之后同时计算两种校正结果"],100,70,"capture")
        self.assertGreater(len(lines),1)
        self.assertEqual("".join(lines),"参考图采集之后同时计算两种校正结果")

    def test_decision_keeps_chinese_text_clear_of_slopes_and_checks_pdf(self):
        label = "残差是否在允许范围内？"
        lines,size = fit_lines([label],216*.6,86*.5,"check",(216,86))
        self.assertEqual("".join(lines),label)
        self.assertLessEqual(max(width(line,size) for line in lines)/216+len(lines)*1.22*size/86,.96)
        self.assertEqual(branch_caption("否，超出允许范围后重新采集参考图像"),"否")
        self.assertEqual(branch_caption("合格"),"合格")
        self.assertEqual(branch_caption("不满足任一条件时需要人工核对"),"")
        svg = ET.fromstring(b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">
          <g id="layer.units"><g id="check" data-box="0 0 200 100" data-shape="decision">
          <text id="question">OK?</text></g></g></svg>""")
        for box,expected in [((90,45,110,55),[]),((20,10,40,20),["node_text_overflow"])]:
            with patch("geometry.pdf_text",return_value=("example",[("OK?",box)],9)):
                result = audit_layout(svg,None,[200,100])
                self.assertEqual([i["kind"] for i in result["issues"]],expected)

    def test_title_and_long_legend_wrap_without_losing_port_names(self):
        self.spec["title"] = "Water filtration loop with independent outlet monitoring and return regulation"
        self.spec["legend"] = {"liquid":"Forward feed and filtered water delivery to the collection vessel",
                               "return":"Return of the retained fraction through the recirculation valve"}
        self.spec["nodes"][2]["ports"].update(reject=["E","out",.23],filtrate=["E","out",.77])
        del self.spec["connection_table"]["columns"]["label"]
        self.spec["edges"][2]["label"] = ("Upper outlet returns the retained fraction via the return valve "
                                         "to the same tank without passing through the collection vessel")
        xml = render(self.spec,build(self.spec)[0])
        view_width = float(xml.getroot().get("viewBox").split()[2])
        self.assertLessEqual(view_width,180*72/25.4*13/7+.01)
        heading = xml.xpath("//*[@id='layer.title']/*[local-name()='text']/text()")
        self.assertGreater(len(heading),1)
        self.assertEqual(" ".join(heading),self.spec["title"])
        notes = xml.xpath("//*[@id='layer.legend']/*[local-name()='text']/text()")
        self.assertIn(self.spec["edges"][2]["label"]+" — filter.reject → tank.return"," ".join(notes))
        self.assertEqual(verify(self.spec,xml,EXAMPLE)["checked_edges"],4)


class DeliveryTests(unittest.TestCase):
    def test_named_field_types_and_closed_schema(self):
        case = {"case_id":"test","output_contract":{"fields":[
            {"name":"exports","type":"array"},{"key":"count","type":"integer"},
            {"field":"notes","type":"string","required":False}],"required":["exports"]}}
        check(case,{"case_id":"test","exports":["a.pdf"],"count":0})
        for field, wrong in (("count",True),("exports","a.pdf"),("notes",None)):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,field):
                check(case,{"case_id":"test","exports":[],"count":0,field:wrong})
        case["output_contract"] = {"type":"object","additionalProperties":False,
            "properties":{"case_id":{"type":"string"},"status":{"type":"string"},
                          "links":{"type":"array","items":{"type":"integer"}}},
            "required":["case_id","status","links"]}
        result = initial_result(case)
        self.assertEqual(result,{"case_id":"test","status":"partial","links":[]})
        check(case,result)
        with self.assertRaisesRegex(ValueError,"links"):
            check(case,{**result,"links":["invalid"]})

    def test_early_draft_preserves_typed_fields_and_blocks_unreviewed_values(self):
        case = read_json(EXAMPLE/"case.json")
        case["output_contract"] = {"fields":{"case_id":"string","status":"string","sources":"array",
                                             "exports":"array","scientific_review":"object","count":"integer"}}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            case_file = root/"case.json"
            case_file.write_text(json.dumps(case),encoding="utf8")
            start = [sys.executable,"-B",str(BASE/"scripts/check_result.py"),"--init",str(case_file)]
            cmd = [sys.executable,"-B",str(BASE/"scripts/run.py"),str(case_file)]
            for subdir in ("missing","valid"):
                out = root/subdir
                result = out/"result.json"
                subprocess.run([*start,str(result)],check=True,capture_output=True)
                self.assertEqual(set(case["output_contract"]["fields"])-read_json(result).keys(),set())
                recipe = root/"absent.json" if subdir == "missing" else EXAMPLE/"loop.json"
                run = subprocess.run([*cmd,str(recipe),str(EXAMPLE),str(out),"--dpi","144"],capture_output=True)
                self.assertEqual(run.returncode == 0,subdir == "valid",run.stderr)
                draft = read_json(result)
                self.assertEqual(draft["status"],"partial")
                self.assertEqual(draft["sources"],[])
                self.assertIsNone(draft["count"])
                if subdir == "missing":
                    self.assertIn("absent.json",draft["uncertainty"][0]["detail"])
            review = {"case_id":case["case_id"],"checks":["matched all four edges"],"fields":{"status":"partial"}}
            with self.assertRaisesRegex(ValueError,"review must resolve"):
                finish(case,review,out)
            review["fields"].update(sources=["provenance.json"],scientific_review={"checked":"edges"},count=4)
            finish(case,review,out)
            self.assertEqual(read_json(result)["count"],4)
            self.assertNotEqual(subprocess.run([*start,str(result)],capture_output=True).returncode,0)
            self.assertEqual(read_json(result)["count"],4)

    def test_long_route_folds_and_measures_actual_type(self):
        source = read_json(EXAMPLE/"stages/recipe.json")
        source["nodes"] = [{"id":f"n{i}", "shape":"step", "lines":["Calibration"],
                            "ports":{"a":["W","in"],"b":["E","out"]}, "refs":["acquire"]}
                           for i in range(8)]
        source["edges"] = [{"id":f"e{i}","from":f"n{i}.b","to":f"n{i+1}.a",
                            "kind":"sequence","refs":["parallel"]} for i in range(7)]
        original = copy.deepcopy(source)
        placed = place_stages(source)
        self.assertEqual(source,original)
        self.assertEqual(len({n["box"][1] for n in placed["nodes"]}),3)
        self.assertEqual(placed["nodes"][2]["ports"]["b"],["S","out"])
        self.assertEqual(place_stages({**source,"fixed_ports":True})["nodes"][2]["ports"]["b"],["E","out"])
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp)/"route.json"
            spec.write_text(json.dumps(source),encoding="utf8")
            folder = EXAMPLE/"stages"
            cmd = [sys.executable,"-B",str(BASE/"scripts/run.py"),str(folder/"case.json"),
                   str(spec),str(folder)]
            for floor in (7,12):
                out = Path(tmp)/str(floor)
                result = subprocess.run([*cmd,str(out),"--min-font-pt",str(floor)],capture_output=True)
                self.assertEqual(result.returncode == 0, floor == 7, result.stderr)
                layout = read_json(out/"exports/export-check.json")["layout"]
                self.assertGreater(layout["minimum_font_pt"],7)
                self.assertEqual(read_json(out/"topology-check.json")["checked_edges"],7)
                if floor == 12:
                    self.assertEqual(layout["issues"][0]["kind"],"small_print")

    def test_stage_layout_replays_parallel_dependencies(self):
        folder = EXAMPLE/"stages"
        recipe = read_json(folder/"recipe.json")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            cmd = [sys.executable,"-B",str(BASE/"scripts/run.py"),str(folder/"case.json"),
                   str(folder/"recipe.json"),str(folder),str(out),"--dpi","144"]
            subprocess.run(cmd,check=True,capture_output=True)
            saved = read_json(out/"recipe.json")
            self.assertEqual(saved,place_stages(recipe))
            boxes = {n["id"]:n["box"] for n in saved["nodes"]}
            self.assertEqual(boxes["correct"][0],boxes["extract"][0])
            self.assertLess(boxes["correct"][1],boxes["extract"][1])
            self.assertLess(boxes["capture"][0],boxes["correct"][0])
            self.assertLess(boxes["correct"][0],boxes["release"][0])
            self.assertEqual(saved["edges"],recipe["edges"])
            svg = ET.parse(str(out/"figure.svg"))
            self.assertEqual(verify(recipe,svg,folder)["checked_edges"],4)
            self.assertEqual(read_json(out/"exports/export-check.json")["status"],"rendered")

    def test_stage_layout_keeps_pinned_box_and_refuses_precedence_cycle(self):
        recipe = read_json(EXAMPLE/"stages/recipe.json")
        recipe["nodes"][2]["box"] = [320,0,216,82]
        resolved = place_stages(recipe)
        self.assertEqual(resolved["nodes"][2]["box"],[320,0,216,82])
        self.assertGreaterEqual(resolved["nodes"][1]["box"][1],82)
        recipe["edges"].append({"from":"release.image","to":"capture.a","kind":"sequence","id":"X"})
        with self.assertRaisesRegex(ValueError,"cyclic step precedence"):
            place_stages(recipe)

    def test_parallel_retry_keeps_all_bindings_on_wide_and_narrow_pages(self):
        folder = EXAMPLE/"retry"
        original = read_json(folder/"recipe.json")
        evidence = resolve_sources(original,folder)
        for width in (90,130,160,180,210,240):
            with self.subTest(width=width):
                source = {**original,"width_mm":width}
                spec = place_stages(source)
                routes,_,table = analyze(spec,evidence,folder)
                self.assertEqual(spec["edges"],original["edges"])
                self.assertEqual(table["bindings"]["R"]["matching_refs"],{"R":[10]})
                self.assertNotEqual(routes["A"][0],routes["B"][0])
                self.assertNotEqual(routes["C"][-1],routes["D"][-1])
                nodes = {n["id"]:n for n in spec["nodes"]}
                self.assertEqual(routes["R"][-1],node_ports(nodes["capture"])["capture.repeat"].surface)
                self.assertGreater(nodes["normalize"]["box"][3],82)
                xml = render(spec,routes)
                self.assertEqual(verify(source,xml,folder)["route_review"],[])
                height_mm = float(xml.getroot().get("height").removesuffix("mm"))
                self.assertLess(height_mm,297)  # This example used to exceed 380 mm at width 160.
                if width == 160:
                    self.assertLess(nodes["capture"]["box"][0],nodes["normalize"]["box"][0])
                    self.assertLess(nodes["normalize"]["box"][0],nodes["pair"]["box"][0])
                    self.assertLess(height_mm,230)
                diamond = xml.xpath("//*[@id='check']/*[local-name()='polygon']/@points")[0].split()
                self.assertEqual(diamond[0],diamond[-1])
                tags = xml.xpath("//*[@id='layer.annotations']/*/text()")
                self.assertIn("G Yes",tags)
                self.assertIn("R No",tags)
                reverse_order = {**spec,"edges":list(reversed(spec["edges"]))}
                self.assertEqual(analyze(reverse_order,evidence,folder)[0],routes)
        fixed = place_stages({**original,"width_mm":90,"fixed_ports":True})
        self.assertEqual([n["ports"] for n in fixed["nodes"]],[n["ports"] for n in original["nodes"]])

    def test_route_review_reports_unavoidable_crossings_and_shared_segments(self):
        main = [(0,0),(10,0)]
        self.assertEqual(route_review({"a":main,"b":[(5,-2),(5,2)]}),
                         [{"edges":["a","b"],"crossing":(5,0)}])
        self.assertEqual(route_review({"a":main,"c":[(7,0),(15,0)]}),
                         [{"edges":["a","c"],"shared_length":3}])
        self.assertEqual(route_review({"a":main,"b":[(10,0),(10,5)]}),[])

    def test_finish_checks_reviewed_paths_and_evidence_before_replacing_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            case = read_json(EXAMPLE/"case.json")
            subprocess.run([sys.executable,"-B",str(BASE/"scripts/run.py"),str(EXAMPLE/"case.json"),
                            str(EXAMPLE/"loop.json"),str(EXAMPLE),str(out),"--dpi","144"],
                           capture_output=True,check=True)
            review = {"case_id":case["case_id"],"checks":["Checked four connections against the table"],
                      "fields":{"status":"complete","editable_source":"panel.svg","exports":["panel.pdf"]}}
            (out/"panel.svg").write_bytes((out/"figure.svg").read_bytes())
            (out/"panel.pdf").write_bytes((out/"exports/figure.pdf").read_bytes())
            finish(case,review,out)
            saved = (out/"result.json").read_bytes()
            self.assertEqual(read_json(out/"result.json")["exports"],["panel.pdf"])
            (out/"wrong.pdf").write_bytes((out/"exports/figure.png").read_bytes())
            for change in ({"editable_source":"exports/figure.png"},{"exports":["missing.pdf"]},
                           {"exports":["wrong.pdf"]},{"exports":[{"path":"absent.png"}]},
                           {"artifacts":{"pdf":"exports/figure.png"}}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    finish(case,{**review,"fields":{**review["fields"],**change}},out)
                self.assertEqual((out/"result.json").read_bytes(),saved)
                self.assertEqual(read_json(out/"case-review.json"),review)
            for filename in ("provenance.json","recipe.json","topology-check.json","exports/export-check.json"):
                path = out/filename
                original = path.read_bytes()
                path.write_bytes(original+b" ")
                with self.subTest(filename=filename), self.assertRaisesRegex(ValueError,"changed"):
                    finish(case,review,out)
                self.assertEqual((out/"result.json").read_bytes(),saved)
                path.write_bytes(original)
            # The previous candidate wrote a checkpoint without sidecar hashes.
            checkpoint = read_json(out/"draft-check.json")
            checkpoint.pop("artifact_sha256",None)
            (out/"draft-check.json").write_text(json.dumps(checkpoint),encoding="utf8")
            finish(case,review,out)
            (out/"provenance.json").write_text("{}",encoding="utf8")
            with self.assertRaisesRegex(ValueError,"provenance"):
                finish(case,review,out)

    def test_build_edit_and_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = read_json(EXAMPLE/"case.json")
            first = root/"first"
            cmd = [sys.executable,"-B",str(BASE/"scripts/run.py"),str(EXAMPLE/"case.json")]
            env = {**os.environ,"PYTHONIOENCODING":"utf-8"}
            def run(*args):
                return subprocess.run(cmd+list(map(str,args)),capture_output=True,encoding="utf-8",env=env)
            built = run(EXAMPLE/"loop.json",EXAMPLE,first,"--dpi",144)
            self.assertEqual(built.returncode,0,built.stderr)
            spec = read_json(EXAMPLE/"loop.json")
            xml = ET.parse(str(first/"figure.svg"))
            for name,variant in variants(xml):
                if name=="control":
                    self.assertEqual(verify(spec,variant,EXAMPLE)["checked_edges"],4)
                else:
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        verify(spec,variant,EXAMPLE)
            review = {"case_id":case["case_id"],"checks":["Synthetic check: four table rows and four rendered edges."],
                      "fields":{"status":"partial","uncertainty":["Synthetic review; manual checks pending."]}}
            finish(case,review,first)
            baseline = read_json(first/"result.json")
            bad_case = copy.deepcopy(case)
            bad_case["output_contract"].append("extra_required")
            with self.assertRaisesRegex(ValueError,"missing contract fields"):
                finish(bad_case,review,first)
            self.assertEqual(read_json(first/"result.json"),baseline)
            (first/"request.txt").write_text("Rename Loop pump to Feed pump.",encoding="utf8")
            edit = {"case_id":case["case_id"],"original":"figure.svg","sources":{"req":{"file":"request.txt","lines":[1,1]}},
                    "changes":[{"id":"pump.text.1","field":"#text","before":"Loop pump","after":"Feed pump","refs":["req"]}]}
            job = root/"edit.json"
            job.write_text(json.dumps(edit),encoding="utf8")
            edited = run(job,first,root/"second","--dpi",144)
            self.assertEqual(edited.returncode,0,edited.stderr)
            revised = ET.parse(str(root/"second/figure.svg"))
            label = revised.xpath("//*[@id='pump.text.1']")[0]
            self.assertEqual(label.text,"Feed pump")
            title = revised.xpath("//*[@id='pump']/*[local-name()='title']")[0]
            self.assertEqual(title.text,"pump | Feed pump · 12 mL/min")
            scope = read_json(root/"second/provenance.json")["record"]["scope_check"]
            self.assertEqual(scope,{"restored_original":True,"field_edits":2,"generated_flow_check":True})
            title.text = title.text.replace("Feed pump","Loop pump")
            label.text = "Loop pump"
            self.assertEqual(ET.tostring(xml,method="c14n"),ET.tostring(revised,method="c14n"))
            edit["changes"][0]["before"] = "other"
            job.write_text(json.dumps(edit),encoding="utf8")
            bad = run(job,first,root/"bad")
            self.assertNotEqual(bad.returncode,0)
            self.assertEqual(read_json(root/"bad/result.json")["status"],"partial")

    def test_generated_recolor_and_malformed_ink(self):
        spec = read_json(EXAMPLE/"loop.json")
        xml = render(spec, build(spec)[0])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml.write(str(root/"figure.svg"),encoding="utf8")
            sources = {"req":{"excerpt":"Change all return strokes to purple."}}
            recolor = {"kind":"return","field":"flow-color","before":"#9d5426",
                       "after":"#93249e","refs":["req"]}
            job = {"original":"figure.svg","changes":[recolor]}
            revised, record = edit(job,sources,root,[])
            self.assertEqual(record["scope_check"]["field_edits"],4)
            self.assertEqual(record["changes"][0]["targets"],["layer.legend","R1"])
            verify({**spec,"flow_colors":{"return":"#93249e"}},revised,EXAMPLE)
            for tag,field,after in [("path","d","M 0,0"), ("polyline","stroke","#93249e")]:
                xpath = f"//*[@id='R1']/s:{tag}"
                before = xml.xpath("//*[@id='R1']/*[local-name()=$tag]",tag=tag)[0].get(field)
                job["changes"] = [dict(xpath=xpath, field=field, before=before,after=after,refs=["req"])]
                with self.assertRaisesRegex(ValueError,"R1"):
                    edit(job,sources,root,[])

    def test_scope_detects_unrecorded_edits_in_foreign_svg(self):
        source = ET.ElementTree(ET.fromstring(b'<svg xmlns="http://www.w3.org/2000/svg"><g>'
                                               b'<text>old</text><text>untouched</text></g></svg>'))
        revised = copy.deepcopy(source)
        undo = []
        assign(revised.getroot()[0][0],"#text","new",undo)
        verify_scope(source,revised,undo)
        revised.getroot()[0][1].set("opacity","0")
        with self.assertRaisesRegex(ValueError,"unrecorded"):
            verify_scope(source,revised,undo)

    def test_edit_keeps_port_landing_and_wrapped_title(self):
        spec = read_json(EXAMPLE/"loop.json")
        spec["nodes"][1]["lines"][0] = "Metering pump"
        spec["nodes"][1]["box"] = [259,85,185,85]
        spec["nodes"][2]["ports"].update(reject=["E","out",.24],filtrate=["E","out",.76])
        xml = render(spec,build(spec)[0])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml.write(str(root/"source.svg"),encoding="utf8")
            job = {"original":"source.svg"}
            sources = {"request":{"excerpt":"Update the pump setting to 36 mL/min."}}
            def apply(op):
                return edit({**job,"changes":[{**op,"refs":["request"]}]}, sources, root, [])[0]
            revised = apply(dict(id="pump.text.3",field="#text",before="12 mL/min",after="36 mL/min"))
            title = revised.xpath("string(//*[@id='pump']/*[local-name()='title'])")
            self.assertEqual(title,"pump | Metering pump · 36 mL/min")
            with self.assertRaisesRegex(ValueError,"R1.*port filter.filtrate"):
                apply(dict(id="R1",field="data-from",before="filter.reject",after="filter.filtrate"))
            with self.assertRaisesRegex(ValueError,"filter.*geometry"):
                apply(dict(id="filter",field="transform",before=None,after="translate(0 30)"))
            line = xml.xpath("//*[@id='F1']/*[local-name()='polyline']")[0]
            original = line.get("points")
            with self.assertRaisesRegex(ValueError,"F1.*port tank.out"):
                apply(dict(xpath="//*[@id='F1']/s:polyline",field="points",before=original,
                           after="185,128 "+" ".join(original.split()[1:])))

    def test_submission_package(self):
        files = [p for p in BASE.rglob("*") if p.is_file()]
        self.assertLessEqual(len(files),50)
        self.assertLessEqual(sum(p.stat().st_size for p in files),2_000_000)
        for p in files:
            self.assertNotEqual(p.suffix.lower(), ".tsv", f"玻尔不接受 TSV 类型的 Skill 资源：{p}")
            self.assertLessEqual(p.stat().st_size,500_000)
            self.assertFalse(p.is_symlink())
            p.read_text(encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
