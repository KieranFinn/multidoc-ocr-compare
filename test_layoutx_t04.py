# -*- coding: utf-8 -*-
"""T04 回归：工作台的 fingerprint / bylines 必须来自当前工作区的当前页面。

预生成的 layoutx/fingerprints.jsonl 只按 doc 索引、无输入版本校验；13563529
的缓存 bylines 少了当前页的 u0_4（doc ID 与 uid 仅作测试证据）。所有临时目录
都在项目外 C:\\Users\\Administrator\\AppData\\Local\\Temp\\kci_t04，不触碰 out/ 产物。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PIPE = os.path.dirname(os.path.abspath(__file__))
TMP_ROOT = r"C:\Users\Administrator\AppData\Local\Temp\kci_t04"

import stages
import layoutx.compare as lx_cmp      # 必须先于 extract：它把 layoutx/ 放进 sys.path
import layoutx.extract as lx
import layoutx.extended as lx_ext
import layoutx.adaptation_signals as lx_sig
import layoutx.fingerprint as lxf

DOC = "13563529"
CACHED_UIDS = ["u0_5", "u0_7", "u0_13", "u0_9"]   # 仅测试证据
FRESH_UID = "u0_4"                                 # 仅测试证据
TITLE_UID = "u0_3"                                 # 仅测试证据


def _meta(doc):
    return {
        "doc": doc, "layout": {"cluster_id": "C00"},
        "title": {"value": "t", "page": 0}, "title_en": {"value": None, "page": None},
        "authors": [], "affiliations": [], "keywords": [], "keywords_en": [],
    }


def _page(uids):
    blocks = [{"uid": "t0", "type": "Section-header",
               "box": [100, 100, 900, 160], "main_text": "테스트 제목입니다"}]
    for i, uid in enumerate(uids):
        blocks.append({"uid": uid, "type": "Text",
                       "box": [100 + i * 260, 200, 300 + i * 260, 230],
                       "main_text": "김철수" if i % 2 == 0 else "이영희"})
    return {"page": 0, "w": 1000, "h": 1000, "unified": blocks}


def _cached_record(doc):
    with open(os.path.join(PIPE, "layoutx", "fingerprints.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get("doc") == doc:
                return rec
    raise AssertionError("缓存里找不到测试证据 doc: %s" % doc)


class WorkbenchFingerprintTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix="t04_", dir=TMP_ROOT)
        self.root = self.tmp.name
        self.proj = os.path.join(self.root, "proj")       # 模拟 stages.HERE
        self.fpdir = os.path.join(self.proj, "layoutx")
        os.makedirs(self.fpdir)
        shutil.copy2(os.path.join(PIPE, "layoutx", "clusters.json"),
                     os.path.join(self.fpdir, "clusters.json"))
        self.fp_file = os.path.join(self.fpdir, "fingerprints.jsonl")
        self._old = (lxf.ROOT, lx.ROOT, lx.NEW)

    def tearDown(self):
        lxf.ROOT, lx.ROOT, lx.NEW = self._old
        self.tmp.cleanup()

    def _write_cache(self, records):
        with open(self.fp_file, "w", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _workspace(self, name, doc=DOC, real=False, page=None):
        out = os.path.join(self.root, name, "out")
        docdir = os.path.join(out, doc)
        uni = os.path.join(docdir, "unified")
        merged = os.path.join(docdir, "merged")
        os.makedirs(uni)
        os.makedirs(merged)
        with open(os.path.join(merged, "page_0.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")
        if real:
            src = os.path.join(PIPE, "out", doc, "unified")
            for n in os.listdir(src):
                if n.startswith("page_") and n.endswith(".json"):
                    shutil.copy2(os.path.join(src, n), os.path.join(uni, n))
        else:
            with open(os.path.join(uni, "page_0.json"), "w", encoding="utf-8") as fh:
                json.dump(_page(page if page is not None else ["uA", "uB"]),
                          fh, ensure_ascii=False)
        return out

    def _run(self, doc, out):
        seen = {}

        def fake_extract(fp, clusters):
            seen["fp"] = fp
            return _meta(doc)

        patches = (
            mock.patch.object(stages, "HERE", self.proj),
            mock.patch.object(stages, "_check_registry"),
            mock.patch.object(lx, "extract", fake_extract),
            mock.patch.object(lx_ext, "complete_metadata",
                              side_effect=lambda d, dest, meta, src: meta),
            mock.patch.object(lx_cmp, "verdict",
                              return_value={"category": "x", "fields": {}}),
            mock.patch.object(lx_sig, "build_record", return_value={}),
            mock.patch.object(lx_sig, "sync",
                              return_value={"action": "noop", "summary": {}}),
        )
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6]:
            result = stages.run(doc, ["layoutx"], out_root=out, log=lambda *_: None)
        return result, seen.get("fp")

    def test_stale_cache_cannot_hide_current_byline(self):
        rec = dict(_cached_record(DOC))
        rec["cluster_key"] = ["stale"] * 9
        self._write_cache([rec])
        out = self._workspace("ws_real", real=True)

        result, fp = self._run(DOC, out)
        self.assertTrue(result["ok"], result)
        uids = [u.get("uid") for u in fp["bylines"]]
        self.assertIn(FRESH_UID, uids, "工作台必须把当前页的 %s 传给 extract" % FRESH_UID)
        self.assertNotEqual(uids, CACHED_UIDS, "不得原样透传过期缓存 bylines")
        self.assertEqual((fp.get("title") or {}).get("uid"), TITLE_UID)

    def test_same_doc_in_two_workspaces_does_not_share_candidates(self):
        doc = "t04-shared"
        stale = {"doc": doc, "cluster_key": ["stale"] * 9,
                 "bylines": [{"uid": "stale"}], "features": {}}
        self._write_cache([stale])
        a = self._workspace("ws_a", doc=doc, page=["wsA1", "wsA2"])
        b = self._workspace("ws_b", doc=doc, page=["wsB1", "wsB2"])

        _, fp_a = self._run(doc, a)
        _, fp_b = self._run(doc, b)
        self.assertEqual([u.get("uid") for u in fp_a["bylines"]], ["wsA1", "wsA2"])
        self.assertEqual([u.get("uid") for u in fp_b["bylines"]], ["wsB1", "wsB2"])

    def test_no_cache_still_computes_from_current_pages(self):
        self._write_cache([])
        doc = "t04-nocache"
        out = self._workspace("ws_none", doc=doc, page=["n1"])

        with mock.patch.object(lxf, "fingerprint", wraps=lxf.fingerprint) as spy:
            result, fp = self._run(doc, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual([u.get("uid") for u in fp["bylines"]], ["n1"])

    def test_template_still_selected_by_actual_features(self):
        with open(os.path.join(PIPE, "layoutx", "templates", "C08.json"), encoding="utf-8") as fh:
            key = tuple(json.load(fh)["fingerprint_key"])
        tmpl = lx.template_for_fingerprint(key)
        self.assertIsNotNone(tmpl)
        self.assertEqual(tmpl["cluster_id"], "C08")

    def test_cli_honors_explicit_fingerprints(self):
        key = ["t04", "cli", "key", "plain", "normal", "none", "none", "noissn", "1col"]
        rec = dict(_cached_record(DOC), cluster_key=key)
        fp_file = os.path.join(self.root, "custom_fp.jsonl")
        with open(fp_file, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out = os.path.join(self.root, "cli_out")
        cmd = [sys.executable, "-B", "-X", "utf8",
               os.path.join(PIPE, "layoutx", "extract.py"),
               "--root", os.path.join(PIPE, "out"), "--out", out,
               "--fingerprints", fp_file, "--docs", DOC]
        proc = subprocess.run(cmd, cwd=PIPE, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(summary["written"], 1)
        with open(os.path.join(out, DOC, "metadata.json"), encoding="utf-8") as fh:
            meta = json.load(fh)
        self.assertEqual(meta["layout"]["fingerprint"], key)


if __name__ == "__main__":
    unittest.main(verbosity=2)
