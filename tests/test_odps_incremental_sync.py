import base64
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from odps import build_report as br, viewer_panel, workbench_sync as sync


class IncrementalOdpsTests(unittest.TestCase):
    def _enter(self, manager):
        """兼容 3.10：TestCase.enterContext 自 3.11 才有，CI 同时跑 3.10。"""
        value = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return value

    def setUp(self):
        tmp = self._enter(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        self.out = self.root / "out"
        self.report = self.root / "韩语对照.html"
        self.config = self.root / "config.json"
        self.workbook = self.root / "odps.xlsx"
        self.workbook.touch()
        self.odps_row = {key: "" for key in ("j_title", "authors_raw", "a_keywords", "a_page_range",
                                           "a_first_page", "a_last_page", "references_raw")}
        self.odps_row["a_title"] = "한국어 제목!"
        self.schema = {key: {} for key, *_ in br.FIELDS}
        for key, label, *_ in br.FIELDS:
            self.schema[key]["label"] = label

        records = []
        for doc, art in (("1", "ART1"), ("2", "ART2")):
            folder = self.out / doc
            folder.mkdir(parents=True)
            meta = {key: None for key in br.LOCAL_COMPARED}
            meta.update(doc=doc, publish_id=f"published-{doc}", generated="2026-12-09 08:30",
                        title={"value": "한국어 제목！"})
            (folder / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
            (folder / viewer_panel.VIEWER_FILE).write_bytes(b"<body>viewer</body>")
            cells = [["empty", "", [], "", "", None] for _ in self.schema]
            cells[0] = ["diff", "text", [], "이전 제목", self.odps_row["a_title"], None,
                        {"sourceAudit": {"page": 1}}]
            records.append(["1124", doc, art, "이전 제목", "fixture", "2026-12-08 08:30", cells, []])

        states = {key: value for key, value in br.STATES.items() if key != "format"}
        payload = dict(records=records, fields=self.schema, shapes=br.SHAPES, states=states)
        packed = base64.b64encode(gzip.compress(json.dumps(payload).encode("utf-8"))).decode("ascii")
        self.report.write_text(f'{sync.PAYLOAD}{packed}</script>\n<script>\n{sync.START}\n</script>', encoding="utf-8")
        self.bind()
        self.index = self._enter(patch.object(br, "load_odps", return_value=(
            {"ART1": self.odps_row, "ART2": self.odps_row},
            {"1124": {"1": {"ART1"}, "2": {"ART2"}}}, {"1124": {"ART1", "ART2"}})))

    def bind(self):
        sync.bind_report(self.report, self.workbook, {"1124": self.root}, config_path=self.config)

    def refresh(self, doc):
        return sync.refresh_document(doc, self.out, config_path=self.config)

    def updates(self):
        return sync._read_updates(sync._asset_paths(self.report)[1])

    def test_updates_same_field_in_report_and_popup_and_keeps_evidence(self):
        html_before = self.report.read_bytes()
        meta_before = (self.out / "1/metadata.json").read_bytes()
        self.bind()
        self.assertTrue(self.refresh("1"))
        self.assertTrue(self.refresh("1"))
        changes = self.updates()
        self.assertEqual(set(changes), {"1124/1"})
        title = dict(changes["1124/1"]["cells"])[0]
        self.assertEqual(title[:2], ["same", ""])
        self.assertEqual(title[6]["priorSourceReview"]["audit"], {"page": 1})
        popup = (self.out / "1" / viewer_panel.DATA_FILE).read_text(encoding="utf-8")
        popup_data = json.loads(popup.split("=", 1)[1].strip().removesuffix(";"))
        self.assertEqual(popup_data["fields"], [])
        self.assertEqual(popup_data["snapshot"], changes["1124/1"]["snapshot"])
        self.assertIn(viewer_panel.MARKUP_LF, (self.out / "1" / viewer_panel.VIEWER_FILE).read_bytes())
        self.assertFalse((self.out / "2" / viewer_panel.DATA_FILE).exists())
        self.assertEqual(self.report.read_bytes(), html_before)
        self.assertEqual((self.out / "1/metadata.json").read_bytes(), meta_before)
        self.index.assert_called_once()

    def test_two_publications_do_not_overwrite_each_other(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(self.refresh, ("1", "2"))), [True, True])
        self.assertEqual(set(self.updates()), {"1124/1", "1124/2"})
        self.index.assert_called_once()

    def test_retry_after_update_file_failure(self):
        with patch.object(sync, "_write_updates", side_effect=OSError("locked")):
            with self.assertRaisesRegex(OSError, "locked"):
                self.refresh("1")
        self.assertEqual(self.updates(), {})
        self.assertTrue(self.refresh("1"))
        self.assertEqual(set(self.updates()), {"1124/1"})

    def test_viewer_only_and_failed_metadata_do_not_trigger_sync(self):
        import gui

        logs = []
        runner = gui.Runner(logs.append, parallel=1, out_root=str(self.out),
                            history_fp=str(self.root / "history.jsonl"))
        with patch.object(sync, "refresh_document", return_value=True) as refresh:
            for stage, ok in (("viewer", True), (gui.stages.ACTIVE_METADATA_ID, False),
                              (gui.stages.ACTIVE_METADATA_ID, True)):
                result = {"ok": ok, "results": {stage: {"ok": ok}}}
                with patch.object(gui.stages, "run_one_child", return_value=result):
                    runner._run_one("1", None, [stage], (), "测试")
            refresh.assert_called_once_with("1", str(self.out))
        self.assertIn("ODPS 报告与弹窗已同步", logs[-1])
