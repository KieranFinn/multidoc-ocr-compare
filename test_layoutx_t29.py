# -*- coding: utf-8 -*-
"""T29 回归：显式英文摘要遇相邻韩文语言区即止，正常跨页续段不受影响。
原始 out/ 与 E:\\KCI11_17 只读；重放一律复制到项目外临时目录。
"""
import json
import pathlib
import shutil
import tempfile
import unittest

from metapy.abs import _collect_abstract

from layoutx.abstracts import _is_korean_region_head, _limit_english_region, extract_abstracts

PIPE = pathlib.Path(__file__).resolve().parent
TMP_ROOT = pathlib.Path(r"C:\Users\Administrator\AppData\Local\Temp\kci_t29")
SRC_79096 = pathlib.Path(r"E:\KCI11_17\out\13579096")
SRC_63562 = PIPE / "out" / "13563562"


def _blk(page, uid, typ, box, text):
    return {"page": page, "uid": uid, "type": typ, "box": list(box),
            "main_text": text, "cross_page": {}}


class EnglishRegionBoundaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="t29_", dir=str(TMP_ROOT))
        self.root = pathlib.Path(self.tmp.name)
        self.out_root = self.root / "out"
        self.out_root.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _replay(self, src, doc):
        shutil.copytree(src, self.out_root / doc)
        result = extract_abstracts(doc, str(self.out_root))
        meta = json.loads((self.out_root / doc / "metadata.json").read_text(encoding="utf-8"))
        return result["abstract_en"], meta

    def test_13579096_stops_at_opposite_column_korean_header(self):
        en, _ = self._replay(SRC_79096, "13579096")
        value = en["value"] or ""
        uids = en["confidence"]["body_uids"]
        self.assertTrue(value.startswith("This study aims to analyze the musical and narrative"))
        self.assertEqual("u1_10", en["confidence"]["uid_head"])
        self.assertEqual(["u1_11"], uids)
        self.assertNotIn("u1_15", uids)
        self.assertNotIn("본 연구는", value)
        self.assertFalse(any(u.startswith(("u2_", "u3_")) for u in uids))

    def test_13563562_keeps_t19_recovered_body_and_korean_selection(self):
        en, meta = self._replay(SRC_63562, "13563562")
        value = en["value"] or ""
        uids = en["confidence"]["body_uids"]
        self.assertTrue(value.startswith("This article explores how transition dementia care labor"))
        self.assertEqual(["u7_9", "u7_19", "u7_23"], uids)
        for uid in ("u7_5", "u7_6", "u7_24"):
            self.assertNotIn(uid, uids)
        self.assertTrue((meta["abstract"]["value"] or "").startswith(
            "이 논문은 치매 노인 돌봄 노동이"))

    def test_normal_english_abstract_continues_across_pages(self):
        head = _blk(1, "h", "Section-header", (700, 100, 900, 130), "Abstract")
        body1 = _blk(1, "en1", "Text", (700, 150, 1100, 240),
                     "This study reports stable findings across the first page of the abstract.")
        body2 = _blk(2, "en2", "Text", (700, 150, 1100, 260),
                     "The second page continues the same abstract with additional evidence and implications.")
        pdata = {0: {"w": 1200, "h": 1000, "unified": [head, body1]},
                 1: {"w": 1200, "h": 1000, "unified": [body2]}}
        limited, pages, boundary = _limit_english_region(pdata, [0, 1], head)
        self.assertIsNone(boundary)
        text, uids = _collect_abstract(limited, pages, head)
        self.assertEqual(["en1", "en2"], uids)
        self.assertTrue(text.startswith("This study reports stable findings"))
        self.assertIn("additional evidence", text)

    def test_opposite_column_korean_header_cuts_before_korean_body(self):
        head = _blk(1, "h", "Section-header", (700, 100, 900, 130), "Abstract")
        body = _blk(1, "en1", "Text", (700, 150, 1100, 220),
                    "This study reports a complete English abstract before the adjacent Korean region.")
        ko_head = _blk(1, "ko_head", "Section-header", (60, 200, 200, 230), "초록")
        ko_body = _blk(1, "ko_body", "Text", (60, 240, 600, 330),
                       "본 연구는 영문 요약 뒤의 한국어 영역을 검증한다.")
        pdata = {0: {"w": 1200, "h": 1000,
                     "unified": [head, body, ko_head, ko_body]}}
        limited, pages, boundary = _limit_english_region(pdata, [0], head)
        self.assertEqual("ko_head", boundary)
        self.assertEqual([0], pages)
        self.assertNotIn("ko_body", [u["uid"] for u in limited[0]["unified"]])
        text, uids = _collect_abstract(limited, pages, head)
        self.assertEqual(["en1"], uids)
        self.assertNotIn("본 연구는", text)

    def test_small_korean_phrase_inside_english_sentence_is_not_a_header(self):
        head = _blk(1, "h", "Section-header", (700, 100, 900, 130), "Abstract")
        body = _blk(1, "en1", "Text", (700, 150, 1100, 260),
                    "This study examines 정서적 changes in the sample and reports a clear "
                    "effect across all sites without changing the English region.")
        self.assertFalse(_is_korean_region_head(body))
        pdata = {0: {"w": 1200, "h": 1000, "unified": [head, body]}}
        limited, pages, boundary = _limit_english_region(pdata, [0], head)
        self.assertIsNone(boundary)
        text, uids = _collect_abstract(limited, pages, head)
        self.assertEqual(["en1"], uids)
        self.assertIn("정서적", text)


if __name__ == "__main__":
    unittest.main()

