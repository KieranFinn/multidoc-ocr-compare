"""Adversarial layouts for two-column labels and inline abstracts."""

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from layoutx import printed_terms as terms


def execute(pages, meta, readings, off=()):
    log = {}

    def units(_page):
        return [{"uid": "u0_1", "readings": [{"ch": ch, "text": text} for ch, text in readings]}]

    def apply(rule, k, val, pg, details):
        log[k] = (rule, pg, details)
        meta[k] = {"value": val} if k == "abstract_en" else val

    terms.reconcile(meta, pages, units, apply, set(off))
    return log


class PrintedTermTests(unittest.TestCase):
    def setUp(self):
        self.text = (
            "This article compares several collections of regional art and comments on the sources. " * 6
        )
        self.ko = "주제어 : 역사, 자료, 지역\n"
        self.abstract = "Abstract " + self.text.strip() + "\nKey Words : regional art, history, archives\n"
        self.words = "Arts in education, School programs, Regional policy"
        self.table = "<table><tr><td>Key words</td><td>" + self.words + "</td></tr></table>"
        self.pg2 = "Volume 15\nKey\nwords\n" + self.words + "\n원고투고일 2025년 1월 1일"
        self.scans = [("alpha", self.table), ("beta", self.table)]
        self.head = "Keywords: Early treatment; Surgery; Imaging\nINTRODUCTION\nNew findings."
        self.noisy = [
            "Early treatment",
            "Surgery",
            "Imaging Conceptualization: Example",
            "Data curation: Reader",
        ]

    def test_both_language_orders_and_no_second_edit(self):
        for text in [self.ko + self.abstract, "한국 문화 연구\n" + self.abstract + self.ko]:
            scans = [("a", text), ("b", text)]
            state = {"abstract_en": {"value": "Abstract " + self.text}}
            result = execute({1: text}, state, scans)
            self.assertEqual(result["abstract_en"][:2], ("english_inline", 1))
            self.assertEqual(state["abstract_en"]["value"], self.text.strip())
            self.assertFalse(execute({1: text}, state, scans))
            self.assertFalse(execute({1: text}, {}, scans, ["english_inline"]))

    def test_keep_missing_or_duplicate_boundaries_and_uncertain_body(self):
        text = self.ko + self.abstract
        scans = [("alpha", text), ("beta", text)]
        for bad in [
            self.abstract,
            self.abstract + self.ko,
            text + "\nAbstract Another body",
            text + "\nKey words : duplicate",
            text.replace("sources.", "sources"),
            text.replace("sources.", "sources.\nREFERENCES\nNote."),
        ]:
            self.assertFalse(execute({1: bad}, {}, scans))
        self.assertFalse(execute({1: text}, {}, [scans[0], scans[0]]))
        self.assertFalse(execute({1: text}, {}, [scans[0], ("beta", "Wrong body")]))

    def test_stack_label_requires_a_cell_and_second_channel(self):
        for scans in [self.scans[:1], [("x", "Keywords " + self.words), ("y", "Keywords " + self.words)]]:
            self.assertFalse(execute({2: self.pg2}, {}, scans))
        self.assertFalse(execute({2: self.pg2}, {}, self.scans, ["stacked_terms"]))
        m = {"keywords": ["자료", "교사"]}
        proof = execute({2: self.pg2}, m, self.scans)
        self.assertEqual(list(proof), ["keywords_en"])
        self.assertEqual(m["keywords_en"], self.words.split(", "))
        self.assertEqual(m["keywords"], ["자료", "교사"])

    def test_interleaved_table_must_account_for_every_printed_term(self):
        interleaved = ("x", "Key Arts in education, words School programs, Regional policy")
        pair = [self.scans[0], interleaved]
        state = {"keywords": ["</td><td>Arts in education", "School programs", "Regional policy</table>"]}
        self.assertEqual(set(execute({2: self.pg2}, state, pair)), {"keywords", "keywords_en"})
        self.assertEqual(state["keywords"], self.words.split(", "))
        self.assertFalse(
            execute({2: self.pg2}, {}, [pair[0], ("x", interleaved[1].replace("School", "Other"))])
        )
        self.assertFalse(execute({2: self.pg2}, state, pair))

    def test_prose_in_keywords_stops_at_independent_heading(self):
        state = {"keywords_en": self.noisy, "keywords": self.noisy.copy()}
        scans = [("first", self.head), ("second", self.head)]
        for bad in [self.head.replace("INTRODUCTION", ""), self.head.replace("Surgery", "New research")]:
            self.assertFalse(execute({1: bad}, copy.deepcopy(state), scans))
        self.assertFalse(execute({1: self.head}, copy.deepcopy(state), scans, ["bounded_terms"]))
        self.assertEqual(set(execute({1: self.head}, state, scans)), {"keywords", "keywords_en"})
        self.assertEqual(state["keywords_en"], ["Early treatment", "Surgery", "Imaging"])

    def test_embedded_comma_alone_does_not_authorize_regrouping(self):
        text = "Keywords: Early treatment; Surgery; Imaging, equipment; Policy\nINTRODUCTION\n..."
        old = ["Early treatment", "Surgery", "Imaging", "equipment", "Policy"]
        self.assertFalse(execute({1: text}, {"keywords_en": old}, [("a", text), ("b", text)]))

    def test_unrelated_term_is_not_silently_discarded(self):
        old = ["Early treatment", "Surgery", "Imaging", "Long-term care"]
        self.assertFalse(
            execute({1: self.head}, {"keywords_en": old}, [("a", self.head), ("b", self.head)])
        )
