# -*- coding: utf-8 -*-
"""T23：长行逗号倒置星标作者串的解析与已核作者零退化回归。"""
import json
import os
import shutil
import sys
import tempfile
import unittest

PIPE = os.path.dirname(os.path.abspath(__file__))
LAYOUT = os.path.join(PIPE, "layoutx")
sys.path.insert(0, LAYOUT)
import coverage_audit
import extract
import fingerprint
import signature

DOC = "13571799"  # 仅作测试证据，不进入生产规则
SRC_KCI11 = r"E:\KCI11_17\out"
SRC_1124 = os.path.join(PIPE, "out")
TRUTH = os.path.join(LAYOUT, "truth", "authors_regression_v1.jsonl")
LINE = ("Baik, Seungwon** · Kim, Wukki*** · Lee, Namrye**** · Yi, Haeyen*****"
        " · Jeong, Yongjun****** · Ahn, Namsu********")
NAMES = ["Baik, Seungwon", "Kim, Wukki", "Lee, Namrye", "Yi, Haeyen",
         "Jeong, Yongjun", "Ahn, Namsu"]
MARKERS = ["**", "***", "****", "*****", "******", "********"]
ANCHOR_UID = "u0_6"
ANCHOR_BOX = [260.9, 495.1, 893.1, 558.7]


def valid_rows():
    with open(TRUTH, encoding="utf-8") as f:
        return [json.loads(x) for x in f
                if x.strip() and json.loads(x).get("status") == "valid"]


class SignatureCommaStarTest(unittest.TestCase):
    def test_long_line_dispatch_and_full_parse(self):
        self.assertEqual("roman_comma_star", signature.dispatch(LINE))
        parts = signature.roman_comma_star_parts(LINE)
        self.assertEqual(NAMES, [name for name, _ in parts])
        self.assertEqual(MARKERS, ["".join(marks) for _, marks in parts])
        authors = signature.PARSERS["roman_comma_star"](
            LINE, {"uid": ANCHOR_UID, "box": ANCHOR_BOX}, {"votes": lambda _: 3})
        self.assertEqual(NAMES, [a["name"] for a in authors])
        self.assertEqual(MARKERS, ["".join(a["markers"]) for a in authors])
        for a in authors:
            self.assertEqual(ANCHOR_UID, a["uid"])
            self.assertEqual(ANCHOR_BOX, a["box"])
            self.assertEqual("layoutx_roman_comma_star", a["source"])

    def test_short_list_still_uses_existing_parser(self):
        short = "Baik, Seungwon** · Kim, Wukki***"
        self.assertEqual("roman_star", signature.dispatch(short))
        self.assertEqual([], signature.roman_comma_star_parts(short))

    def test_header_reference_and_body_are_rejected(self):
        cases = (
            "INSTITUTE OF DEFENSE ACQUISITION PROGRAM",
            "Smith, John · Doe, Jane · 2020. Journal of Military Studies, volume 12, "
            "issue 3, pages 45-60, review article.",
            "In this study, Baik, Seungwon** · Kim, Wukki*** analyzed the reliability "
            "program data and reported a defect ratio.",
        )
        for text in cases:
            self.assertNotEqual("roman_comma_star", signature.dispatch(text), text)
            self.assertEqual([], signature.roman_comma_star_parts(text), text)


class ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp_root = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Temp")
        os.makedirs(temp_root, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="kci_t23_", dir=temp_root)
        cls.root = os.path.join(cls.tmp, "src")
        cls.out = os.path.join(cls.tmp, "out")
        os.makedirs(cls.root)
        os.makedirs(cls.out)
        sources = {DOC: os.path.join(SRC_KCI11, DOC)}
        for row in valid_rows():
            dataset = row["dataset"]
            base = SRC_1124 if dataset == "1124" else SRC_KCI11
            sources[row["doc"]] = os.path.join(base, row["doc"])
        for doc, src in sources.items():
            shutil.copytree(src, os.path.join(cls.root, doc))
        fingerprint.configure(cls.root)
        extract.configure(cls.root, cls.out)
        with open(os.path.join(LAYOUT, "clusters.json"), encoding="utf-8") as f:
            cls.clusters = json.load(f)["cluster_list"]

    def test_13571799_extracts_six_authors_in_byline_order(self):
        meta = extract.extract(fingerprint.fingerprint(DOC), self.clusters)
        authors = meta.get("authors") or []
        self.assertEqual(NAMES, [a["name"] for a in authors])
        self.assertEqual(MARKERS, ["".join(a["markers"]) for a in authors])
        for a in authors:
            self.assertEqual(ANCHOR_UID, a["uid"])
            self.assertEqual(ANCHOR_BOX, a["box"])
            self.assertEqual("roman_comma_star", a["_parser"])
        self.assertFalse(meta.get("abstain"))
        self.assertNotIn("INSTITUTE OF DEFENSE", " ".join(a["name"] for a in authors))

    def test_nineteen_verified_authors_are_unchanged(self):
        for row in valid_rows():
            doc = row["doc"]
            meta = extract.extract(fingerprint.fingerprint(doc), self.clusters)
            folder = os.path.join(self.out, doc)
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "metadata.json"), "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False)
        result = coverage_audit.audit(TRUTH, self.out, verbose=True)
        self.assertEqual(19, result["truth"])
        self.assertEqual(1.0, result["coverage"])
        self.assertEqual([], result["partial"])
        self.assertEqual([], result["miss"])


if __name__ == "__main__":
    unittest.main()
