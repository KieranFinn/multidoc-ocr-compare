# -*- coding: utf-8 -*-
import contextlib
import csv
import io
import json
import os
import tempfile
import unittest

import corpus_health


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _good_meta():
    return {
        "title": {"value": "제목", "confidence": {"level": "high"}},
        "keywords": ["키워드"],
        "abstract": {"value": "초록"},
        "authors": ["저자"],
        "affiliations": ["기관"],
        "journal": "저널",
        "year": "2025",
        "volume": "1",
        "issue": "2",
        "pages": "1-10",
        "references": [{"raw": "참고문헌"}],
        "citation_spans": ["인용"],
    }


class CorpusHealthTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self._tmp.name, "out")
        os.makedirs(self.out)

        # 健康文档
        d = os.path.join(self.out, "doc_ok")
        _write(os.path.join(d, "metadata.json"), json.dumps(_good_meta(), ensure_ascii=False))
        _write(os.path.join(d, "viewer_compare.html"), "<html>ok</html>")
        _write(os.path.join(d, "pages", "page_0.jpg"), "jpg")
        _write(os.path.join(d, "merged", "page_0.json"), "{}")
        _write(os.path.join(d, "unified", "page_0.json"),
               json.dumps({"unified": [{"type": "Text", "main_text": "가" * 600}]},
                          ensure_ascii=False))

        # 缺字段 + 替换字符 + 缺查看器 + 页数不一致
        bad = _good_meta()
        bad["title"] = ""
        bad["abstract"] = ""
        bad["keywords"] = []
        bad["journal"] = "저널\ufffd"
        d = os.path.join(self.out, "doc_bad")
        _write(os.path.join(d, "metadata.json"), json.dumps(bad, ensure_ascii=False))
        _write(os.path.join(d, "pages", "page_0.jpg"), "jpg")
        _write(os.path.join(d, "merged", "page_0.json"), "{}")
        _write(os.path.join(d, "merged", "page_1.json"), "{}")

        # metadata.json 损坏
        d = os.path.join(self.out, "doc_broken")
        _write(os.path.join(d, "metadata.json"), "{not json")

        # 非文档目录应忽略
        _write(os.path.join(self.out, "_layoutx", "doc_ok", "metadata.json"), "{}")

    def tearDown(self):
        self._tmp.cleanup()

    def test_audit_corpus_levels_and_summary(self):
        report = corpus_health.audit_corpus(self.out)
        self.assertEqual(report["total"], 3)
        rows = {row["doc"]: row for row in report["docs"]}
        self.assertEqual(rows["doc_ok"]["level"], "ok")
        self.assertEqual(rows["doc_ok"]["issues"], [])
        self.assertEqual(rows["doc_ok"]["flags"], [])
        self.assertTrue(rows["doc_ok"]["viewer"])

        bad = rows["doc_bad"]
        self.assertEqual(bad["level"], "bad")
        self.assertTrue(any("标题" in x for x in bad["issues"]))
        self.assertTrue(any("摘要" in x for x in bad["issues"]))
        self.assertIn("查看器缺失", bad["flags"])
        self.assertIn("页图1/合并页2", bad["flags"])
        self.assertIn("替换字符×1", bad["flags"])
        self.assertEqual(bad["fffd"], 1)

        broken = rows["doc_broken"]
        self.assertEqual(broken["level"], "bad")
        self.assertTrue(any("解析失败" in x for x in broken["issues"]))
        self.assertIn("查看器缺失", broken["flags"])

        s = report["summary"]
        self.assertEqual((s["ok"], s["warn"], s["bad"]), (1, 0, 2))
        self.assertEqual(s["with_fffd"], 1)
        self.assertEqual(s["missing_viewer"], 2)
        self.assertEqual(s["page_mismatch"], 1)

    def test_write_outputs_and_cli_exit_code(self):
        base = self._tmp.name
        for extra, code in (([], 0), (["--fail-on-bad"], 1)):
            html_path = os.path.join(base, "report.html")
            csv_path = os.path.join(base, "summary.csv")
            json_path = os.path.join(base, "report.json")
            argv = ["--out", self.out, "--html", html_path, "--csv", csv_path,
                    "--json", json_path] + extra
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = corpus_health.main(argv)
            self.assertEqual(rc, code)
            self.assertIn("docs=3", buf.getvalue())
            with io.open(html_path, encoding="utf-8") as fh:
                page = fh.read()
            self.assertIn("doc_ok", page)
            self.assertIn("全库产物健康巡检", page)
            self.assertIn("查看器缺失", page)
            with io.open(json_path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["total"], 3)
            with io.open(csv_path, encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 3)
            by_doc = {row["文档"]: row for row in rows}
            self.assertEqual(by_doc["doc_bad"]["替换字符"], "1")
            self.assertEqual(by_doc["doc_ok"]["级别"], "ok")


if __name__ == "__main__":
    unittest.main()
