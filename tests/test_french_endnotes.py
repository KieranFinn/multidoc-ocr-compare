"""Synthetic tests for independently numbered French endnote sections."""

from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from layoutx.latin import french_endnotes as eg


def note(raw, num="1", page=7):
    return dict(raw=raw, num=num, page=page, uid="u" + num, anchor={"page": 2})


class FrenchEndnotes(unittest.TestCase):
    def article(self, text=""):
        return SimpleNamespace(evidence={}, flags={}, count=1, rows=lambda p: [SimpleNamespace(text=text)])

    def test_fragment_requires_both_sides_and_correct_number_and_page(self):
        left = "La première partie est reproduite textuellement. "
        right = "La fin de cette note est conservée en entier."
        page_footer = "La revue des essais | 1995"
        fragment = dict(num="4", page=12, raw="4. " + left + page_footer + right)
        item = ("4", left + "le texte manquant " + right, [SimpleNamespace(page=12)], None)
        footers = {eg._key(page_footer)}
        self.assertTrue(eg._note_fragment(fragment, item, footers))
        for change in [dict(page=11), dict(num="5"), dict(raw=fragment["raw"] + " autre fin")]:
            self.assertFalse(eg._note_fragment({**fragment, **change}, item, footers))
        self.assertFalse(eg._note_fragment(fragment, item, set()))

    def lookup(self, books, text, original=None):
        refs = [dict(raw=r) for r in books]
        ix = {}
        for i, ref in enumerate(refs):
            m = eg._ENTRY.match(ref["raw"])
            for alias in eg._aliases(m):
                ix.setdefault((alias, m[2]), []).append(i)
        return eg._lookup(self.article(original or text), dict(citation_text=text, page=1), refs, ix)

    def test_acronym_and_compound_years(self):
        books = [
            "Office National du Livre (2011). Un rapport.",
            "Latour J. (2012a), La première étude.",
            "Latour J. (2012b), La deuxième étude.",
        ]
        self.assertEqual(self.lookup(books, "(ONL, 2011 ; Latour, 2012b ; 2012a)"), ([0, 2, 1], []))
        self.assertEqual(self.lookup(books, "(Latour, 2012)"), ([], ["2012"]))
        self.assertEqual(self.lookup(books, "(2011)"), ([], ["2011"]))
        self.assertIsNone(self.lookup(books, "(ONL, 2011)", "absent"))
        books.append("Office National du Logement (2011). Un rapport.")
        self.assertEqual(self.lookup(books, "(ONL, 2011)"), ([], ["2011"]))

    def test_page_only_citation_requires_quoted_surname_and_matching_pages(self):
        ref = "Paris, Jules (2013), « Ma thèse », Revue, pp. 12-17."
        short = "(2013, pp. 12-17)"
        self.assertEqual(
            self.lookup([ref], short, "Paris, « Lorem ipsum dolor sit amet » " + short), ([0], [])
        )
        self.assertEqual(
            self.lookup([ref], short, "Pierre, « Lorem ipsum dolor sit amet » " + short), ([], ["2013"])
        )
        self.assertEqual(self.lookup([ref], short), ([], ["2013"]))

    def test_reversed_pair_and_date_discrepancy_are_not_a_match(self):
        text = "(Lucas et Dubois, 2010)"
        ref = "Dubois, Jules et Lucas, Julie (2011), Un livre."
        span, row = dict(citation_text=text), dict(page=8, raw=ref)
        self.assertEqual(self.lookup([ref], text), ([], ["2010"]))
        self.assertEqual(eg._other_year(span, [row])["year"], "2011")
        self.assertIsNone(eg._other_year(span, [row, row]))

    def test_title_spelling_keeps_only_existing_candidate(self):
        title = "Une question géographique de portée scientifique considérable"
        refs = [dict(raw="Paris J., Lenoir L. (2013), " + title + ".", title=title, page=15)]
        a = self.article(title + " de Paris et Lenoer (2013).")
        span = dict(citation_text="Paris, Lenoer, 2013", year="2013", page=1)
        out = dict(linked_refs=[dict(index=0)])
        self.assertEqual(eg._title_support(a, span, refs, out)["printed"], "Lenoir")
        self.assertIsNone(eg._title_support(a, span, refs, {}))
        self.assertIsNone(eg._title_support(self.article("Paris et Lenoer (2013)"), span, refs, out))

    def test_italic_book_after_prose_not_op_cit(self):
        heading = "L’histoire de la langue (1180-1450)"
        raw = "Cette étude a été publiée : P. DURAND, " + heading + ", Paris, PUF, 1997."
        book = eg._traditional(note(raw), [heading])
        self.assertEqual((book["authors"], book["year"], book["title"]), (["P. DURAND"], "1997", heading))
        self.assertTrue(book["raw"].startswith("P. DURAND"))
        self.assertIsNone(eg._traditional(note(raw), []))
        self.assertIsNone(
            eg._traditional(note(raw.replace("Paris, PUF, 1997.", "op. cit., p. 10.")), [heading])
        )
        self.assertIsNone(
            eg._traditional(note("« Un passage très long qui ne donne aucune source. »"), [heading])
        )

    def test_no_year_in_journal_title(self):
        work = eg._traditional(
            note("R. ROUX, « Le congrès de 1885 », Revue des Arts, numéro 55, p. 31-40."), ["Revue des Arts"]
        )
        self.assertIsNone(work["year"])
        self.assertEqual((work["issue"], work["pages"]), ("55", "31-40"))

    def test_two_works_one_note_and_year_conflict(self):
        raw = (
            "DURAND Alice, 2018, Une nouvelle école, Lyon, ENS ; "
            "DURAND Alice, 2019, « Deux études », Les livres, 2020, p. 12-32."
        )
        conflicts = []
        rows = eg._dated(note(raw), ["Une nouvelle école", "Les livres"], conflicts)
        self.assertEqual([r["title"] for r in rows], ["Une nouvelle école", "Deux études"])
        self.assertEqual([r["year"] for r in rows], ["2018", None])
        self.assertEqual(conflicts, [dict(num="1", page=7, years=["2019", "2020"])])
        self.assertEqual(rows[1]["source_review"], "conflicting_printed_years")
        self.assertTrue(all(r["raw"] in raw for r in rows))

    def test_different_edition_or_author_not_deduplicated(self):
        title = "L’enseignement des mathématiques au collège"
        first = dict(
            note("P. LEGRAND, " + title + ", Lyon, ENS, 2014."),
            authors=["P. LEGRAND"],
            title=title,
            year="2014",
        )
        second = dict(first, num="2", raw=first["raw"][:-1] + ", p. 113.")
        third = dict(first, num="3", raw=first["raw"].replace("Lyon", "Paris"))
        fourth = dict(first, num="4", raw=first["raw"].replace("P. LEGRAND", "M. ROY"), authors=["M. ROY"])
        items = [first, second, third, fourth]
        prior = deepcopy(items)
        books, repeated, conflicts = eg._consolidate(items)
        self.assertEqual([o["num"] for o in books], ["1", "3", "4"])
        self.assertEqual(repeated[0]["repeated"], second)
        self.assertEqual(conflicts[0]["nums"], ["3", "4"])
        self.assertEqual(items, prior)

    def test_protected_or_unmatched_preserved(self):
        a = self.article()
        refs = [dict(note("Note signée.", str(i)), style="numbered") for i in range(1, 9)]
        with patch.object(eg.groups, "_band", return_value=None) as detect:
            for change in (
                dict(manual=True),
                dict(manual_note="signed"),
                dict(citation_spans=[dict(linked_notes=[dict(index=0)])]),
                dict(citation_spans=[dict(linked_refs=[dict(index=99)])]),
                dict(footnote_refs=[dict(manual=True)]),
            ):
                m = dict(references=refs, **change)
                before = deepcopy(m)
                eg.apply(a, m, "fr")
                self.assertEqual(m, before)
            detect.assert_not_called()
            eg.apply(a, dict(references=refs), "fr")
            detect.assert_called_once()
        self.assertEqual(a.evidence, {})

    def test_independent_existing_notes_block_replacement(self):
        a = self.article()
        refs = [dict(note("Note signée.", str(i)), style="numbered") for i in range(1, 15)]
        m = dict(references=refs, footnote_refs=[note("Autre note en tête de texte.")])
        b = SimpleNamespace(kind="numbered", notes=list(range(14)), bib=None)
        with (
            patch.object(eg.groups, "_band", return_value=b),
            patch.object(eg.groups, "_partition", return_value=([], list(range(14)), [0], [], {})),
        ):
            before = deepcopy(m)
            eg.apply(a, m, "fr")
            self.assertEqual(m, before)


if __name__ == "__main__":
    unittest.main()
