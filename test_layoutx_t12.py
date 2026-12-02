# -*- coding: utf-8 -*-
"""T12 回归：拦截两类英式投稿状态日期行，保留真实书目与书名。

临时重放目录一律放项目外 kci_t12；不碰 out/ 原始产物。
运行：python -B -X utf8 test_layoutx_t12.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

PIPE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PIPE)

from layoutx import references as R

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                        "Temp", "kci_t12")

DOC1 = "13564496"
DOC2 = "13578196"
LINE1 = "Received: April, 15, 2024"
LINE2 = ("• Received: 11 February 2025, "
         "Revised(1st: 10 April 2025, 2nd: 19 May 2025), "
         "Accepted: 16 July 2025.")
BOOK = ("Wong, P. T. P. 1994. Death Attitude Profile-Revised: "
        "A multidimensional measure.")


def _src_out(doc):
    if doc == DOC1:
        return os.path.join(PIPE, "out", doc)
    return os.path.join("E:\\", "KCI11_17", "out", doc)


def _copy_doc(root, doc, src):
    dst = os.path.join(root, doc)
    os.makedirs(dst)
    shutil.copytree(os.path.join(src, "unified"), os.path.join(dst, "unified"))
    shutil.copy2(os.path.join(src, "merged.json"), os.path.join(dst, "merged.json"))
    meta = os.path.normpath(os.path.join(src, "..", "..", "out_layout",
                                         doc, "metadata.json"))
    shutil.copy2(meta, os.path.join(dst, "metadata.json"))
    return dst


class T12DateFilterTest(unittest.TestCase):
    """日期形态与边界：投稿状态拦截，书名与出版日期保留。"""

    def test_target_lines_rejected(self):
        # 两条实际写入过 references 的真实 OCR 行。
        self.assertFalse(R.is_valid_reference({"text": LINE1}))
        self.assertFalse(R.is_valid_reference({"text": LINE2}))

    def test_month_comma_day_year(self):
        for line in ("Received: April, 15, 2024", "Revised: May 29, 2024",
                     "Accepted: May 30, 2024"):
            self.assertFalse(R.is_valid_reference({"text": line}), line)

    def test_day_month_year(self):
        for line in ("Received: 11 February 2025", "Accepted: 16 July 2025"):
            self.assertFalse(R.is_valid_reference({"text": line}), line)

    def test_repeated_revision_status(self):
        self.assertFalse(R.is_valid_reference(
            {"text": "Revised(1st: 10 April 2025, 2nd: 19 May 2025)"}))

    def test_existing_admin_patterns_still_rejected(self):
        for line in ("Received: August 28, 2023",
                     "Revised: (1st) October 26, 2023",
                     "Received: 2020, Journal of Tests, 3(1), 1-20.",
                     "Revised: 2021, Journal of Tests, 4(2), 21-40.",
                     "최초접수일: 2023년 11월 8일",
                     "This study examines the references."):
            self.assertFalse(R.is_valid_reference({"text": line}), line)

    def test_revised_book_titles_kept(self):
        self.assertTrue(R.is_valid_reference({"text": BOOK}))
        self.assertTrue(R.is_valid_reference({
            "text": "Kim, S. (2024). Revised editions of classic texts. "
                    "Journal of Books, 5(2), 1-20."}))


class T12RealReplayTest(unittest.TestCase):
    """在项目外临时目录重放两篇真实文档，核对条目与脚注。"""

    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="replay_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        os.makedirs(cls.root)
        cls.refs = {}
        for doc in (DOC1, DOC2):
            src = _src_out(doc)
            if not os.path.isdir(os.path.join(src, "unified")):
                continue
            _copy_doc(cls.root, doc, src)
            cls.refs[doc] = R.extract_references(doc, cls.root)[0]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _raws(self, doc):
        return [r.get("raw") or "" for r in self.refs.get(doc, [])]

    def test_no_target_line_in_references(self):
        self.assertIn(DOC1, self.refs)
        self.assertIn(DOC2, self.refs)
        self.assertFalse(any(LINE1 in t for t in self._raws(DOC1)), self._raws(DOC1))
        self.assertFalse(any("Received: 11 February 2025" in t
                             for t in self._raws(DOC2)), self._raws(DOC2))

    def test_adjacent_real_references_kept(self):
        self.assertTrue(any("Swales, J. M., & Feak, C. B. (2004)" in t
                            for t in self._raws(DOC1)), self._raws(DOC1))
        self.assertTrue(any("별표 5(제20조제1항 관련)" in t
                            for t in self._raws(DOC2)), self._raws(DOC2))

    def test_original_unified_footnotes_untouched(self):
        # 重放只读原始产物；unified 中脚注文本逐字保持。
        for doc in (DOC1, DOC2):
            src = os.path.join(_src_out(doc), "unified")
            dst = os.path.join(self.root, doc, "unified")
            for fn in os.listdir(src):
                with io.open(os.path.join(src, fn), encoding="utf-8") as fh:
                    before = fh.read()
                with io.open(os.path.join(dst, fn), encoding="utf-8") as fh:
                    after = fh.read()
                self.assertEqual(before, after, (doc, fn))
        with io.open(os.path.join(_src_out(DOC2), "unified", "page_31.json"),
                     encoding="utf-8") as fh:
            page = json.load(fh)
        u = next(x for x in page["unified"] if x["uid"] == "u31_5")
        self.assertIn("Research Fellow, Korea Institute for Industrial Economics",
                      u["main_text"])
        self.assertIn("Associate Research Fellow", u["main_text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
