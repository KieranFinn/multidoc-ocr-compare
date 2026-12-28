"""Independent checks for displaced bibliography items and citation routing."""

import unittest
from copy import deepcopy

from layoutx.ru.source import Article
from layoutx.ru.bibseries import apply, _parts


def sample(missing=(3,), note_ids=(3,), total=5, heading="Références", extra=()):
    entries = [
        f"{n}. Martin P, Brown H. A study of example {n}. J Example 2001 ; 12 : 15-22."
        for n in range(1, total + 1)
    ]
    rows = [
        [24, 45 + j * 12, 480, 55 + j * 12, 10, 0, j, t] for j, t in enumerate([heading, *entries, *extra])
    ]
    a = Article({"sha256": "synthetic", "pages": [{"w": 550, "h": 775, "lines": rows}]}, ".")
    a.language = "fr"
    a.ocr = lambda page: {
        "w": 550,
        "h": 775,
        "unified": [{"uid": "u%d" % j, "box": row[:4]} for j, row in enumerate(rows)],
    }
    a.ocr_lines = lambda p: []
    a.flags = {"issue": "版本争议"}
    refs = [
        dict(num=n, page=1, uid="u%d" % n, raw=entries[n - 1], style="numbered")
        for n in range(1, total + 1)
        if n not in missing
    ]
    notes = [dict(num=str(n), page=1, uid="u%d" % n, raw=entries[n - 1].split(". ", 1)[1]) for n in note_ids]
    old = refs[-1]
    cites = [
        dict(
            kind="numeric",
            citation_text=f"[{old['num']}]",
            page=1,
            linked_refs=[dict(index=len(refs) - 1, num=old["num"], uid=old["uid"])],
        ),
        dict(kind="numeric", citation_text=f"[{missing[0]}]", page=1, linked_refs=[]),
    ]
    return a, dict(references=refs, footnote_refs=notes, citation_spans=cites)


class TestSeries(unittest.TestCase):
    def test_interior_gap_and_links(self):
        a, m = sample()
        apply(a, m, "fr")
        self.assertEqual([r["num"] for r in m["references"]], [1, 2, 3, 4, 5])
        self.assertEqual(m["footnote_refs"], [])
        self.assertEqual(m["citation_spans"][0]["linked_refs"][0]["index"], 4)
        self.assertEqual(m["citation_spans"][1]["linked_refs"][0]["index"], 2)
        self.assertEqual(set(a.changes), {"references", "footnote_refs", "citation_spans"})
        self.assertEqual(a.flags, {"issue": "版本争议"})
        self.assertEqual(a.evidence["printed_bibliography_series"]["old_to_new"], [0, 1, 3, 4])
        self.assertEqual(m["references"][2]["authors"], ["Martin P", "Brown H"])
        self.assertEqual(m["references"][2]["title"], "A study of example 3")
        self.assertEqual(m["footnote_ref_validation"]["entry_count"], 0)
        once = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(once, m)

    def test_leading_run(self):
        a, m = sample((1, 2, 3, 4, 5), (1, 2, 4, 5), 9)
        apply(a, m, "fr")
        self.assertEqual([r["num"] for r in m["references"]], list(range(1, 10)))
        self.assertEqual(m["citation_spans"][0]["linked_refs"][0]["index"], 8)
        self.assertEqual(m["citation_spans"][1]["linked_refs"][0]["index"], 0)

    def test_no_title_or_ordinary_notes(self):
        for heading in ("", "Notes", "Notes et commentaires", "Résumé"):
            a, m = sample(heading=heading)
            old = deepcopy(m)
            apply(a, m, "fr")
            self.assertEqual(old, m)

    def test_manual_and_protected_guard(self):
        for protected_key in ("references", "citation_spans", "footnote_refs"):
            a, m = sample()
            a.protected = {protected_key}
            old = deepcopy(m)
            apply(a, m, "fr")
            self.assertEqual(old, m)
        a, m = sample()
        m["footnote_refs"][0]["manual"] = True
        old = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(old, m)

    def test_two_occurrences_or_conflicting_targets(self):
        a, m = sample(extra=("3. Additional text 2020.",))
        old = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(old, m)
        a, m = sample()
        m["citation_spans"][0]["linked_refs"][0]["uid"] = "wrong"
        old = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(old, m)

    def test_real_footnote_with_same_number(self):
        a, m = sample()
        m["footnote_refs"][0]["raw"] = "Une note personnelle au bas de la page 2021."
        old = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(old, m)
        a, m = sample()
        m["footnote_refs"][0]["anchor"] = {"page": 1}
        old = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(old, m)

    def test_access_year_is_not_publication_year(self):
        entry = {
            "raw": "3. Martin P, Robert T. Access to school by students. J Sample [Internet]. "
            "2014 mar [citado 2020 set 28];19(3):719-26."
        }
        _parts(entry)
        self.assertEqual(entry["year"], "2014")
        self.assertEqual(entry["issue"], "3")
        self.assertEqual(entry["title"], "Access to school by students")
        entry = {"raw": "2. https://example.org/report.pdf, acessada em agosto de 2018."}
        _parts(entry)
        self.assertIsNone(entry["year"])


if __name__ == "__main__":
    unittest.main()
