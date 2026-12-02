# -*- coding: utf-8 -*-
"""T13 回归：渠道长列表不再整体替换已有书目；互补项按证据逐条并入。

临时输入一律写到项目外的 kci_t13 目录；不碰 out/ 原始产物。
运行：python -B -X utf8 test_layoutx_t13.py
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

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Temp", "kci_t13")
OUT = os.path.join(PIPE, "out")
OUT_LAYOUT = os.path.join(PIPE, "out_layout")
W, H = 800.0, 1000.0

BASE = "Alpha, Beta (2018). Title of base entry only. Journal of Something, 12(3), 45-60."
COMP1 = "1 Beta, Gamma (2019). Complementary first entry. Journal of Tests, 3(1), 1-20."
COMP2 = "2 Delta, Epsilon (2020). Complementary second entry. Review of Tests, 4(2), 21-40."
NOISE1 = "3 Received: 2020, Journal of Tests, 3(1), 1-20."
NOISE2 = "4 투고일 2020. 본 연구는 지원에 의하여 수행되었다."
NOISE3 = "5 Revised: 2021, Journal of Tests, 4(2), 21-40."


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def _unit(uid, text, box=None):
    return {"uid": uid, "page": "1", "box": box or [0, 100, W, 200], "type": "Text",
            "main_text": text, "readings": [], "review": [],
            "confidence": {"level": "high"}}


def _mk_doc(root, doc, pages):
    """pages: {页码(1基): (unified 文本列表, 渠道文本列表)}。"""
    d = os.path.join(root, doc)
    os.makedirs(os.path.join(d, "unified"), exist_ok=True)
    pdata = []
    for p, (utexts, chtexts) in sorted(pages.items()):
        units = [_unit("u%d_%d" % (p - 1, i), t, [0, 100 + 110 * i, W, 190 + 110 * i])
                 for i, t in enumerate(utexts)]
        _write_json(os.path.join(d, "unified", "page_%d.json" % (p - 1)),
                    {"doc": doc, "page": str(p), "w": W, "h": H, "in_ref": True,
                     "unified": units})
        pdata.append({"page": p, "w": W, "h": H,
                      "channels": {"mineru": [{"cat": "Text", "box": [0, 100, W, 200],
                                               "text": t} for t in chtexts],
                                   "dots": [], "paddle": []}})
    _write_json(os.path.join(d, "merged.json"), {"doc": doc, "page_data": pdata})
    _write_json(os.path.join(d, "metadata.json"), {"doc": doc})
    return d


class T13MergeTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="merge_", dir=TMP_ROOT)
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, doc, pages):
        _mk_doc(self.root, doc, pages)
        return R.extract_references(doc, self.root)[0]

    def test_complementary_entries_survive_longer_bare_list(self):
        """主体 1 条、bare 2 条互补：三条全留，bare 不因条数多而整体替换。"""
        refs = self._run("t13comp", {1: ([BASE], [COMP1 + "\n" + COMP2])})
        raws = [r["raw"] for r in refs]
        self.assertEqual(len(refs), 3, raws)
        for text in (BASE, COMP1, COMP2):
            self.assertIn(text, raws)
        self.assertEqual(sorted(r["num"] for r in refs if r["num"]), [1, 2])
        self.assertTrue(all(r["page"] == 1 and r["uid"] and r["box"] for r in refs))

    def test_duplicate_reading_merged_by_structure(self):
        """同条读法合一条：带编号的渠道读法结构证据更强，替换无编号主体读法。"""
        refs = self._run("t13dup", {1: ([BASE], ["1 " + BASE])})
        self.assertEqual(len(refs), 1, [r["raw"] for r in refs])
        self.assertEqual(refs[0]["num"], 1)
        # 反向：主体已有编号、square 无编号，保留主体编号读法。
        numbered = "1. " + BASE
        refs = self._run("t13dup2", {1: ([numbered], ["■ " + BASE])})
        self.assertEqual(len(refs), 1, [r["raw"] for r in refs])
        self.assertEqual(refs[0]["raw"], numbered)
        self.assertEqual(refs[0]["num"], 1)

    def test_same_number_different_pages_kept(self):
        """不同页同编号的两条互补书目不得按编号误合。"""
        first = "1 Alpha, One (2019). First page entry. Journal of Tests, 1(1), 1-10."
        second = "1 Beta, Two (2020). Second page entry. Review of Tests, 2(2), 11-20."
        base2 = "Gamma, Delta (2021). Second page base entry. Journal of More, 5(1), 30-40."
        refs = self._run("t13pages", {1: ([BASE], [first]), 2: ([base2], [second])})
        self.assertEqual(len(refs), 4, [r["raw"] for r in refs])
        pairs = [(r["page"], r["num"], r["raw"]) for r in refs if r["raw"] in (first, second)]
        self.assertEqual(len(pairs), 2)
        self.assertEqual(sorted((p, n) for p, n, _ in pairs), [(1, 1), (2, 1)])
        self.assertEqual(len(set(pairs)), 2)

    def test_longer_noise_list_not_adopted_wholesale(self):
        """更长渠道列表含噪声时只并互补有效项，噪声不过关。"""
        refs = self._run("t13noise", {1: ([BASE], [COMP1 + "\n" + NOISE1 + "\n" + NOISE2 + "\n" + NOISE3])})
        raws = [r["raw"] for r in refs]
        self.assertIn(BASE, raws)
        self.assertIn(COMP1, raws)
        for noise in (NOISE1, NOISE2, NOISE3):
            self.assertNotIn(noise, raws)


class T13RealDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="real_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        cls.doc = "13569383"
        src = os.path.join(OUT, cls.doc)
        dst = os.path.join(cls.root, cls.doc)
        os.makedirs(dst)
        shutil.copytree(os.path.join(src, "unified"), os.path.join(dst, "unified"))
        shutil.copy2(os.path.join(src, "merged.json"), os.path.join(dst, "merged.json"))
        shutil.copy2(os.path.join(OUT_LAYOUT, cls.doc, "metadata.json"),
                     os.path.join(dst, "metadata.json"))
        cls.refs, cls.validation = R.extract_references(cls.doc, cls.root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_numbers_2_to_11_unique(self):
        nums = [r["num"] for r in self.refs]
        for num in range(2, 12):
            self.assertEqual(nums.count(num), 1, (num, nums))

    def test_page_and_uid_can_be_traced_back(self):
        with io.open(os.path.join(self.root, self.doc, "unified", "page_8.json"),
                     encoding="utf-8") as fh:
            page = json.load(fh)
        umap = {u["uid"]: u for u in page["unified"]}
        for r in self.refs:
            if r["num"] in range(2, 12):
                self.assertEqual(r["page"], 9, r["num"])
                self.assertIn(r["uid"], umap, r["num"])
                self.assertEqual(r["box"], umap[r["uid"]]["box"], r["num"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
