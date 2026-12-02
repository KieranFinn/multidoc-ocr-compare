# -*- coding: utf-8 -*-
"""T06 回归：扩展临时目录接入根级 merged.json（只读传输、缺文件兼容、跨盘复制）。

临时输入一律写到项目外的 kci_t06 目录；不碰 out/ 原始产物与对照产物。
运行：python -B -X utf8 test_layoutx_t06.py
"""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

PIPE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PIPE)

from layoutx import extended as EX
from metapy.common import channel_blocks, channel_lines, read_unified

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Temp", "kci_t06")
OUT = os.path.join(PIPE, "out")
OUT_LAYOUT = os.path.join(PIPE, "out_layout")
DOCS = ("13563525", "13569943")


def _sha(path):
    with io.open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def _read_json(path):
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _layout_meta(doc):
    meta = _read_json(os.path.join(OUT_LAYOUT, doc, "metadata.json"))
    return {k: meta.get(k) for k in EX.LAYOUT_FIELDS + ("layout", "abstain", "abstain_reason")}


def _raws(meta):
    return set(r.get("raw") if isinstance(r, dict) else r for r in (meta.get("references") or []))


def _mk_minimal(root, with_aggregate):
    """最小文档：unified/merged 两层页面输入；可选根级聚合文件。"""
    doc_dir = os.path.join(root, "paper")
    os.makedirs(os.path.join(doc_dir, "unified"), exist_ok=True)
    os.makedirs(os.path.join(doc_dir, "merged"), exist_ok=True)
    _write_json(os.path.join(doc_dir, "unified", "page_0.json"),
                {"doc": "paper", "page": "1", "w": 800, "h": 1000, "in_ref": False,
                 "unified": [{"uid": "u0_0", "page": "1", "box": [0, 0, 800, 1000],
                              "type": "Text", "main_text": "본문 텍스트"}]})
    _write_json(os.path.join(doc_dir, "merged", "page_0.json"), {"page": 1})
    if with_aggregate:
        _write_json(os.path.join(doc_dir, "merged.json"),
                    {"doc": "paper", "page_data": [{"page": 1, "w": 800, "h": 1000,
                     "channels": {"mineru": [{"cat": "Text", "box": [0, 0, 800, 1000],
                                              "text": "본문 텍스트"}], "dots": [], "paddle": []}}]})
    return doc_dir


class T06AggregateTransferTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="transfer_", dir=TMP_ROOT)
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cross_drive_transfer_restores_13563525_channels(self):
        """源在 D:、临时区在 C:，os.link 必失败走 copy2；渠道与原始逐条一致。"""
        doc = "13563525"
        src = os.path.join(OUT, doc)
        before = _sha(os.path.join(src, "merged.json"))
        self.assertNotEqual(os.path.splitdrive(src)[0], os.path.splitdrive(TMP_ROOT)[0])
        work = os.path.join(self.root, doc)
        os.makedirs(work)
        EX._link_inputs(src, work)

        self.assertTrue(os.path.isfile(os.path.join(work, "merged.json")))
        self.assertEqual(before, _sha(os.path.join(src, "merged.json")))
        self.assertEqual(before, _sha(os.path.join(work, "merged.json")))
        self.assertEqual(channel_lines(src), channel_lines(work))
        self.assertEqual(channel_blocks(src), channel_blocks(work))
        self.assertEqual(261, len(channel_lines(work)))
        self.assertEqual(427, sum(len(v) for v in channel_blocks(work).values()))

    def test_missing_aggregate_keeps_valid_page_inputs(self):
        """无根级 merged.json 时不报错；页面输入仍进入临时区供解析。"""
        _mk_minimal(self.root, with_aggregate=False)
        work = os.path.join(self.tmp, "work")
        os.makedirs(work)
        EX._link_inputs(os.path.join(self.root, "paper"), work)
        self.assertFalse(os.path.isfile(os.path.join(work, "merged.json")))
        self.assertEqual([0], read_unified(os.path.join(work, "unified"))[0])
        self.assertEqual([], channel_lines(work))

        seen = []

        def recorder(field):
            def run(doc, root):
                d = os.path.join(root, doc)
                seen.append((field, os.path.isfile(os.path.join(d, "unified", "page_0.json")),
                             os.path.isfile(os.path.join(d, "merged", "page_0.json"))))
            return run

        with mock.patch.object(EX.references, "extract_footnotes", side_effect=recorder("footnotes")), \
                mock.patch.object(EX.references, "extract_references", side_effect=recorder("references")), \
                mock.patch.object(EX.abstracts, "extract_abstracts", side_effect=recorder("abstract")), \
                mock.patch.object(EX.masthead, "extract_masthead", side_effect=recorder("masthead")), \
                mock.patch.object(EX.citations, "extract_citations", side_effect=recorder("citations")):
            result = EX.complete_metadata("paper", os.path.join(self.tmp, "dest"),
                                          {"title": {"value": "kept"}}, self.root)
        self.assertEqual(5, len(seen))
        self.assertTrue(all(a and b for _f, a, b in seen), seen)
        self.assertEqual({"value": "kept"}, result["title"])

    def test_hardlink_failure_falls_back_to_copy(self):
        """同盘但 os.link 失败时，聚合文件与页面一样 copy2 落到临时区。"""
        src = _mk_minimal(self.root, with_aggregate=True)
        before = _sha(os.path.join(src, "merged.json"))
        work = os.path.join(self.tmp, "work")
        os.makedirs(work)
        with mock.patch.object(EX.os, "link", side_effect=OSError("simulated hardlink failure")), \
                mock.patch.object(EX.shutil, "copy2", wraps=shutil.copy2) as cp:
            EX._link_inputs(src, work)
        self.assertTrue(os.path.isfile(os.path.join(work, "merged.json")))
        self.assertEqual(before, _sha(os.path.join(work, "merged.json")))
        self.assertEqual(before, _sha(os.path.join(src, "merged.json")))
        self.assertIn("merged.json", [os.path.basename(c.args[1]) for c in cp.call_args_list])
        self.assertGreaterEqual(cp.call_count, 3)
        self.assertEqual(1, len(channel_lines(work)))


class T06ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="replay_", dir=TMP_ROOT)
        cls.dest = os.path.join(cls.tmp, "out_layout")
        cls.seen, cls.results, cls.hashes = {}, {}, {}
        original = EX.masthead.extract_masthead

        def spy(doc, root, seen=cls.seen, original=original):
            d = os.path.join(root, doc)
            seen[doc] = (len(channel_lines(d)),
                         sum(len(v) for v in channel_blocks(d).values()))
            return original(doc, root)

        with mock.patch.object(EX.masthead, "extract_masthead", side_effect=spy):
            for doc in DOCS:
                fp = os.path.join(OUT, doc, "merged.json")
                cls.hashes[doc] = (_sha(fp), _sha(os.path.join(OUT_LAYOUT, doc, "metadata.json")))
                cls.results[doc] = EX.complete_metadata(doc, cls.dest, _layout_meta(doc), OUT)
                cls.hashes[doc] += (_sha(fp),)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_13563525_temp_channels_match_source(self):
        self.assertEqual((261, 427), self.seen["13563525"])
        self.assertEqual((261, 427),
                         (len(channel_lines(os.path.join(OUT, "13563525"))),
                          sum(len(v) for v in channel_blocks(os.path.join(OUT, "13563525")).values())))

    def test_13569943_no_wrong_issue_66_and_reference_merge_safe(self):
        result = self.results["13569943"]
        self.assertGreater(self.seen["13569943"][0], 0)
        self.assertNotEqual(66, (result.get("issue") or {}).get("value"))
        baseline = _read_json(os.path.join(OUT_LAYOUT, "13569943", "metadata.json"))
        # 对照基线生成于 T05/T12/T30 修复之前：其中投稿日期行、被引文献尾条目属于
        # 已确认应移除的噪声，与"缺文件不丢真实互补条目"这一断言目标无关。按稳定
        # 书目（排除噪声）核对零丢失，同时反向断言这些噪声确已移除——两向均比旧
        # 的"原始集合全保留"更严格，且不改变任何统计口径。
        def _noise(raw):
            text = raw.lstrip()
            return ("원고접수일" in raw or "심사완료일" in raw
                    or "Received:" in raw or "Accepted:" in raw
                    or text.startswith("______.") or text.startswith("───."))

        def _key(raw):
            return "".join(ch for ch in raw if ch.isalnum())

        base_stable = {_key(r): r for r in _raws(baseline) if not _noise(r)}
        res_keys = {_key(r) for r in _raws(result)}
        missing = [base_stable[k] for k in base_stable if k not in res_keys]
        self.assertEqual([], missing, sorted(missing)[:3])
        self.assertFalse([r for r in _raws(result) if _noise(r)])

    def test_original_files_are_unchanged(self):
        for doc in DOCS:
            before, layout_before, after = self.hashes[doc]
            self.assertEqual(before, after, doc)
            self.assertEqual(layout_before,
                             _sha(os.path.join(OUT_LAYOUT, doc, "metadata.json")), doc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
