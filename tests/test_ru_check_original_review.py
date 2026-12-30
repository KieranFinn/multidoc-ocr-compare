import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from layoutx.ru import original_review as review
import qc


class OriginalReview(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.article = SimpleNamespace(root=Path(self.temp.name), sha256="a" * 64, count=4)
        details = dict(
            version=1,
            doc="RU_sample",
            profile="media",
            flags={},
            absent={},
            sha256=self.article.sha256,
            page_count=4,
        )
        self.m = dict(
            doc="RU_sample",
            ru_extraction=details,
            abstract={"value": "Пример a b"},
            keywords=["два, слова", "ещё"],
        )
        self.a = dict(ru_extraction=dict(deepcopy(details), changes={}, evidence={}))
        self.packet = dict(version=1, doc=self.m["doc"], sha256=self.article.sha256, fields={})

    def item(self, field, warning="原刊与登记不同", pages=None):
        result = dict(value=review.signature(self.m, field), warning=warning, pages=pages or [2])
        self.packet["fields"][field] = result
        return result

    def adjust(self, field="abstract", value="Пример a ≠ b", warning=""):
        item = self.item(field, warning)
        item.update(input=item["value"], edits=[dict(old="a b", new="a ≠ b")], value=review._digest(value))
        return item

    def apply(self, protected=()):
        review.apply(self.article, self.m, self.a, protected=protected, record=self.packet)
        self.assertEqual(self.m["ru_extraction"]["flags"], self.a["ru_extraction"]["flags"])

    def test_checked_plain_and_italic_renderings_remain_bound_to_exact_list(self):
        self.m["references"] = [dict(raw="*History* (2020).", year="2020", doi="10.9000/x")]
        item = self.item("references", "第 2 页与登记不同")
        self.m["references"][0]["raw"] = "History (2020)."
        item.update(checked_rendering=review.signature(self.m, "references"), checked_count=1)
        self.apply()
        flags = self.m["ru_extraction"]["flags"]
        self.assertEqual(flags["registration_references"], item["warning"])
        self.assertEqual(self.m["references"][0]["raw"], "History (2020).")
        self.m["references"][0]["doi"] += "z"
        self.apply()
        self.assertIn("重新确认", flags["registration_references"])

    def test_no_alternate_signature_for_titles_or_protected_fields(self):
        self.m["title"] = {"value": "До"}
        self.m["references"] = [dict(raw="2021")]
        for k in ("title", "references"):
            item = self.item(k)
            item["checked_rendering"] = item["value"]
            item["checked_count"] = 1
            item["value"] = "b" * 64
        self.apply(protected={"references"})
        for k in ("title", "references"):
            self.assertIn("重新确认", self.m["ru_extraction"]["flags"]["registration_" + k])

    def test_record_read_back_without_changing_extracted_content(self):
        self.item("abstract", "PDF 第 2 页与登记有异")
        path = self.article.root / "metadata_audit.json"
        path.write_text(json.dumps({review.RECORD: self.packet}), encoding="utf-8")
        review.apply(self.article, self.m, self.a)
        self.assertEqual(self.m["abstract"]["value"], "Пример a b")
        self.assertEqual(self.a[review.RECORD], self.packet)
        self.assertIn("PDF 第 2 页与登记有异", qc.source_status(self.m)["source_warnings"])
        self.assertEqual(qc.source_status(self.m)["field_status"]["abstract"], "extracted")

    def test_exact_print_override_can_be_replayed(self):
        self.adjust()
        self.apply()
        self.assertEqual(self.m["abstract"]["value"], "Пример a ≠ b")
        self.assertFalse(self.m["ru_extraction"]["flags"])
        self.assertEqual(self.a["ru_extraction"]["changes"]["abstract"], "ru_checked_print")
        data = deepcopy([self.m, self.a])
        self.apply()
        self.assertEqual(data, [self.m, self.a])

    def test_no_unsafe_overwrite_and_no_outdated_explanation(self):
        self.adjust(warning="原来有差异")
        self.apply(protected={"abstract"})
        self.assertEqual(self.m["abstract"]["value"], "Пример a b")
        self.assertIn("重新确认", self.m["ru_extraction"]["flags"]["registration_abstract"])
        self.m["abstract"]["value"] = "Новая редакция"
        self.apply()
        self.assertEqual(self.m["abstract"]["value"], "Новая редакция")
        self.assertNotIn("原来有差异", self.m["ru_extraction"]["flags"].values())

    def test_missing_or_invalid_source_does_not_apply(self):
        self.adjust()
        for key, value in (("version", 2), ("doc", "wrong"), ("sha256", "b" * 64)):
            old = self.packet[key]
            self.packet[key] = value
            self.apply()
            self.assertNotIn(review.RECORD, self.a)
            self.packet[key] = old
        self.packet["fields"]["abstract"]["pages"] = [0, 5]
        self.apply()
        self.assertNotIn(review.RECORD, self.a)
        self.assertEqual(self.m["abstract"]["value"], "Пример a b")

    def test_unknown_or_missing_text_and_target_hash_fail_closed(self):
        item = self.adjust(value="Неверный результат")
        self.apply()
        self.assertIn("重新确认", self.m["ru_extraction"]["flags"]["registration_abstract"])
        item["edits"][0]["old"] = "missing"
        self.apply()
        self.assertEqual(self.m["abstract"]["value"], "Пример a b")

    def test_keyword_boundary_is_part_of_the_verified_value(self):
        item = self.item("keywords", "")
        item.update(
            input=item["value"],
            edits=[dict(old="два, слова", new="два\nслова")],
            value=review._digest(["два", "слова", "ещё"]),
        )
        self.apply()
        self.assertEqual(self.m["keywords"], ["два", "слова", "ещё"])
        self.assertFalse(self.m["ru_extraction"]["flags"])

    def test_preexisting_flags_and_labels_survive(self):
        for obj in (self.m, self.a):
            obj["ru_extraction"]["flags"]["imprint_issue"] = "原刊期号冲突"
        self.item("issue")
        self.item("journal_en")
        self.apply()
        flags = self.m["ru_extraction"]["flags"]
        self.assertEqual(flags["imprint_issue"], "原刊期号冲突")
        self.assertIn("registration_journal_en", flags)
        self.assertIn("registration_issue", flags)
