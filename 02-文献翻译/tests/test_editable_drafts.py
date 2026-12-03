"""Exercise the published CLI, including the excerpt-only workflow."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "submission" / "scripts" / "translate.py"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class EditableDraftTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.work, self.output = self.root / "work", self.root / "output"
        write(self.root / "case.json", {"case_id": "demo", "materials": ["paper.txt"]})
        (self.root / "task.md").write_text("Translate the specified passage into Chinese.", encoding="utf-8")

    def cli(self, command, *args, expected=0):
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), command, "--work",
                            str(self.work), *map(str, args)], text=True, encoding="utf-8", capture_output=True)
        self.assertEqual(expected, p.returncode, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def prepare(self, source):
        (self.root / "paper.txt").write_text(source, encoding="utf-8")
        self.cli("prepare", "--case", self.root / "case.json")
        write(self.work / "review.json", {"scope": "Compared requested passage to original",
                                         "layout_verified": True, "changes": [], "resolved_issues": []})
        return read(self.work / "state.json")["segments"]

    def current_draft(self):
        return self.work / read(self.work / "batch-index.json")["draft_files"][0]

    def assemble(self, expected=0):
        self.cli("assemble", "--drafts", "--output", self.output, expected=expected)
        return read(self.output / "audit.json")

    def test_real_paper_scoped_translation(self):
        # Vaswani et al., arXiv:1706.03762v7, abstract, third sentence.
        source = ("We propose a new simple network architecture, the Transformer, based solely on "
                  "attention mechanisms, dispensing with recurrence and convolutions entirely.")
        segments = self.prepare("Fixture heading\n\n" + source)
        write(self.root / "scope.json", {"ids": [segments[1]["id"]], "reason": "Translate only the quoted abstract sentence."})
        write(self.work / "glossary.json", [{"source": "attention mechanisms", "target": "注意力机制"}])
        self.cli("pack", "--scope-file", self.root / "scope.json")
        path = self.current_draft()
        draft = read(path)
        row, = draft["translations"]
        pair, = row["sentences"]
        token, = row["locks"]
        pair["target"] = f"我们提出了一种简单的新型网络架构 Transformer，它完全依赖{token}，彻底舍弃了循环和卷积。"
        row["basis"] = "solely 和 entirely 分别限定机制和排除的结构。"
        row["reviewed_all"] = True
        write(path, draft)
        self.cli("pack", "--scope-file", self.root / "scope.json")
        self.assertEqual(read(self.current_draft()), draft)
        audit = self.assemble()
        result = read(self.output / "result.json")
        self.assertEqual(result["status"], "success")
        item, = result["bilingual"]
        self.assertEqual(item["sentence_alignment"], [{"source_quote": source, "target_quote": item["translation"]}])
        self.assertIn("完全依赖注意力机制", item["translation"])
        self.assertEqual(item["location"]["line_start"], 3)
        self.assertEqual(audit["qa"]["coverage_of_extracted_segments"], 0.5)
        self.assertEqual(audit["qa"]["coverage_of_requested_segments"], 1.0)
        self.cli("pack")
        self.assertNotEqual(self.current_draft(), path)
        self.cli("assemble", "--output", self.output, "--translation", path, expected=1)

    def test_checkpoint_and_target_written_once(self):
        self.prepare("The dose was 5 mg. The next dose was 8 mg.\n\nA second paragraph.")
        self.cli("pack")
        path = self.current_draft()
        draft = read(path)
        row = draft["translations"][0]
        self.assertEqual(len(row["sentences"]), 2)
        first, second = row["locks"]
        for pair, target in zip(row["sentences"], [f"剂量为 {first}。", f"下次剂量为 {second}。"]):
            pair["target"] = target
        row.update(basis="两次剂量依次对应原句。", reviewed_all=True)
        write(path, draft)
        audit = self.assemble(expected=2)
        self.assertEqual(audit["qa"]["segments_verified"], 1)
        item = audit["bilingual"][0]
        self.assertEqual([p["target_quote"] for p in item["sentence_alignment"]], ["剂量为 5 mg。", "下次剂量为 8 mg。"])
        self.assertEqual(audit["bilingual"][1]["status"], "untranslated")
        row["reviewed_all"] = False
        write(path, draft)
        self.assertEqual(self.assemble(expected=2)["qa"]["segments_verified"], 0)
        row["reviewed_all"] = True
        row["sentences"][0]["target"], row["sentences"][1]["target"] = row["sentences"][1]["target"], row["sentences"][0]["target"]
        write(path, draft)
        self.assertIn("draft_sentence_1", str(self.assemble(expected=2)["uncertainty"]))

    def test_forged_or_duplicate_selection_rejected(self):
        segments = self.prepare("Only passage.\n\nOther passage.")
        sid = segments[0]["id"]
        for ids in [[sid, sid], ["outside"], []]:
            write(self.root / "scope.json", {"ids": ids, "reason": "Requested excerpt"})
            self.cli("pack", "--scope-file", self.root / "scope.json", expected=1)

    def test_sentence_checkpoint_preserves_gaps_and_can_finish(self):
        self.prepare("The dose was 5 mg. A signal remained. The limit was 8 mg.")
        self.cli("pack")
        path = self.current_draft()
        draft = read(path)
        row, = draft["translations"]
        first, middle, last = row["sentences"]
        first_token, last_token = row["locks"]
        middle["target"] = "信号依然存在。"
        last["target"] = f"上限为 {last_token}，另有 99 mg。"
        row.update(reviewed_all=True, basis="区分给药剂量和上限。")
        write(path, draft)
        audit = self.assemble(expected=2)
        self.assertEqual(audit["status"], "partial")
        self.assertEqual(audit["qa"]["segments_verified"], 0)
        item, = read(self.output / "result.json")["bilingual"]
        self.assertIsNone(item["translation"])
        self.assertEqual(item["status"], "partially_translated")
        parts = item["sentence_progress"]
        self.assertEqual([s["status"] for s in parts], ["untranslated", "draft", "needs_repair"])
        self.assertEqual([s["target_quote"] for s in parts], [None, "信号依然存在。", None])
        self.assertIn("sentence_invariant_mismatch", parts[-1]["error"])
        md = (self.output / "bilingual.md").read_text(encoding="utf-8")
        self.assertIn("信号依然存在。", md)
        self.assertNotIn("99 mg", md)
        first["target"], last["target"] = f"剂量为 {first_token}。", f"上限为 {last_token}。"
        write(path, draft)
        complete = self.assemble()
        self.assertEqual(complete["qa"]["segments_verified"], 1)
        self.assertNotIn("sentence_progress", complete["bilingual"][0])
        self.assertEqual(len(complete["bilingual"][0]["sentence_alignment"]), 3)

    def test_partial_status_with_unmapped_contract_and_stale_source_hash(self):
        case_path = self.root / "case.json"
        case = read(case_path)
        case["output_contract"] = {"fields": ["case_id", "status", "bilingual", "extra_field"]}
        write(case_path, case)
        self.prepare("The spectrum narrowed. The noise increased.")
        self.cli("pack")
        path = self.current_draft()
        draft = read(path)
        row, = draft["translations"]
        row["sentences"][0]["target"] = "谱线变窄。"
        write(path, draft)
        self.assertEqual(self.assemble(expected=2)["status"], "partial")
        self.assertEqual(read(self.output / "result.json")["status"], "partial")
        row["source_hash"] = "stale"
        write(path, draft)
        audit = self.assemble(expected=2)
        self.assertEqual(audit["status"], "unable_to_determine")
        self.assertNotIn("sentence_progress", audit["bilingual"][0])
        self.assertNotIn("谱线变窄。", (self.output / "bilingual.md").read_text(encoding="utf-8"))

    def test_checkpoint_flags_significance_at_original_sentence_index(self):
        self.prepare("The spectra overlapped. The difference was not statistically significant.")
        self.cli("pack")
        path = self.current_draft()
        draft = read(path)
        draft["translations"][0]["sentences"][1]["target"] = "差异具有统计学显著性。"
        draft["translations"][0]["uncertainty"] = ["待核对显著性。"]
        write(path, draft)
        item = self.assemble(expected=2)["bilingual"][0]
        self.assertEqual(item["sentence_progress"][1]["status"], "needs_review")
        self.assertEqual(item["uncertainty"][0], "待核对显著性。")
        self.assertEqual(item["uncertainty"][1]["alignment_index"], 2)
        self.assertIn("第 2 句（待复核）", (self.output / "bilingual.md").read_text(encoding="utf-8"))
        self.assertEqual(item["status"], "partially_translated")

    def test_group_warning_survives_rebatch_and_resolves_on_completion(self):
        self.prepare("Group A was statistically significant, whereas group B was not statistically significant. "
                     "The signal persisted.\n\nResults")
        self.cli("pack")
        draft = read(self.current_draft())
        row, heading = draft["translations"]
        row["sentences"][0]["target"] = "A组不具有统计学显著性，而B组具有统计学显著性。"
        heading["sentences"][0]["target"] = "结果"
        heading.update(reviewed_all=True, basis="原文小标题。")
        write(self.current_draft(), draft)

        self.cli("pack", "--batch-chars", "12")
        index = read(self.work / "batch-index.json")
        self.assertEqual(len(index["draft_files"]), 2)
        partial = self.assemble(expected=2)
        self.assertEqual(partial["qa"]["segments_verified"], 1)
        row = partial["bilingual"][0]
        self.assertEqual({w["group_id"] for w in row["uncertainty"]}, {"A", "B"})
        self.assertEqual(row["sentence_progress"][0]["status"], "needs_review")
        revised = read(self.current_draft())
        row, = revised["translations"]
        row["sentences"][0]["target"] = "B组未达到统计学显著性，而A组具有统计学显著性。"
        row["sentences"][1]["target"] = "信号持续存在。"
        row.update(reviewed_all=True, basis="按原文字母核对显著性归属。")
        write(self.current_draft(), revised)
        final = self.assemble()
        self.assertEqual(final["qa"]["segments_verified"], 2)
        self.assertEqual(final["bilingual"][0]["uncertainty"], [])

    def test_edited_original_is_not_accepted(self):
        self.prepare("The limit is 5 mg.")
        self.cli("pack")
        path = self.current_draft()
        draft = read(path)
        row, = draft["translations"]
        row["sentences"][0].update(source="The limit is higher.", target="上限更高。")
        row.update(basis="rewrite", reviewed_all=True)
        write(path, draft)
        self.assertIn("draft_source_coverage_mismatch", str(self.assemble(expected=2)["uncertainty"]))
