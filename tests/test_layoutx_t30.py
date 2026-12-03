"""Portable regression tests for date-style reference admission."""

import unittest

from layoutx import references
from metapy import refs as grammar


def _block(text, uid="u", page=0):
    unit = {"uid": uid, "type": "Text", "box": [0, 0, 100, 100],
            "main_text": text, "review": False, "confidence": {"level": "high"},
            "cross_page": {}}
    return {"p": page, "col": 0, "uid": uid, "u": unit, "t": text}


class DatedEntryGateTest(unittest.TestCase):
    def test_chinese_same_line_two_entries(self):
        text = ("杨志锦. 2023.10.25, “债务逻辑”, 21世纪经济报道. "
                "杜涛. 2023.05.24, “城投债压力”, 经济观察报.")
        entries = references._dated_entries([_block(text)], {0})
        self.assertEqual(2, len(entries))
        self.assertIn("杨志锦", entries[0]["text"])
        self.assertIn("杜涛", entries[1]["text"])

    def test_latin_dated_entry_kept(self):
        text = "Smith, J. 2020, A study of urban mobility. Journal of Transport, 12, 1-9."
        entries = references._dated_entries([_block(text)], {0})
        self.assertEqual(1, len(entries))
        self.assertIn("Smith, J. 2020", entries[0]["text"])

    def test_latin_parenthesised_year_entry_kept(self):
        text = "Lee, K. (2020). Another reference entry. Journal, 10, 1-5."
        entries = references._dated_entries([_block(text)], {0})
        self.assertEqual(1, len(entries))
        self.assertIn("Lee, K. (2020)", entries[0]["text"])

    def test_english_abstract_with_multiple_years_rejected(self):
        text = ("This paper explores the historical context of the flag, discovered in 2009 "
                "during the restoration. It was wrapped in 1919 newspapers and found in "
                "2019 archives. The study was published in 2021.")
        self.assertEqual([], references._dated_entries([_block(text)], {0}))

    def test_unfinished_continuation_rejected(self):
        text = "towards 2030 and beyond(ITU-R Report M.2516-0), 2022."
        self.assertEqual([], references._dated_entries([_block(text)], {0}))

    def test_main_grammar_keeps_normal_non_date_entries(self):
        text = ("Zhu, L. (2022). An improved feature pyramid network. Neurocomputing, 483, 127-139.\n"
                "Lee, F. (2021). Another reference entry. Journal, 10, 1-10.")
        entries = grammar._blocks_to_entries([_block(text)])
        self.assertEqual(2, len(entries))
        self.assertTrue(entries[0]["text"].startswith("Zhu, L."))

if __name__ == "__main__":
    unittest.main()
