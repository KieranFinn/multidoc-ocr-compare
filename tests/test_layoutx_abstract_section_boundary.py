# -*- coding: utf-8 -*-
"""OD-04: 无显式摘要头回退不得把声明章节当作 abstract_en。"""

import os
import shutil
import sys
import tempfile
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)

from layoutx import abstracts
from metapy import abs as mabs
from metapy.common import read_unified

BODY = (
    "This study examines how disclosure policies shape trust in clinical journals and "
    "whether authors' conflict disclosures influence readers' judgments of evidence. "
    "We analyze a corpus of editorial statements and survey responses from reviewers. "
    "The results indicate that transparent reporting improves perceived credibility."
)


def _unit(uid, kind, text, y):
    return {"uid": uid, "type": kind, "box": [100.0, float(y), 700.0, float(y) + 40],
            "main_text": text, "review": False, "confidence": {"level": "high"},
            "cross_page": {}}


def _pages(blocks):
    pdata = {0: {"w": 1240, "h": 1653, "page": 0, "unified": blocks}}
    return [0], pdata


class DeclarationBoundaryTest(unittest.TestCase):
    def test_real_declaration_head_not_abstract(self):
        root = r"E:\1124\out"
        udir = os.path.join(root, "13645508", "unified")
        if not os.path.isdir(udir):
            self.skipTest("missing real sample 13645508")
        pages, pdata = read_unified(udir)
        self.assertIsNone(abstracts._english_without_header(pdata, pages))
        with tempfile.TemporaryDirectory(prefix="od04_test_") as tmp:
            dst = os.path.join(tmp, "13645508")
            os.makedirs(dst)
            shutil.copytree(udir, os.path.join(dst, "unified"))
            shutil.copy2(os.path.join(root, "13645508", "metadata.json"),
                         os.path.join(dst, "metadata.json"))
            got = abstracts.extract_abstracts("13645508", tmp)
        self.assertFalse((got.get("abstract_en") or {}).get("value"))
        self.assertNotIn("Editor-in-Chief", (got.get("abstract") or {}).get("value") or "")

    def test_real_body_mentioning_conflict_is_kept(self):
        pages, pdata = _pages([
            _unit("u0_2", "Section-header", "Disclosure Policies and Public Trust", 100),
            _unit("u0_3", "Text", BODY, 200),
        ])
        result = abstracts._english_without_header(pdata, pages)
        self.assertIsNotNone(result)
        self.assertEqual(BODY, result["value"])
        self.assertIn("conflict disclosures", result["value"])

    def test_declaration_after_abstract_is_not_merged(self):
        for heading in ("Conflicts of interest", "Competing interests",
                        "Declaration of competing interest", "Funding sources",
                        "Author contributions", "ORCID"):
            with self.subTest(heading=heading):
                pages, pdata = _pages([
                    _unit("u0_2", "Section-header", "Disclosure Policies and Public Trust", 100),
                    _unit("u0_3", "Text", BODY, 200),
                    _unit("u0_4", "Section-header", heading, 400),
                    _unit("u0_5", "Text",
                          "The authors declare no competing interests and no external "
                          "funding was received for this work.", 450),
                ])
                result = abstracts._english_without_header(pdata, pages)
                self.assertIsNotNone(result)
                self.assertEqual(BODY, result["value"])
                self.assertNotIn("no competing interests", result["value"])

    def test_declaration_head_alone_yields_no_abstract(self):
        for heading in ("Conflicts of interest", "Conflict of interest",
                        "Competing interests", "Declaration of competing interest"):
            with self.subTest(heading=heading):
                pages, pdata = _pages([
                    _unit("u0_2", "Section-header", heading, 100),
                    _unit("u0_3", "Text",
                          "Ji Whan Han is the Editor-in-Chief of this journal. No potential "
                          "conflicts of interest relevant to this article were reported. "
                          "The author alone is responsible for the content of this work.", 200),
                ])
                self.assertIsNone(abstracts._english_without_header(pdata, pages))

    def test_metapy_recovery_guards(self):
        self.assertTrue(mabs._is_tail_decl_block(
            _unit("u9_2", "Section-header", "Conflicts of interest", 100)))
        self.assertFalse(mabs._is_tail_decl_block(
            _unit("u9_2", "Section-header", "Conflicts and trust in editorial policy", 100)))
        self.assertFalse(mabs._is_tail_decl_block(
            _unit("u9_3", "Text", "No conflicts of interest were reported by the author.", 140)))

    def test_full_candidate_does_not_restore_declaration_or_korean_body(self):
        root = r"E:\1124\out"
        if not os.path.isdir(os.path.join(root, "13645508", "unified")):
            self.skipTest("missing real sample 13645508")
        import stages
        with tempfile.TemporaryDirectory(prefix="od04_full_") as tmp:
            _fp, meta = stages.extract_layoutx_candidate("13645508", root, tmp)
        self.assertFalse((meta.get("abstract_en") or {}).get("value"))
        self.assertFalse((meta.get("abstract") or {}).get("value"))

    def test_real_no_header_tail_abstract_preserved(self):
        udir = os.path.join(PIPE, "out", "13564024", "unified")
        if not os.path.isdir(udir):
            self.skipTest("missing real sample 13564024")
        pages, pdata = read_unified(udir)
        result = abstracts._english_without_header(pdata, pages)
        self.assertIsNotNone(result)
        self.assertGreater(len(result["value"]), 1000)
        self.assertEqual("u24_2", result["confidence"]["uid_head"])
        self.assertTrue(result["value"].startswith("There has been continuous interest"))


class AbstractLeadAndTailBoundaryTest(unittest.TestCase):
    def test_multi_author_lead_is_not_abstract_text(self):
        byline = ("Seondong Heo $ ^{*} $, Hwaseong Lee $ ^{**} $, "
                  "Moosung Park $ ^{***} $, Hyunwoo Lee $ ^{****} $")
        self.assertTrue(mabs._english_lead_line(byline))
        self.assertFalse(mabs._english_lead_line(
            "CAN Intrusion Detection Model Using Transformer"))

    def test_collect_stops_at_control_keyword_and_korean_section(self):
        head = _unit("u0_1", "Section-header", "Abstract", 100)
        head["page"] = 1
        author = _unit("u0_2", "Text", "Seondong Heo $ ^{*} $, Hwaseong Lee $ ^{**} $", 160)
        body = _unit("u0_3", "Text", BODY, 210)
        keywords = _unit("u0_4", "Text", "\x07Keywords : Transformer, CAN", 650)
        korean = _unit("u0_5", "Text", "1. 서론\n이 논문은 후속 본문이다.", 700)
        pdata = {0: {"w": 1000, "h": 1000, "page": 1, "unified": [head, author, body, keywords, korean]}}
        text, _uids = mabs._collect_abstract(pdata, [0], head, skip_fold="unusedtitle")
        self.assertEqual(BODY, text)
        self.assertNotIn("Seondong", text)
        self.assertNotIn("후속", text)


if __name__ == "__main__":
    unittest.main()
