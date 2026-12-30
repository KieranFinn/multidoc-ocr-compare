"""Keep linked Russian bibliography, notes and citations in sync."""

import unittest
from contextlib import ExitStack
from copy import deepcopy
from unittest.mock import patch

from layoutx import ru
from layoutx.ru import list_evidence
from layoutx.ru.source import Article


class ProtectedReferenceTests(unittest.TestCase):
    def test_bibliography_group_keeps_all_positional_targets(self):
        for protected in ("references", "footnote_refs", "citation_spans"):
            for present in (True, False):
                with self.subTest(protected=protected, present=present):
                    meta = {
                        "doc": "sample",
                        "references": [{"page": 1, "uid": "ref"}],
                        "footnote_refs": [{"page": 1, "uid": "note"}],
                        "citation_spans": [{"linked_refs": [{"index": 0, "uid": "ref"}]}],
                    }
                    if not present:
                        del meta[protected]
                    original = deepcopy(meta)
                    a = Article({"sha256": "test", "pages": [{"w": 600, "h": 800, "lines": []}]}, ".")
                    a.profile = "foresight"
                    with ExitStack() as stack:
                        for module in (
                            "imprint",
                            "headings",
                            "people",
                            "affiliations",
                            "terms",
                            "summaries",
                            "byline_recheck",
                        ):
                            stack.enter_context(patch("layoutx.ru." + module + ".apply", return_value=True))
                        parser = stack.enter_context(patch("layoutx.ru.bibliography.apply"))
                        self.assertTrue(ru.extract(a, meta, {}, protected=[protected]))
                        parser.assert_not_called()
                    meta.pop("ru_extraction")
                    self.assertEqual(meta, original)

    def test_audit_recounts_changed_lists_and_retains_previous_review(self):
        for rule in ("ru_bibliography_footer", "ru_hanging_repetition", "ru_world_reference_boundary"):
            with self.subTest(rule=rule):
                m = {
                    "references": [{"uid": "ref", "page": 2, "raw": "Book"}],
                    "citation_spans": [{"page": 1, "linked_refs": [{"index": 0, "uid": "ref"}]}],
                    "footnote_refs": [{"uid": "note", "page": 1, "num": "1", "raw": "Note"}],
                }
                changes = dict.fromkeys(m, rule)
                if rule == "ru_world_reference_boundary":
                    changes.update(footnote_refs="ru_printed_footnote", citation_spans="ru_printed_citation")
                audit = {"cspan": {"entry_count": 0}, "ref_validation": {"entry_count": 2}}
                list_evidence.synchronize_supplements(m, audit, changes)
                self.assertEqual(audit["cspan"]["entry_count"], 1)
                self.assertEqual(audit["cspan"]["linked_count"], 1)
                self.assertEqual(audit["ref_validation"]["entry_count"], 1)
                self.assertEqual(m["footnote_ref_validation"]["entry_count"], 1)
                self.assertEqual(audit["pre_ru"]["cspan"]["entry_count"], 0)
                self.assertEqual(audit["pre_ru"]["ref_validation"]["entry_count"], 2)
