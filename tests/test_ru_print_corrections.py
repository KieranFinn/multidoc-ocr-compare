"""Regression tests for the source-bound Russian recheck."""

from copy import deepcopy
from types import SimpleNamespace
import unittest

from layoutx.ru import original_review as review
from layoutx.ru.print_corrections import fingerprint


class TestPrintCorrections(unittest.TestCase):
    def setUp(self):
        self.article = SimpleNamespace(sha256="a" * 64, count=4)
        self.article.rows = lambda p: [SimpleNamespace(text="Том 1, №3" if p == 2 else "Том 1, №2")]
        self.article.location = lambda lines: dict(uid="u1_5", page=2, box=[1, 2, 3, 4])
        self.meta = {
            "doc": "RU_doc",
            "ru_extraction": dict(sha256=self.article.sha256, doc="RU_doc", flags={}),
            "affiliations": ["профессор Университета"],
            "authors": [
                {"name": "А.", "affiliation": "профессор Университета"},
                {"name": "Б.", "affiliation": None},
            ],
            "issue": {"value": 2, "page": 1},
            "references": [
                dict(raw="A (2019) T http://e/ab", year="2020", title="T http://e/ab", uid="a", page=3),
                dict(raw="A (2020) U", year="2020", title="U", uid="b", page=3),
            ],
            "citation_spans": [
                dict(
                    page=1,
                    citation_text="(A, 2020)",
                    sentence="Пример (A, 2020).",
                    linked_refs=[dict(index=0, num=None, uid="a")],
                )
            ],
        }
        self.audit = {"ru_extraction": dict(flags={}, evidence={}, changes={})}
        self.packet = dict(version=1, doc="RU_doc", sha256=self.article.sha256, fields={})

    def put(self, k, expected, **extra):
        stamp = review.signature(expected, k)
        case = dict(before=fingerprint(self.meta, k), after=fingerprint(expected, k), output=stamp, **extra)
        self.packet["fields"][k] = dict(value=stamp, recheck=[case], warning="原刊有异", pages=[1, 2, 3])
        return case

    def apply(self, protected=()):
        review.apply(self.article, self.meta, self.audit, record=self.packet, protected=protected)
        self.assertEqual(self.meta["ru_extraction"]["flags"], self.audit["ru_extraction"]["flags"])

    def package(self):
        m = deepcopy(self.meta)
        m["references"][0].update(raw="A (2019) T http://e/a-b", year="2019", title="T")
        old, new = (dict(index=n, num=None, uid=uid) for n, uid in enumerate("ab"))
        span = m["citation_spans"][0]
        span["linked_refs"][0] = new
        cols = ("raw", "title", "year")
        fields = [{k: x["references"][0][k] for k in cols} for x in (self.meta, m)]
        link = dict(
            span_idx=0,
            link_idx=0,
            old=old,
            new=new,
            **{k: span[k] for k in ("page", "sentence", "citation_text")},
        )
        return self.put(
            "references",
            m,
            items=[dict(index=0, old=fields[0], new=fields[1])],
            links=[link],
            links_before=review._digest(self.meta["citation_spans"]),
            links_after=review._digest(m["citation_spans"]),
        )

    def test_exact_reference_and_link_replay_is_idempotent(self):
        self.package()
        self.apply()
        self.assertEqual(self.meta["references"][0]["title"], "T")
        self.assertEqual(self.meta["references"][0]["year"], "2019")
        self.assertEqual(self.meta["citation_spans"][0]["linked_refs"][0]["uid"], "b")
        before = deepcopy([self.meta, self.audit])
        self.apply()
        self.assertEqual(before, [self.meta, self.audit])

    def test_changed_subfields_not_overwritten(self):
        self.package()
        self.meta["references"][0]["title"] = "checked title"
        self.apply()
        self.assertEqual(self.meta["references"][0]["title"], "checked title")
        self.assertEqual(self.meta["references"][0]["year"], "2020")
        self.assertIn("重新确认", self.meta["ru_extraction"]["flags"]["registration_references"])

    def test_protection_covers_the_whole_linked_group(self):
        self.package()
        v = deepcopy(self.meta)
        for field in ("references", "citation_spans", "footnote_refs"):
            self.apply([field])
            self.assertEqual(self.meta["references"], v["references"])
            self.assertEqual(self.meta["citation_spans"], v["citation_spans"])

    def test_bad_link_target_rejects_the_complete_field(self):
        case = self.package()
        case["links"][0]["new"]["uid"] = "other"
        self.apply()
        self.assertEqual(self.meta["references"][0]["year"], "2020")
        self.assertEqual(self.meta["citation_spans"][0]["linked_refs"][0]["uid"], "a")

    def test_changed_citation_text_is_protected(self):
        self.package()
        self.meta["citation_spans"][0]["sentence"] = "Другая цитата."
        self.apply()
        self.assertEqual(self.meta["references"][0]["year"], "2020")

    def test_cannot_replace_address_or_words(self):
        trial = deepcopy(self.meta)
        trial["references"][0]["raw"] = "A (2019) T http://other"
        self.put(
            "references",
            trial,
            items=[
                dict(
                    index=0,
                    old={"raw": self.meta["references"][0]["raw"]},
                    new={"raw": trial["references"][0]["raw"]},
                )
            ],
        )
        self.apply()
        self.assertIn("http://e/", self.meta["references"][0]["raw"])

    def test_bound_pages_and_existing_author_names(self):
        trial = deepcopy(self.meta)
        trial["authors"][0]["affiliation"] = "Университета"
        trial["affiliations"] = ["Университета"]
        self.put("affiliations", trial, omit={"профессор Университета": ["профессор "]})
        self.apply(["authors"])
        self.assertIn("профессор", self.meta["authors"][0]["affiliation"])
        self.apply()
        self.assertEqual(self.meta["authors"], trial["authors"])
        self.assertEqual(self.meta["affiliations"], trial["affiliations"])
        self.assertIsNone(self.meta["authors"][1]["affiliation"])

    def test_issue_uses_original_physical_page_and_locator(self):
        self.put(
            "issue", {"issue": {"value": 3}}, printed=3, page=2, quote="Том 1, №3", conflict="原刊内部不同"
        )
        self.apply()
        self.assertEqual(self.meta["issue"]["value"], 3)
        self.assertEqual(self.meta["issue"]["page"], 2)
        self.assertEqual(self.audit["ru_extraction"]["evidence"]["issue"]["quote"], "Том 1, №3")
        self.assertEqual(self.meta["ru_extraction"]["flags"]["imprint_issue"], "原刊内部不同")

    def test_issue_requires_verbatim_page_evidence(self):
        self.put("issue", {"issue": {"value": 3}}, printed=3, page=1, quote="Том 1, №3")
        self.apply()
        self.assertEqual(self.meta["issue"]["value"], 2)

    def test_replaced_pdf_receives_no_patches(self):
        self.package()
        self.article.sha256 = "b" * 64
        self.apply()
        self.assertFalse(self.meta["ru_extraction"]["flags"])
        self.assertEqual(self.meta["references"][0]["year"], "2020")

    def test_stale_manual_review_blocks_changes(self):
        self.package()
        self.audit["source_review"] = {"references": "checked"}
        self.apply()
        self.assertEqual(self.meta["references"][0]["year"], "2020")
