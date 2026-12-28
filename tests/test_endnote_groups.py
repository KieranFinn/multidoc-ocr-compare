from copy import deepcopy
import unittest

from layoutx.ru.source import Article

try:
    from layoutx.ru import endnote_groups as groups
except ImportError:
    import endnote_groups as groups


def case():
    def page(lines, markers=None):
        rows = [[85, y, 465, y + 11, size, 0, i, text] for i, (y, size, text) in enumerate(lines)]
        return dict(w=600, h=800, lines=rows, note_markers=markers or {})

    markers = {str(i - 1): [str(i), "Le texte de cet article"] for i in range(1, 7)}
    body = page([(90 + 30 * i, 11, f"Le texte de cet article{i}.") for i in range(1, 7)], markers)
    works = ["Nom, Prénom. Un livre. 1990.", "Autre. Une étude. 2001."]
    notes = [f"{i}. Ceci est une explication imprimée, numéro {i}." for i in range(1, 7)]
    last = page(
        [(90, 13, "BIBLIOGRAPHIE"), (120, 10, works[0]), (150, 10, works[1]), (210, 13, "NOTES")]
        + [(230 + i * 20, 9, n) for i, n in enumerate(notes)]
        + [(500, 13, "RÉSUMÉS"), (550, 10, "Une autre section.")]
    )
    a = Article(dict(sha256="test", pages=[body, last]), ".")
    a.ocr = lambda p: dict(
        unified=[
            dict(uid=f"u{p}_{i}", box=l[:4], main_text=l[-1]) for i, l in enumerate(a.pages[p - 1]["lines"])
        ]
    )
    refs = [dict(num=None, raw=w, page=2, style="authoryear", uid=f"u2_{i + 1}") for i, w in enumerate(works)]
    refs += [dict(num=i + 1, raw=n, page=2, style="numbered", uid=f"u2_{i + 4}") for i, n in enumerate(notes)]
    span = dict(
        page=1,
        raw="Le texte de cet article1.",
        citation_text="1",
        kind="numeric",
        offset=[23, 24],
        linked_refs=[dict(index=2, num=1, uid="u2_4")],
    )
    return a, dict(references=refs, footnote_refs=[], citation_spans=[span])


class EndnoteGroupsTest(unittest.TestCase):
    def test_section_links_and_replay(self):
        a, m = case()
        before = deepcopy(m)
        groups.apply(a, m, "fr")
        self.assertEqual(m["references"], before["references"][:2])
        self.assertEqual([n["num"] for n in m["footnote_refs"]], list("123456"))
        self.assertEqual(m["footnote_refs"][0]["anchor"]["page"], 1)
        self.assertEqual(m["citation_spans"][0]["linked_notes"], [dict(index=0, num="1", uid="u2_4")])
        self.assertEqual(m["citation_spans"][0]["linked_refs"], [])
        self.assertEqual(a.evidence["endnote_groups"]["old_rows"]["2"], before["references"][2])
        self.assertFalse(a.flags)
        after = deepcopy(m)
        groups.apply(a, m, "fr")
        self.assertEqual(m, after)

    def test_partial_call_sequence_or_protected_rows(self):
        for malformed in ("gap", "invalid_link", "manual", "other", "existing", "incomplete"):
            a, m = case()
            if malformed == "gap":
                del a.pages[0]["note_markers"]["2"]
            elif malformed == "manual":
                m["references"][2]["manual"] = True
            elif malformed == "invalid_link":
                m["citation_spans"][0]["linked_refs"][0]["num"] = 4
            elif malformed == "existing":
                m["citation_spans"][0]["linked_notes"] = [dict(index=0)]
            elif malformed == "incomplete":
                a.incomplete_source = True
            else:
                a.pages[1]["lines"][3][-1] = "EXEMPLES"
            before = deepcopy(m)
            groups.apply(a, m, "fr")
            self.assertEqual(m, before)
            self.assertFalse(a.flags)

    def test_unknown_row_requires_review(self):
        a, m = case()
        m["references"][-1]["raw"] = "6. Un autre livre en dehors de la section."
        before = deepcopy(m)
        groups.apply(a, m, "fr")
        self.assertEqual(m, before)
        self.assertIn("第 2 页", a.flags["references"])

    def test_different_context_keeps_audit(self):
        a, m = case()
        m["citation_spans"][0].update(raw="Un autre exemple 1.", offset=[17, 18])
        before = deepcopy(m)
        groups.apply(a, m, "fr")
        self.assertIn("citations_or_footnotes", a.flags)
        self.assertNotIn("linked_notes", m["citation_spans"][0])
        self.assertEqual(a.evidence["endnote_groups"]["old_citations"]["0"], before["citation_spans"][0])

    def test_portuguese_note_variants_and_years(self):
        self.assertEqual(groups._PT.match("8É importante lembrar")[1], "8")
        self.assertEqual(groups._PT.match("34. Outra nota")[1], "34")
        self.assertIsNone(groups._PT.match("1929. Uma obra"))

    def test_law_apparatus(self):
        notes = [
            dict(
                num="1",
                raw="V. M. Dupont, Droit et devoir : Presses, 2016. – A. Martin, Les biens : Revue 2014, p. 1819.",
            ),
            dict(num="2", raw="V. CE, 19 janv. 2011, n° 123456 : RJP 2011, p. 58."),
            dict(num="3", raw="D. Dupont, concl. sur CE, 1 avr. 2003 : RFDA 2003, p. 40."),
        ]
        works = groups._literal_works(notes)
        self.assertEqual([w["year"] for w in works], ["2016", "2014"])
        self.assertEqual([w["num"] for w in works], ["1", "1"])
        self.assertTrue(all(w["style"] == "footnote" for w in works))


if __name__ == "__main__":
    unittest.main()
