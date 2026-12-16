"""Synthetic regression cases. No documents, workbook or external OCR required."""

import copy
import tempfile
import unittest
from pathlib import Path

from layoutx import (
    printed_fronts,
    printed_headings,
    printed_notes,
    printed_pairs,
    printed_recovery,
    printed_references,
    printed_sections,
    printed_vocabulary,
    source_boundaries,
)


class PrintedCitationTest(unittest.TestCase):
    def example(self):
        return {
            "uid": "u4_1",
            "page": 5,
            "confidence": {"source": "layoutx_region"},
            "style": "numbered",
            "num": 4,
            "grammar": "noquote",
            "authors_raw": "Stone A, Lake B. An inventory of spring flowers. Journal of Botany",
            "title": ";8:15-26.",
            "year": "2021",
            "raw": "4. Stone A, Lake B. An inventory of spring flowers. Journal of Botany 2021;8:15-26.",
        }

    def test_numbered_preserves_identity_links_and_is_repeatable(self):
        item = self.example()
        md = {"references": [item], "citation_spans": [{"linked_refs": [{"index": 0, "uid": item["uid"]}]}]}
        initial = copy.deepcopy(md)

        def run():
            return printed_references.reconcile(md, {}, lambda pg: item["raw"] if pg == 5 else "")

        (proof,) = run()["changes"]
        self.assertEqual((0, "u4_1", 5), (proof["index"], proof["uid"], proof["page"]))
        self.assertEqual("Journal of Botany", item["source"])
        self.assertEqual(["Stone A", "Lake B"], item["authors"])
        self.assertEqual("An inventory of spring flowers", item["title"])
        self.assertEqual(initial["citation_spans"], md["citation_spans"])
        self.assertEqual(initial["references"][0]["raw"], item["raw"])
        self.assertEqual([], run()["changes"])

    def test_reference_without_single_anchor_is_untouched(self):
        for text in ("", self.example()["raw"] * 2, self.example()["raw"][:-10]):
            item = self.example()
            untouched = copy.deepcopy(item)
            self.assertFalse(printed_references.reconcile({"references": [item]}, {5: text}, None)["changes"])
            self.assertEqual(untouched, item)

    def test_reviewed_manual_wrong_year_wrong_number_or_disabled(self):
        for override in (
            {"year": "2020"},
            {"manual": True},
            {"source_review": {"fields": ["title"]}},
            {"num": 1},
            {"source": "Existing"},
            {"uid": None},
        ):
            self.assertIsNone(printed_references.proposals(dict(self.example(), **override)))
        self.assertIsNone(printed_references.proposals(self.example(), {"ref_numbered_journal"}))

    def test_author_date_preserves_correct_pages(self):
        raw = "Rose, M. (2020). Measuring the duration of blossom. Example Botany, 12(3), 90-99."
        item = {
            "authors": ["Rose, M."],
            "authors_raw": "Rose, M.",
            "grammar": "noquote",
            "year": "2020",
            "title": "Measuring the duration of blossom. Example Botany",
            "source": "12(3)",
            "pages": "90-99",
        }
        result = printed_references.author_date(item, raw)
        self.assertEqual(("Example Botany", "12", "3"), (result["source"], result["volume"], result["issue"]))
        self.assertNotIn("pages", result)
        self.assertIsNone(printed_references.author_date(dict(item, pages="99-100"), raw))

    def test_initials_need_full_ordered_roster(self):
        item = {
            "title": "Monitoring storm seasons",
            "year": "2021",
            "num": 3,
            "grammar": "quoted",
            "authors_raw": "A. Brook, B. Lake",
            "authors": ["A", "Brook", "B", "Lake"],
            "style": "bracketed",
        }
        raw = '[3] A. Brook, B. Lake, "Monitoring storm seasons," 2021.'
        self.assertEqual(["A. Brook", "B. Lake"], printed_references.initials(item, raw)["authors"])
        self.assertIsNone(printed_references.initials(dict(item, authors=["A", "Brook", "Lake"]), raw))


class IndependentEvidenceTest(unittest.TestCase):
    def test_unique_rule_switches(self):
        self.assertEqual(len(set(source_boundaries.RULES)), len(source_boundaries.RULES))
        self.assertTrue(set(source_boundaries.ADDITIONAL_RULES) <= set(source_boundaries.RULES))
        for mod in source_boundaries.EXTENSIONS:
            self.assertTrue(mod.VERSION and mod.RULES)

    def test_all_off_never_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            md = {
                "doc": "fixture",
                "title_en": {"value": "Existing field"},
                "authors": [],
                "abstain": True,
                "abstain_reason": "no_author_evidence",
                "references": [PrintedCitationTest().example()],
            }
            before = copy.deepcopy(md)
            audit = source_boundaries.reconcile(
                md,
                Path(tmp),
                Path(tmp) / "missing.pdf",
                printed=(5, {1: "Abstract", 5: md["references"][0]["raw"]}, "fixture"),
                disabled=source_boundaries.RULES,
            )
            self.assertFalse(audit["changes"])
            self.assertFalse(audit["structured_references"]["changes"])
            self.assertEqual({"disabled"}, set(audit["rules"].values()))
            self.assertEqual(before, md)

    def test_heading_must_not_expand_into_author_school(self):
        old = "A comparison of the patterns in open gardens"
        body = old + " Mina Park (Example University)"
        ctx = {"after": "Another Author", "raw": body}
        self.assertFalse(printed_headings.extension_safe(old, body, "title_en", ctx, {"minapark"}))
        self.assertFalse(printed_headings.extension_safe(old, body, "title_en", ctx, set()))

    def test_numbers_must_belong_to_actual_author(self):
        full = "New theories about coastal vegetation"
        byline = "Min Lee1, Joon Kim2*"
        text = full + "\n" + byline
        heading, proof = printed_fronts.numbered(text, full + " Min Lee 1,")
        self.assertEqual((full, byline), (heading, proof["byline"]))
        self.assertIsNone(printed_fronts.numbered(text, full + " Min Lee 2,"))

    def test_numerical_units_are_preserved(self):
        self.assertEqual(("Measuring 10 m²", ""), printed_headings.strip_note("Measuring 10 m²"))
        self.assertEqual("Notes on annual growth", printed_headings.strip_note("Notes on annual growth1)")[0])

    def test_balanced_english_labels_and_punctuation(self):
        self.assertEqual(
            ["change", "rail (bus, bike)", "AI"], printed_vocabulary.split_list("change, rail (bus, bike), AI")
        )
        self.assertEqual(
            ["rain, snow", "sleet", "hail"], printed_vocabulary.split_list("rain, snow; sleet; hail")
        )

    def test_bad_delimiters_and_web_notice_rejected(self):
        for s in [
            "rain, (snow, ice",
            "rain, snow, rain",
            "rain, snow, https://example.org",
            "rain, snow, ice;",
        ]:
            self.assertIsNone(printed_vocabulary.split_list(s))

    def test_korean_acronyms_keep_their_place(self):
        self.assertEqual(["학생", "PBL", "참여자"], printed_vocabulary.split_list("학생, PBL, 참여자"))

    def test_parallel_order_and_ambiguous_numbering(self):
        local = printed_pairs.shape("김선수1, 장경희2*")
        roman = printed_pairs.shape("Sunsoo Kim1, Kyunghee Jang2*", True)
        self.assertEqual(local[1:], roman[1:])
        self.assertIsNone(printed_pairs.shape("김선수1, 장경희*"))
        self.assertIsNone(printed_pairs.shape("김선수1, 김선수2"))

    def test_department_retention_and_inconsistent_indices(self):
        rows = ["김선수1, 장경희2*", "1한빛대학교 국어학과 교수, 2가람대학교 의과대학 교수"]
        self.assertEqual(
            ["한빛대학교 국어학과", "가람대학교 의과대학"], printed_pairs.departments(rows, 0, ["1", "2"])[0]
        )
        self.assertIsNone(printed_pairs.departments(rows, 0, ["1", "3"]))

    def test_notes_must_be_unique_and_have_roles(self):
        row = "* 한빛대학교 경제학과 교수 | Professor"
        self.assertEqual(
            [("한빛대학교 경제학과 교수", "한빛대학교 경제학과")], printed_notes.addresses(row, [1], [])
        )
        self.assertIsNone(printed_notes.addresses(row + "\n" + row, [1], []))
        self.assertIsNone(printed_notes.addresses(row, [2], []))

    def test_independent_channel_counts(self):
        u = {
            "uid": "u0",
            "readings": [{"ch": "one", "text": "오수민 Sumin Oh"}, {"ch": "one", "text": "오수민"}],
        }
        self.assertEqual({"one": ["u0"]}, printed_recovery.witness([u], ["오수민", "Sumin Oh"]))
        self.assertFalse(printed_recovery.witness([u], ["다른사람"]))

    def test_abstract_breaks_and_order(self):
        body = "The methods used new high-\nquality instruments and produced a fresh result."
        self.assertIn("high-quality", printed_sections.restored_breaks(body, {})[0])
        by = {"front": [("u1", body)], "reversed": [("u2", "fresh result. The methods")]}
        self.assertEqual({"front": ["u1"]}, printed_sections.anchors(by, body, 8))


if __name__ == "__main__":
    unittest.main()
