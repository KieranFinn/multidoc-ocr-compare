import json
import tempfile
import unittest
from pathlib import Path

import unify
from metapy.common import read_unified


class UnifyMainReadingTests(unittest.TestCase):
    def block(self, readings, category="Text"):
        group = {channel: [{"text": text, "cat": category, "box": [0, 0, 200, 20]}]
                 for channel, text in readings.items()}
        return unify.make_unified(group, 1, 200, 300, False, "u0_0")

    def test_best_pair_wins_below_high_confidence_threshold(self):
        outsider = "gar ble d voi ce out side pair"
        dots = "Matching clean words for example alpha"
        paddle = "Matching clear words for example beta"
        self.assertLess(unify._space_quality(outsider), unify._space_quality(dots))

        block = self.block({"mineru": outsider, "dots": dots, "paddle": paddle})

        self.assertEqual(block["main_text"], dots)
        self.assertEqual(block["divergence"]["kind"], "read")
        self.assertIn("dots/paddle Dice=0.793", block["confidence"]["basis"])
        self.assertTrue(block["review"])

    def test_strongest_pair_preserves_the_footnote_number(self):
        numbered = "7 Alpha bravo charlie delta echo foxtrot golf hotel"
        unnumbered = "Alpha   bravo charlie delta echo foxtrot golf hotel"
        self.assertLess(unify._space_quality(unnumbered), unify._space_quality(numbered))

        block = self.block({"mineru": "disjoint words", "dots": unnumbered, "paddle": numbered},
                           category="Footnote")

        self.assertEqual(block["main_text"], numbered)
        self.assertEqual(block["confidence"]["level"], "high")

    def test_bold_keyword_label_does_not_change_channel_agreement(self):
        plain = "핵심어 고급 한국어 학습자, AI 기반 한국어 학습, 챗GPT, 한국어 학습 경험"
        dots = plain.replace("핵심어", "**핵심어**")
        mineru = plain.replace("챗GPT", "챔GPT")

        block = self.block({"mineru": mineru, "dots": dots, "paddle": plain})

        self.assertIn("dots/paddle Dice=1.000", block["confidence"]["basis"])
        self.assertIn("챗GPT", block["main_text"])
        self.assertEqual({r["ch"]: r["text"] for r in block["readings"]},
                         {"mineru": mineru, "dots": dots, "paddle": plain})
        self.assertEqual(unify._dice_dir("**핵심어**", plain), 1.0)

    def test_similarity_keeps_non_markdown_stars(self):
        for plain, with_stars in (("234", "2**3**4"), ("label", r"\**label**"),
                                  ("label", "**label"), ("label", "label*")):
            with self.subTest(with_stars=with_stars):
                self.assertLess(unify._gdice(plain, with_stars), 1.0)

    def test_prefix_tie_uses_the_entire_paragraph(self):
        prefix = "In the introductory section, the authors explain the method they used across all regions and why it matters. "
        mineru = prefix + r"The final result was \frac { \phi } { 2 }."
        dots = prefix + "The final result was a reduction in urban noise."
        paddle = prefix + "The final result was a reduction in urban noise!"
        self.assertEqual(unify._gdice(mineru, dots), unify._gdice(dots, paddle))

        block = self.block({"mineru": mineru, "dots": dots, "paddle": paddle})

        self.assertEqual(block["main_text"], dots)
        self.assertIn("dots/paddle", block["confidence"]["basis"])

    def test_zero_score_ties_follow_channel_order_and_require_review(self):
        block = self.block({"paddle": "c d", "dots": "ab", "mineru": "xy"})

        self.assertEqual(block["main_text"], "xy")
        self.assertIn("mineru/dots Dice=0.000", block["confidence"]["basis"])
        self.assertTrue(block["review"])

    def test_identical_single_character_readings_corroborate_one_another(self):
        block = self.block({"mineru": "8", "dots": "7", "paddle": "7"}, category="Page-number")

        self.assertEqual(block["main_text"], "7")
        self.assertEqual(block["confidence"]["level"], "high")

    def test_single_reading_with_empty_peers_requires_review(self):
        block = self.block({"mineru": "", "dots": "only readable text", "paddle": " "})

        self.assertEqual(block["main_text"], "only readable text")
        self.assertTrue(block["review"])


class UnifyStalePageTests(unittest.TestCase):
    def test_rerun_with_fewer_pages_drops_stale_unified_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "out")
            doc = out / "doc"
            merged = doc / "merged"
            udir = doc / "unified"
            merged.mkdir(parents=True)
            udir.mkdir()
            (merged / "page_0.json").write_text(
                json.dumps({"doc": "doc", "page": 1, "w": 100, "h": 100, "merged": []}),
                encoding="utf-8")
            (udir / "page_0.json").write_text('{"unified": []}', encoding="utf-8")
            (udir / "page_1.json").write_text('{"unified": []}', encoding="utf-8")

            summary = unify.unify_doc("doc", str(out))

            self.assertEqual(summary["pages"], 1)
            self.assertFalse((udir / "page_1.json").exists())
            pages, pdata = read_unified(str(udir))
            self.assertEqual(pages, [0])
            self.assertEqual(list(pdata), [0])


if __name__ == "__main__":
    unittest.main()
