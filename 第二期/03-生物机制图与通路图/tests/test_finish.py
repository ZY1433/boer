import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "submission/scripts"))
from evidence import digest, write_json
from finish import finish
from jsonschema.exceptions import ValidationError


class Contracts(unittest.TestCase):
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
