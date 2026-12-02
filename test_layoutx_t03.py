# -*- coding: utf-8 -*-
"""T03 回归：layoutx 阶段依赖声明必须与 extended._link_inputs 一致（unified + merged）。

全部临时目录建在项目外的 C:\\Users\\Administrator\\AppData\\Local\\Temp\\kci_t03，
不触碰 out/ 里的任何原始产物与对照产物。
"""
import pathlib
import tempfile
import unittest
from unittest import mock

import stages

TMP_ROOT = pathlib.Path(r"C:\Users\Administrator\AppData\Local\Temp\kci_t03")
DOC = "paper"
LAYOUTX = stages.LAYOUTX_ID


class LayoutxDependencyTest(unittest.TestCase):
    def setUp(self):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix="t03_", dir=str(TMP_ROOT))
        self.root = pathlib.Path(self.tmp.name)
        self.out_root = self.root / "out"
        self.doc_dir = self.out_root / DOC
        self.doc_dir.mkdir(parents=True)
        self.spy = mock.Mock(return_value="spy-ok")

    def tearDown(self):
        self.tmp.cleanup()

    def _make(self, name):
        d = self.doc_dir / name
        d.mkdir(exist_ok=True)
        (d / "page_0.json").write_text("{}", encoding="utf-8")

    def _plan(self):
        return stages.plan([LAYOUTX], DOC, out_root=str(self.out_root))

    def _run(self):
        with mock.patch.dict(stages.RUNNERS, {LAYOUTX: self.spy}):
            return stages.run(DOC, [LAYOUTX], out_root=str(self.out_root),
                              log=lambda *_: None)

    def test_missing_merged_is_rejected_by_plan_and_run_before_runner(self):
        self._make("unified")
        self.assertTrue(stages.ARTIFACTS["unified"](str(self.doc_dir)))
        self.assertFalse(stages.ARTIFACTS["merged"](str(self.doc_dir)))

        ok, errs = self._plan()
        self.assertEqual(ok, [])
        self.assertEqual(len(errs), 1)
        self.assertIn(LAYOUTX, errs[0])
        self.assertIn("合并产物 merged/", errs[0])
        self.assertFalse(stages.availability(DOC, str(self.out_root))[LAYOUTX][0])

        result = self._run()
        self.assertFalse(result["ok"])
        self.assertIn("合并产物 merged/", result["error"])
        self.assertIn("合并产物 merged/", result["results"][LAYOUTX]["msg"])
        self.assertEqual(self.spy.call_count, 0)

    def test_missing_unified_is_rejected_by_plan_and_run_before_runner(self):
        self._make("merged")
        self.assertFalse(stages.ARTIFACTS["unified"](str(self.doc_dir)))
        self.assertTrue(stages.ARTIFACTS["merged"](str(self.doc_dir)))

        ok, errs = self._plan()
        self.assertEqual(ok, [])
        self.assertEqual(len(errs), 1)
        self.assertIn("归一化层 unified/", errs[0])

        result = self._run()
        self.assertFalse(result["ok"])
        self.assertIn("归一化层 unified/", result["error"])
        self.assertEqual(self.spy.call_count, 0)

    def test_both_artifacts_are_planned_and_executed(self):
        self._make("unified")
        self._make("merged")

        self.assertEqual(self._plan(), ([LAYOUTX], []))
        self.assertTrue(stages.availability(DOC, str(self.out_root))[LAYOUTX][0])

        result = self._run()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(self.spy.call_count, 1)

    def test_declaration_and_default_chain(self):
        self.assertEqual(stages.BY_ID[LAYOUTX][4], ("unified", "merged"))
        self.assertNotIn(LAYOUTX, stages.ORDER)
        self.assertNotIn(LAYOUTX, stages.DEFAULT_IDS)
        self.assertNotIn(LAYOUTX, stages.LEAN_IDS)
        self.assertNotIn(LAYOUTX, stages.META_IDS)
        self.assertNotIn(LAYOUTX, stages.PRESETS[0][1])


if __name__ == "__main__":
    unittest.main()
