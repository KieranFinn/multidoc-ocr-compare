"""Offline regression tests for transport, staging and a bound batch refresh."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ner_lite
from localblocks.fieldgate import compact, review
from metapy.llmrep import rebuild_viewer
from odps import build_report as br, viewer_panel as vp, workbench_sync as sync


class ReviewTransportTests(unittest.TestCase):
    def test_only_field_review_requests_direct_output_and_records_usage(self):
        cfg = {"channels": [dict(label="primary", model="DeepSeek-V4.1-Flash",
                                 api_key="test-secret", endpoint="http://unit.invalid/chat")]}
        calls = []

        def fake(request, **kwargs):
            calls.append((json.loads(request.data), kwargs["timeout"]))
            return io.BytesIO(json.dumps({
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 101, "completion_tokens": 5, "total_tokens": 106,
                          "prompt_cache_hit_tokens": -1, "prompt_cache_miss_tokens": True,
                          "ignored": "private"},
            }).encode())

        with patch("urllib.request.urlopen", side_effect=fake), patch.object(ner_lite, "llm_slots"), \
                patch.object(ner_lite, "_LAST_CHANNEL", [None]):
            self.assertEqual(ner_lite.make_model(cfg)("entity"), "ok")
            value, status = review.handoff("audit", cfg=cfg, packed=True, direct=True)
            self.assertEqual(value, "ok")
            self.assertTrue(status["direct"])
            self.assertEqual(status["usage"], dict(prompt_tokens=101, completion_tokens=5, total_tokens=106))
            self.assertNotIn("secret", json.dumps(status))
            self.assertNotIn("private", json.dumps(status))
            cfg["channels"][0]["model"] = "other-chat"
            _, other = review.handoff("audit", cfg=cfg, direct=True)
            self.assertFalse(other["direct"])
        self.assertNotIn("thinking", calls[0][0])
        self.assertNotIn("thinking", calls[2][0])
        self.assertEqual(calls[0][0]["messages"][0]["content"], ner_lite.PROMPT_SYS)
        self.assertEqual(calls[0][0]["model"], calls[1][0]["model"])
        self.assertEqual(calls[1][0]["thinking"], {"type": "disabled"})
        self.assertEqual(calls[1][0]["messages"][0]["content"], review.PROMPT + compact.GUIDE)
        self.assertEqual((calls[0][1], calls[1][1]), (180, 360))


class StagingTests(unittest.TestCase):
    def test_viewer_uses_original_assets_without_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "out"
            folder = root / "42"
            folder.mkdir(parents=True)
            (folder / "merged.json").write_text('{"page_data": []}', encoding="utf-8")
            source = folder / vp.VIEWER_FILE
            source.write_text("original", encoding="utf-8")
            (folder / vp.DATA_FILE).write_bytes(b";")
            dest = Path(tmp) / "stage.html"
            meta, audit = {"doc": "42", "publish_id": "a"}, {"publish_id": "a"}
            with self.assertRaises(ValueError):
                rebuild_viewer("42", root, snapshot=(meta, {}), destination=dest)
            with self.assertRaises(ValueError):
                rebuild_viewer("42", root, snapshot=(meta, audit), destination=source)
            self.assertFalse(dest.exists())
            rebuild_viewer("42", root, snapshot=(meta, audit), destination=dest)
            self.assertEqual(source.read_text(encoding="utf-8"), "original")
            self.assertIn(vp.MARKUP_LF, dest.read_bytes())

    def test_reject_wrong_join_and_preserve_review_in_unchanged_cell(self):
        odps = {key: "" for key in br.ODPS_COMPARED}
        odps.update(a_title="단어", article_kci_id="ART1")
        meta = dict(doc="1", generated="2026-12-01 15:00", publish_id="a", title=dict(value="단어"))
        cell = ["same", "", [], "단어", "단어", None, {"sourceAudit": {"page": 1}}]
        original = ["w", "1", "ART1", "단어", "existing", "earlier", [cell], []]
        schema = {"fields": {"title": {}}, "states": br.STATES}
        new = sync.refreshed_record(schema, original, odps, meta)
        self.assertEqual(new[6][0][6], cell[6])
        self.assertEqual(new[5], meta["generated"])
        self.assertEqual(original[5], "earlier")
        self.assertEqual(new[:3], original[:3])
        with self.assertRaises(ValueError):
            sync.refreshed_record(schema, original, dict(odps, article_kci_id="ART2"), meta)
        with self.assertRaises(ValueError):
            sync.refreshed_record(schema, original, odps, dict(meta, doc="2"))



class ComparisonDisplayTests(unittest.TestCase):
    def test_cleared_difference_is_separate_from_a_new_one(self):
        from odps.field_review import counts, transitions

        fields = [key for key, *_ in br.FIELDS]
        cells = [["same", "", [], "", "", None] for _ in fields]
        cells[fields.index("authors")] = ["diff", "list", [], "첫째", "둘째", None]
        before = ["w", "doc", "ART1", "", "id", "old", cells, []]
        after = before[:6] + [list(cells), []]
        after[6][fields.index("authors")] = ["same", "", [], "둘째", "둘째", None]
        after[6][fields.index("keywords_en")] = ["layout", "", [], "Topic", "", None]
        log = {
            "AUTHOR": {"status": "repaired", "changed": True},
            "KEYWORD_EN": {"status": "repaired", "changed": True},
            "AFFILIATION": {"status": "repaired", "changed": True, "bindings": 2},
            "ABSTRACT": {"status": "defer", "changed": False},
            "TITLE": {"status": "not_triggered", "changed": False},
        }
        result = transitions(before, after, log)
        self.assertEqual(result["authors"]["previous"], "첫째")
        self.assertEqual(result["keywords_en"]["previous"], "")
        self.assertEqual(result["affiliations"]["bindings"], 2)
        self.assertNotIn("previous", result["affiliations"])
        self.assertNotIn("title", result)
        self.assertEqual(counts(result), dict(requested=4, applied=3, resolved=1, added=1, displayChanged=2))
        with self.assertRaises(ValueError):
            transitions(before, ["w", "other", *after[2:]], log)

    def test_plain_report_can_embed_review_controls_once(self):
        from odps.field_review import add_controls

        original = Path(br.__file__).with_name("report.html").read_text(encoding="utf-8")
        html = add_controls(original)
        self.assertEqual(html.count('function reviewMatches(entry, filter)'), 1)
        self.assertEqual(html, add_controls(html))
        self.assertEqual(html.count("<!-- KCI_DATA -->"), 1)
        self.assertIn('data.fieldReview ? reviewFilters : []', html)
        with self.assertRaises(ValueError):
            add_controls("<body></body>")



class ViewerCostTests(unittest.TestCase):
    def test_oversized_table_takes_the_existing_preview_path_before_alignment(self):
        import viewer

        with patch("difflib.SequenceMatcher", side_effect=AssertionError("oversized diff")):
            self.assertIsNone(viewer._char_diff("abc" * 2200, "text"))
            self.assertIsNone(viewer._char_diff("text", "<td>" * 1300))
        short = viewer._char_diff("KCI1", "KCI2")
        self.assertIn('class="df del"', short)
        self.assertIn('class="df add"', short)
