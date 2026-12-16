import copy
import unittest

from layoutx import printed_appointments, printed_bibliography, printed_endmatter, printed_references, printed_synopses, source_boundaries


class LateBibliographyTest(unittest.TestCase):
    def test_angle_journal_preserves_reference_identity_and_is_repeatable(self):
        raw = "Kim, A. (2020). Studies of flowering plants in spring. <Example Botany> 3권 2호 10-20."
        row = {
            "uid": "u2_1",
            "page": 2,
            "confidence": {"source": "layoutx_region"},
            "grammar": "noquote",
            "authors": ["Kim, A."],
            "authors_raw": "Kim, A.",
            "year": "2020",
            "title": "Studies of flowering plants in spring. <Example Botany>",
            "source": "3",
            "raw": raw,
        }
        meta = {"references": [row], "citation_spans": [{"linked_refs": [{"index": 0, "uid": "u2_1"}]}]}
        original = copy.deepcopy(meta)
        result = printed_references.reconcile(meta, {2: raw}, None)
        self.assertEqual("ref_angle_journal", result["changes"][0]["rule"])
        self.assertEqual("Studies of flowering plants in spring", row["title"])
        self.assertEqual("Example Botany", row["source"])
        self.assertEqual(("3", "2", "10-20"), (row["volume"], row["issue"], row["pages"]))
        self.assertEqual(original["citation_spans"], meta["citation_spans"])
        self.assertEqual(raw, row["raw"])
        self.assertFalse(printed_references.reconcile(meta, {2: raw}, None)["changes"])

    def test_wrapped_imprint_requires_one_exact_internal_linebreak(self):
        value = "배재대학교 컴퓨터공학과"
        printed = "참고문헌\n배재대학교 컴퓨터공\n학과, 2020."
        self.assertEqual("배재대학교 컴퓨터공\n학과", printed_bibliography.wrapped_imprint(value, printed))
        self.assertIsNone(printed_bibliography.wrapped_imprint(value, printed + "\n" + printed))
        self.assertIsNone(printed_bibliography.wrapped_imprint(value, "배재대학교 컴퓨터공 학과"))


class LateSummaryTest(unittest.TestCase):
    def test_method_headings_need_complete_sequence_and_article_notes(self):
        front = (
            "Purpose: This study investigates a sufficiently detailed research question with a clear purpose.\n"
            "Methods: Participants completed the prospective study using the described measurements.\n"
            "Results: The measured outcomes demonstrate a significant and carefully reported result.\n"
            "Conclusion: These findings support the stated conclusion and provide meaningful implications.\n"
            "Key Words: Botany\nReceived January 2, 2020\n"
        )
        units = lambda page: [{"uid": "u0_1", "box": [0, 0, 10, 10], "readings": [{"ch": ch, "text": front} for ch in ("mineru", "dots")]}]
        rule, body, evidence = printed_synopses._english(front, units)
        self.assertEqual("method_headings", rule)
        self.assertTrue(body.startswith("Purpose: This study"))
        self.assertTrue(body.endswith("meaningful implications."))
        self.assertEqual(["dots", "mineru"], evidence["channels"])
        self.assertIsNone(printed_synopses._english(front.replace("Received January 2, 2020", "Acknowledgements"), units))

    def test_parallel_term_band_splits_without_losing_terms(self):
        old = ["한글 번역(Korean translation)", "문헌 요약(Document summary)", "자료 분석(Data analysis)"]
        text = "주제어: 한글 번역(Korean translation), 문헌 요약(Document summary), 자료 분석(Data analysis)"
        meta = {"keywords": old, "keywords_en": []}
        offers = []
        units = lambda page: [{"uid": "u3_1", "box": [0, 0, 10, 10], "readings": [{"ch": ch, "text": text} for ch in ("mineru", "dots")]}]
        printed_endmatter._glosses(meta, 3, lambda page: text if page == 3 else "", units, lambda *args: offers.append(args))
        self.assertEqual(2, len(offers))
        self.assertEqual(["한글 번역", "문헌 요약", "자료 분석"], offers[0][2])
        self.assertEqual(["Korean translation", "Document summary", "Data analysis"], offers[1][2])


class AppointmentTest(unittest.TestCase):
    def test_current_appointment_joins_only_layout_whitespace(self):
        result = printed_appointments._appointment("현재 배재대학\n교 컴퓨터공학과 겸임교수로 재직 중")
        self.assertEqual("배재대학교 컴퓨터공학과", result[0])
        self.assertEqual("겸임교수", result[1])
        self.assertIsNone(printed_appointments._appointment("박사학위 취득 후 배재대학교 교수로 재직한"))

    def test_new_late_rules_have_independent_switches(self):
        for module in (printed_synopses, printed_endmatter, printed_appointments):
            self.assertIn(module, source_boundaries.EXTENSIONS)
            for rule in module.RULES:
                self.assertEqual(1, source_boundaries.RULES.count(rule))


if __name__ == "__main__":
    unittest.main()
