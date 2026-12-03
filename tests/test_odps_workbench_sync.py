# -*- coding: utf-8 -*-
"""报表读取入口必须绑定当前工作台元数据，而不是滞后的 layoutx 镜像。"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

PIPE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(PIPE / "odps"))

import build_report as br  # noqa: E402


class WorkbenchMetadataSyncTest(unittest.TestCase):
    def test_report_reads_workbench_out_directory(self):
        with tempfile.TemporaryDirectory(prefix="odps_sync_") as tmp:
            root = Path(tmp)
            workbench = root / "out"
            mirror = root / "out_layout"
            for base in (workbench, mirror):
                (base / "13564000").mkdir(parents=True)
            (workbench / "13564000" / "metadata.json").write_text("{}", encoding="utf-8")
            (mirror / "13564000" / "metadata.json").write_text("{}", encoding="utf-8")
            self.assertEqual(br.local_metadata_root(root), workbench)
            found = {p.parent.name for p in br.local_metadata_root(root).glob("*/metadata.json")}
            self.assertEqual(found, {"13564000"})

    def test_mirror_is_not_used_as_report_source(self):
        source = (PIPE / "odps" / "build_report.py").read_text(encoding="utf-8")
        self.assertNotIn("layout_mirror", source)
        self.assertIn("local_metadata_root(root)", source)


if __name__ == "__main__":
    unittest.main()
