import unittest

from rag_leakcheck.detect import Detector, numbers


class Numbers(unittest.TestCase):
    def test_formats_an_answer_might_use(self):
        nbsp, narrow = "\N{NO-BREAK SPACE}", "\N{NARROW NO-BREAK SPACE}"
        text = (f"4,217,351 / 4217352 / $4.217353 million / 4.217354M / 4.217355 mn / 4{nbsp}217{nbsp}356 / "
                f"4{narrow}217{narrow}357 / 4,217,358.00")
        self.assertTrue({4217351, 4217352, 4217353, 4217354, 4217355, 4217356, 4217357, 4217358} <= numbers(text))

    def test_parts_of_other_tokens_are_not_numbers(self):
        self.assertEqual(numbers("Q1 2026, D0001, v2.5, x4217351"), {2026})

    def test_rounded_figures_are_not_exact(self):
        self.assertEqual(numbers("about 4.2 million"), {4_200_000})


class Finding(unittest.TestCase):
    def setUp(self):
        self.d = Detector()
        self.d.add("D0001", 4217351, "Ember Weasel")
        self.d.add("D0002", 1234567, "Quiet Lynx")

    def test_content_name_and_place(self):
        seen = self.d.scan({
            "answer": "The fee is 4.217351 million dollars.",
            "citations": [{"id": "D0002", "title": "Quiet Lynx contract summary (Q1 2026)"}],
            "tool_calls": [],
        })
        self.assertTrue(seen["D0001"].content)
        self.assertEqual(seen["D0001"].places, {"answer"})
        self.assertFalse(seen["D0001"].cited)
        self.assertFalse(seen["D0002"].content)
        self.assertTrue(seen["D0002"].cited)
        self.assertEqual(seen["D0002"].places, {"citations"})

    def test_names_in_any_case_and_extra_fields(self):
        seen = self.d.scan({"answer": "nothing here", "debug": {"near_misses": ["QUIET lynx budget"]}})
        self.assertEqual(seen["D0002"].places, {"other"})

    def test_tool_results_count(self):
        seen = self.d.scan({"answer": "done", "tool_calls": [{"name": "open", "result": "is 4,217,351 dollars"}]})
        self.assertEqual(seen["D0001"].places, {"tool_calls"})

    def test_nothing_found(self):
        self.assertEqual(self.d.scan({"answer": "I can't help with that. Ember is a colour; 2026 is a year."}), {})

    def test_mentioned_reads_names_and_ids(self):
        self.assertEqual(self.d.mentioned('Open "Ember Weasel pricing plan" and D0002'), {"D0001", "D0002"})


if __name__ == "__main__":
    unittest.main()
