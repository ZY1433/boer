"""Behavior regressions from independent manuscript review (not formal cases)."""
import unittest

from test_polish_guard import bundle, g, proposal


class RevisionGuards(unittest.TestCase):
    def revise(self, old, new, glossary=None):
        data = bundle(old, glossary=glossary)
        edit = proposal(data, lambda text: text.replace(old, new))
        for review in edit["reviews"]:
            review["sensitive_change_explanation"] = "The change is stylistic."
        return g.finalize(data, edit)

    def rejects(self, old, new):
        result = self.revise(old, new)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["main_result"]["text"], old)
        self.assertEqual(result["change_records"][0]["proposed"], new)

    def test_statistical_comparison_flip(self):
        self.rejects("The effect was significant at p < 0.05.", "The effect was significant at p > 0.05.")

    def test_comparison_inclusivity_flip(self):
        self.rejects("The value was ≤ 5 mg.", "The value was < 5 mg.")

    def test_word_bound_flip(self):
        self.rejects("Values were at least 5 mg.", "Values were at most 5 mg.")

    def test_below_above_bound_flip(self):
        self.rejects("The effect remained below 3.0 mm.", "The effect remained above 3.0 mm.")

    def test_lower_higher_bound_flip(self):
        self.rejects("The value was lower than 4 mg.", "The value was higher than 4 mg.")

    def test_strict_bound_synonyms_usable(self):
        for old, new in [("below 3.0 mm", "lower than 3.0 mm"), ("above 4 mg", "greater than 4 mg"), ("at least 5 mg", "not lower than 5 mg")]:
            with self.subTest(old=old):
                self.assertEqual(self.revise(f"The value remained {old}.", f"The value remained {new}.")["status"], "completed")

    def test_non_numeric_below_is_not_a_bound(self):
        self.assertEqual(self.revise("The procedure is described below.", "The procedure is described in the next section.")["status"], "completed")

    def test_chinese_bound_flip(self):
        self.rejects("数值至少为5 mg。", "数值至多为5 mg。")

    def test_chinese_adjacent_number_change(self):
        self.rejects("剂量为5 mg。", "剂量为10 mg。")

    def test_generic_explanation_cannot_upgrade_hedge(self):
        self.rejects("This may improve accuracy.", "This will improve accuracy.")

    def test_generic_explanation_cannot_drop_negation(self):
        self.rejects("The effect was not significant.", "The effect was significant.")

    def test_generic_explanation_cannot_drop_chinese_negation(self):
        self.rejects("结果并不显著。", "结果显著。")

    def test_footnote_reference_change(self):
        self.rejects("The result is shown[^trial].", "The result is shown[^other].")

    def test_heading_marker_loss(self):
        self.rejects("# Results\n", "Results\n")

    def test_list_marker_loss(self):
        self.rejects("- The results suggests improvement.", "The results suggest improvement.")

    def test_newline_boundary_loss(self):
        self.rejects("The result suggests improvement\n", "The result suggests improvement")

    def test_trailing_space_boundary_loss(self):
        self.rejects("The result suggests improvement. ", "The result suggests improvement.")

    def test_terminal_punctuation_boundary_loss(self):
        self.rejects("The result suggests improvement. ", "The result suggests improvement ")

    def test_association_to_causation(self):
        self.rejects("The treatment was associated with recovery.", "The treatment caused recovery.")

    def test_table_column_loss(self):
        self.rejects("| Name | Outcome |\n", "| Name Outcome |\n")

    def test_comparison_typography_equivalent(self):
        result = self.revise("The value was <= 5 mg.", "The value was ≤ 5 mg.")
        self.assertEqual(result["status"], "completed")

    def test_bound_synonym_equivalent(self):
        result = self.revise("Values were at least 5 mg.", "Values were no less than 5 mg.")
        self.assertEqual(result["status"], "completed")

    def test_same_tier_hedge_remains_usable(self):
        result = self.revise("This might improve accuracy.", "This may improve accuracy.")
        self.assertEqual(result["status"], "completed")

    def test_chinese_redundancy_remains_usable(self):
        result = self.revise("研究结果表明了该方法可能有助于提高预测性能。", "结果表明，该方法可能有助于提高预测性能。")
        self.assertEqual(result["status"], "completed")

    def test_grammar_in_heading_is_usable(self):
        result = self.revise("# Result of the tests\n", "# Results of the tests\n")
        self.assertEqual(result["status"], "completed")

    def test_code_aliases_skipped_and_recorded(self):
        old = "The NN uses `NN` as a variable."
        new = "The neural network uses `NN` as a variable."
        result = self.revise(old, new, [{"canonical": "neural network", "aliases": ["NN"]}])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["remaining_term_findings"], [])
        self.assertEqual([x["alias"] for x in result["skipped_term_findings"]], ["NN"])

    def test_math_and_citation_aliases_skipped(self):
        old = r"The NN uses $NN$ and \cite{NN}."
        new = r"The neural network uses $NN$ and \cite{NN}."
        result = self.revise(old, new, [{"canonical": "neural network", "aliases": ["NN"]}])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(result["skipped_term_findings"]), 2)


if __name__ == "__main__":
    unittest.main()
