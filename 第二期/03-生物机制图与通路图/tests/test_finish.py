import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "submission/scripts"))
from evidence import digest, write_json
from finish import finish, schema_for, verify_delivery
from jsonschema.exceptions import ValidationError


class Contracts(unittest.TestCase):
    def test_failed_render_cannot_be_published_as_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            broken = {"status":"failed", "artifacts":[], "error":"export failed"}
            with self.assertRaisesRegex(ValueError, "failed or partial"):
                verify_delivery({"status":"complete"}, broken, root, root)
            verify_delivery({"status":"failed", "reason":"export failed"}, broken, root, root)
            with self.assertRaisesRegex(ValueError, "without artifacts"):
                verify_delivery({"status":"complete"}, {"artifacts":[]}, root, root)

    def test_output_links_must_resolve_to_real_files_under_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/"final"
            folder.mkdir()
            svg = folder/"figure.svg"
            svg.write_text("<svg/>")
            (root/"old.svg").write_text("<svg>stale</svg>")
            audit = {"artifacts":[svg.name], "svg_sha256":digest(svg)}
            verify_delivery({"svg":"final/figure.svg", "sources":[{"file":"input.pdf"}]}, audit, folder, root)
            for bad in ({"figure":"missing.svg"}, {"artifacts":[{"path":"missing.png"}]},
                        {"outputs":{"pdf":"../report.pdf"}}, {"svg":"old.svg"},
                        {"figure_path":str(svg)}, {"pdf":"final/figure.svg"}, {"svg_path":"old.svg"},
                        {"outputs":{"editable":"ghost.svg"}}, {"figure":{"path":"ghost.png"}}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    verify_delivery(bad, audit, folder, root)

    def test_optional_contract_fields(self):
        schema = schema_for({"fields":[{"name":"figure"}, {"name":"comment","required":False}]})
        self.assertEqual(schema["required"], ["figure"])
        self.assertEqual(schema_for({"required":[{"name":"figure","type":"string"}]})["required"], ["figure"])

    def test_case_specific_fields_and_changed_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            case, draft, audit, final = [folder / name for name in ("case.json", "draft.json", "audit.json", "result.json")]
            figure = folder / "figure.svg"
            figure.write_text("<svg/>")
            write_json(audit, dict(case_id="toy", artifacts=["figure.svg"], svg_sha256=digest(figure)))
            write_json(case, dict(case_id="toy", output_contract={"fields":[{"name":"findings", "type":"array"}]}))
            write_json(draft, {"case_id":"toy"})
            with self.assertRaises(ValidationError):
                finish(case, draft, audit, final)
            write_json(draft, {"case_id":"toy", "findings":["example"]})
            finish(case, draft, audit, final)
            self.assertEqual(json.loads(draft.read_bytes()), json.loads(final.read_bytes()))
            figure.write_text("<svg>changed</svg>")
            with self.assertRaises(ValueError):
                finish(case, draft, audit, final)
