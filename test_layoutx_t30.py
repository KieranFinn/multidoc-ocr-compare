# -*- coding: utf-8 -*-
"""T30 回归：日期式条目回退只接收书目条首或完整条目结构的片段。

原始 out/ 只读；重放一律复制到项目外临时目录 C:\\Users\\Administrator\\AppData\\Local\\Temp\\kci_t30。
"""
import os
import pathlib
import shutil
import tempfile
import unittest

from layoutx import references
from metapy import refs as grammar

PIPE = pathlib.Path(__file__).resolve().parent
TMP_ROOT = pathlib.Path(r"C:\Users\Administrator\AppData\Local\Temp\kci_t30")


def _block(text, uid="u", page=0):
    unit = {"uid": uid, "type": "Text", "box": [0, 0, 100, 100],
            "main_text": text, "review": False, "confidence": {"level": "high"},
            "cross_page": {}}
    return {"p": page, "col": 0, "uid": uid, "u": unit, "t": text}


def _unit_from_out(doc, page, uid):
    import json
    path = PIPE / "out" / doc / "unified" / ("page_%d.json" % page)
    data = json.loads(path.read_text(encoding="utf-8"))
    return next(u for u in data["unified"] if u["uid"] == uid)


def _real_block(doc, page, uid):
    unit = _unit_from_out(doc, page, uid)
    return {"p": page, "col": 0, "uid": uid, "u": unit, "t": unit["main_text"]}


class DatedEntryGateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)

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

    def test_real_ocr_abstract_not_dated_entry(self):
        block = _real_block("13563541", 15, "u15_7")
        entries = references._dated_entries([block], {15})
        self.assertFalse(any("This paper explores" in e["text"] for e in entries))

    def test_real_ocr_continuation_not_dated_entry(self):
        block = _real_block("13569383", 8, "u8_2")
        entries = references._dated_entries([block], {8})
        self.assertFalse(any(e["text"].startswith("towards 2030 and beyond") for e in entries))
        self.assertGreaterEqual(len(entries), 10)  # 编号后的正式条目仍保留

    def test_main_grammar_keeps_normal_non_date_entries(self):
        text = ("Zhu, L. (2022). An improved feature pyramid network. Neurocomputing, 483, 127-139.\n"
                "Lee, F. (2021). Another reference entry. Journal, 10, 1-10.")
        entries = grammar._blocks_to_entries([_block(text)])
        self.assertEqual(2, len(entries))
        self.assertTrue(entries[0]["text"].startswith("Zhu, L."))

    def test_replay_two_docs_keeps_normal_references(self):
        with tempfile.TemporaryDirectory(prefix="t30_", dir=str(TMP_ROOT)) as tmp:
            for doc in ("13563541", "13569383"):
                shutil.copytree(str(PIPE / "out" / doc), os.path.join(tmp, doc))
                refs, validation = references.extract_references(doc, tmp)
                self.assertTrue(refs)
                self.assertTrue(validation["region_pages"])
                bad = [r for r in refs
                       if "This paper explores" in (r.get("raw") or "")
                       or (r.get("raw") or "").startswith("towards 2030 and beyond")]
                self.assertEqual([], bad)


if __name__ == "__main__":
    unittest.main()
