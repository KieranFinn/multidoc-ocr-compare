"""Russian archive QC and parser signals use different questions about each field."""

import contextlib
import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import archive
import qc
from layoutx import adaptation_signals as signals


def article(doc):
    return {
        "doc": doc,
        "metadata_engine": "layoutx",
        "title": {"value": "Исследование микроэкономики"},
        "abstract": {"value": "Обзор последних работ"},
        "keywords": ["экономика"],
        "authors": [{"name": "И.А. Мирова"}],
        "affiliations": ["Институт экономики"],
        "journal": "Журнал экономических исследований",
        "year": 2025,
        "volume": 21,
        "issue": 3,
        "pages": "15–30",
        "references": [{"raw": "А. Николаев. Экономика. Москва, 2024."}],
        "footnote_refs": [{"raw": "Пояснения к статье"}],
        "ru_extraction": {
            "version": 1,
            "doc": doc,
            "profile": "hse",
            "sha256": hashlib.sha256(b"paper").hexdigest(),
            "page_count": 1,
        },
    }


def omit(meta, key="volume"):
    meta[key] = None
    meta["ru_extraction"].setdefault("absent", {})[key] = {
        "pages": [1],
        "rule": "ru_numbered_only",
        "reason": "署名页只有期号。",
    }


class RussianArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.arch = self.root / "archive"
        self.out = self.root / "out"
        self.uploads = self.root / "uploads"
        self.uploads.mkdir()
        self.args = {"arch_root": str(self.arch), "out_root": str(self.out), "up_root": str(self.uploads)}

    def publish(self, meta, *, legacy=False):
        doc = meta["doc"]
        folder = self.arch / doc / "out" if legacy else self.out / doc
        (folder / "unified").mkdir(parents=True)
        (folder / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
        blocks = [{"type": "Text", "main_text": "Данные по отрасли. " * 80}]
        (folder / "unified" / "page_0.json").write_text(json.dumps({"unified": blocks}), encoding="utf-8")
        if legacy:
            self.index(doc, language="俄语", qc_level="", qc_issues=[], has_out=True)
        else:
            (self.uploads / (doc + ".pdf")).write_bytes(b"paper")
        self.addCleanup(qc.clear_cache, doc)

    def index(self, doc, **fields):
        index = archive.load_index(self.arch)
        index["items"][doc] = {"doc": doc, **fields}
        archive.save_index(index, self.arch)

    def test_cli_note_sets_bad_before_move_and_in_both_exports(self):
        doc = "RU_Marked"
        self.publish(article(doc))
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            archive._cli(["--add", "--note", "复核人名", doc], **self.args)
            archive._cli(["--list"], **self.args)
            for suffix in ("md", "csv"):
                path = self.root / ("archive." + suffix)
                archive._cli(["--export", str(path)], **self.args)
                rendered = path.read_text(encoding="utf-8-sig")
                self.assertIn("有标注待核对", rendered)
                self.assertIn("复核人名", rendered)
        self.assertIn("未通过", stream.getvalue())
        saved = archive.load_index(self.arch)["items"][doc]
        self.assertEqual(saved["qc_level"], "bad")
        self.assertEqual(saved["note"], "复核人名")
        self.assertTrue(saved["has_manual_note"])
        exported = next(csv.DictReader(io.StringIO(archive.export_csv([saved]))))
        self.assertEqual(exported["缺项"], "")

    def test_mixed_active_records_keep_source_and_manual_notes_separate(self):
        missing = article("RU_Absent")
        omit(missing)
        warning = article("RU_Warning")
        warning["ru_extraction"]["flags"] = {"imprint_year": "年份不一致"}
        clean = article("RU_Clean")
        for meta in (missing, warning, clean):
            self.publish(meta)
        archive.archive_docs(
            [missing["doc"], warning["doc"], clean["doc"]],
            reason="已存档",
            meta_note={"RU_Absent": "请复核卷期"},
            **self.args,
        )
        indexed = {it["doc"]: it for it in archive.list_items(self.arch)}
        absent = indexed["RU_Absent"]
        self.assertEqual(["卷"], absent["qc_issues"])
        self.assertIn("原文未列卷", archive.display_note(absent))
        self.assertEqual("请复核卷期", absent["note"])
        self.assertEqual("bad", indexed["RU_Warning"]["qc_level"])
        self.assertIn("年份不一致", archive.display_note(indexed["RU_Warning"]))
        self.assertEqual("通过", archive.quality_label(indexed["RU_Clean"]))

    def test_legacy_index_reads_omissions_and_warnings_without_rewriting(self):
        doc = "RU_Old"
        meta = article(doc)
        omit(meta)
        self.publish(meta, legacy=True)
        path = self.arch / "index.json"
        before = path.read_bytes()
        self.assertEqual(["卷"], archive.item_of(doc, self.arch)["qc_issues"])
        self.assertEqual("bad", archive.list_items(self.arch)[0]["qc_level"])
        self.assertIn("原文未列卷", archive.export_markdown(archive.list_items(self.arch)))
        self.assertEqual(before, path.read_bytes())
        self.assertEqual([], archive.load_index(self.arch)["items"][doc]["qc_issues"])

    def test_legacy_manual_and_catalog_notes_refresh_on_change(self):
        doc = "RU_OldClean"
        self.publish(article(doc), legacy=True)

        def quality():
            return archive.quality_label(archive.item_of(doc, self.arch))

        self.assertEqual("通过", quality())
        notes = self.root / "gui_notes.json"
        notes.write_text(json.dumps({doc: "核验"}), encoding="utf-8")
        self.assertIn("有标注", quality())
        notes.write_text("{}", encoding="utf-8")
        self.assertEqual("通过", quality())
        (self.root / "manifest.csv").write_text("文件名,年份\nRU_OldClean.pdf,2023\n", encoding="utf-8")
        self.assertIn("有标注", quality())
        self.assertIn("2023", archive.display_note(archive.item_of(doc, self.arch)))

    def test_legacy_note_pdf_only_and_other_languages(self):
        self.index("RU_OnlyNote", note="请复核", qc_issues=[])
        note = archive.item_of("RU_OnlyNote", self.arch)
        self.assertEqual("bad", note["qc_level"])
        self.assertIn("请复核", archive.export_csv([note]))
        (self.uploads / "RU_Pdf.pdf").write_bytes(b"paper")
        archive.archive_docs(["RU_Pdf"], **self.args)
        self.assertEqual("bad", archive.item_of("RU_Pdf", self.arch)["qc_level"])
        self.index("Korean", language="韩文", note="人工记录", qc_issues=[])
        other = archive.item_of("Korean", self.arch)
        self.assertEqual("通过", archive.quality_label(other))
        self.assertNotIn("质检", archive.export_markdown([other]))
        self.assertEqual("缺 卷", archive.quality_label(dict(other, qc_issues=["卷"])))


class RussianSignalTests(unittest.TestCase):
    def test_omission_is_not_a_regression_or_a_missing_signal(self):
        meta = article("RU_Omission")
        omit(meta, "title")
        omit(meta, "authors")
        omit(meta, "keywords")
        meta["abstain"] = True
        verdict = {
            "fields": {
                "title": {"assessment": "new_worse", "same": False},
                "authors": {"assessment": "different_unresolved", "same": False},
            }
        }
        fp = {"cluster_key": ["x"] * 7}
        record = signals.build_record(
            meta["doc"],
            fp,
            {"title": "old"},
            meta,
            verdict,
            "unused",
            qc_issues=["标题", "作者", "关键词", "有标注待核对"],
        )
        self.assertIsNone(record)

    def test_unknown_labels_are_not_used_as_field_keys(self):
        meta = article("RU_Flags")
        self.assertIsNone(
            signals.build_record(
                meta["doc"], {}, None, meta, {}, "unused", qc_issues=["有标注待核对", "人工备注"]
            )
        )
        with mock.patch.object(signals.profile, "compute_profile", return_value={}):
            record = signals.build_record(
                meta["doc"],
                {},
                None,
                meta,
                {},
                "unused",
                qc_issues=["卷", "出版年", "页码", "正文", "有标注待核对"],
                field_status={"volume": "not_printed", "year": "missing", "pages": "review"},
            )
        self.assertCountEqual(
            [(s["field"], s["kind"]) for s in record["signals"]],
            [("year", "missing_required"), ("pages", "review_required"), ("body", "missing_required")],
        )

    def test_batch_removes_obsolete_missing_signal_when_source_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            meta = article("RU_Review")
            doc = meta["doc"]
            folder = out / doc
            folder.mkdir(parents=True)
            f = folder / "metadata.json"
            meta["volume"] = None
            f.write_text(json.dumps(meta), encoding="utf-8")
            with (
                mock.patch.object(signals.profile, "compute_profile", return_value={}),
                mock.patch.object(qc, "_body_stats", return_value=(True, "俄语")),
            ):
                first = signals.review_batch(out, [doc])
                self.assertEqual(1, first["upserts"])
                omit(meta)
                f.write_text(json.dumps(meta), encoding="utf-8")
                self.assertEqual("bad", qc.qc_of(doc, str(out))["level"])
                second = signals.review_batch(out, [doc])
                self.assertEqual(1, second["removed"])
                self.assertEqual([], signals._load(second["path"])["records"])
                meta["volume"] = 21
                f.write_text(json.dumps(meta), encoding="utf-8")
                (Path(tmp) / "gui_notes.json").write_text(json.dumps({doc: "核对"}), encoding="utf-8")
                self.assertEqual("bad", qc.qc_of(doc, str(out))["level"])
                final = signals.review_batch(out, [doc])
                self.assertFalse(final["errors"])
                self.assertFalse(final["upserts"])


if __name__ == "__main__":
    unittest.main()
