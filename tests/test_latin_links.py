"""Author and appointment links require evidence in the printed signature."""

import unittest
from copy import deepcopy

from layoutx.latin.affiliations import Note
from layoutx.latin.links import connect
from layoutx.ru.source import Article


def row(text, y, x=45, width=350):
    return [x, y, x + width, y + 10, 10, 0, int(y), text]


def source(*rows):
    a = Article({"sha256": "test", "pages": [{"w": 600, "h": 800, "lines": rows}]}, ".")
    a._ocr = {1: {}}
    a.byline_rows = a.rows(1)[:1]
    return a


def author(name, *markers):
    return {"name": name, "markers": list(markers), "affiliation": None}


class LinksTest(unittest.TestCase):
    def test_duplicate_note_with_its_own_printed_abbreviation(self):
        a = source(
            row("Ana Castro1, Maria Gil2, João Lima3", 105),
            row("1 Universidade do Porto (UDP)", 134),
            row("2 Acadêmica do Curso de Letras da UDP.", 148),
            row("3 Estudante do Instituto de Tecnologia.", 162),
        )
        notes = [Note("Universidade do Porto (UDP)", [a.rows(1)[1]], "1", set(), "byline")]
        authors = [
            author("Ana Castro", "1"),
            author("Maria Gil", "2"),
            author("João Lima", "3"),
        ]
        connect(a, authors, notes)
        self.assertEqual([u["affiliation"] for u in authors], [notes[0].value, notes[0].value, None])

    def test_repeated_signature_after_deduplication(self):
        a = source(
            row("Jean Dupont et Anne Dubois", 115),
            row("Jean Dupont", 360),
            row("Université du Québec", 375),
            row("Anne Dubois", 480),
            row("Université du Québec", 495),
        )
        notes = [Note("Université du Québec", [a.rows(1)[2]], "", {0, 1}, "signature")]
        authors = [author("Jean Dupont"), author("Anne Dubois")]
        connect(a, authors, notes)
        self.assertEqual([u["affiliation"] for u in authors], [notes[0].value] * 2)

    def test_initial_collision_must_not_link(self):
        a = source(row("A. Martin1", 100), row("1 Université de Lyon", 300))
        authors = [author("Anne Martin"), author("Alain Martin")]
        notes = [Note("Université de Lyon", [a.rows(1)[1]], "1", set(), "note")]
        self.assertFalse(connect(a, authors, notes))

    def test_inverted_names_in_printed_signature(self):
        a = source(
            row("Lemoine A.2, Dupont P.1", 120),
            row("1 Université de Nantes", 340),
            row("2 Université de Lyon", 355),
        )
        authors = [author("A. Lemoine"), author("P. Dupont")]
        notes = [Note(r.text[2:], [r], r.text[0], set(), "note") for r in a.rows(1)[1:]]
        connect(a, authors, notes)
        self.assertEqual([u["affiliation"] for u in authors], [notes[1].value, notes[0].value])

    def test_corrupted_star_count_does_not_override_printed_note(self):
        a = source(
            row("Clara Alves*, Renata Nunes***", 90),
            row("*** Universidade de Coimbra", 333),
        )
        original = a.rows(1)[1]
        alternate = type(original)(
            original.page,
            original.x,
            original.y,
            original.end,
            original.bottom,
            0,
            0,
            -1,
            "* Universidade de Coimbra",
        )
        a.ocr_lines = lambda p: [alternate]
        authors = [author("Clara Alves", "*"), author("Renata Nunes", "***")]
        notes = [Note("Universidade de Coimbra", [original], "***", set(), "note")]
        connect(a, authors, notes)
        self.assertIsNone(authors[0]["affiliation"])
        self.assertEqual(authors[1]["affiliation"], notes[0].value)

    def test_named_groups_interleaved_in_print(self):
        a = source(
            row("A. Durand et B. Henry", 90),
            row("Université de Lyon", 106),
            row("C. Thomas", 145),
            row("Université de Paris", 161),
        )
        a.byline_rows = a.rows(1)[0::2]
        authors = [
            author("Bernard Henry"),
            author("Camille Thomas"),
            author("Anne Durand"),
        ]
        notes = [Note(r.text, [r], "", set(), "byline") for r in a.rows(1)[1::2]]
        snapshot = deepcopy(notes)
        connect(a, authors, notes)
        self.assertEqual(
            [u["affiliation"] for u in authors],
            ["Université de Lyon", "Université de Paris", "Université de Lyon"],
        )
        self.assertEqual(notes, snapshot)
        self.assertFalse(connect(a, authors, notes))

    def test_printed_marker_range_without_reordering(self):
        a = source(
            row("Ana Alves1, Beatriz Mota2, Carlos Silva3, Daniela Alves4", 75),
            row("1,3-4 Universidade do Porto", 620),
            row("2 Universidade de Coimbra", 632),
        )
        authors = [
            author("Daniela Alves", "4"),
            author("Carlos Silva", "3"),
            author("Ana Alves", "1"),
            author("Beatriz Mota", "2"),
        ]
        notes = [
            Note("Universidade do Porto", [a.rows(1)[1]], "1", set(), "note"),
            Note("Universidade de Coimbra", [a.rows(1)[2]], "2", set(), "note"),
        ]
        authors[3]["affiliation"] = "revisado"
        original = deepcopy(authors)
        connect(a, authors, notes)
        self.assertEqual(
            [q["affiliation"] for q in authors],
            ["Universidade do Porto"] * 3 + ["revisado"],
        )
        for left, right in zip(authors, original, strict=True):
            self.assertEqual((left["name"], left["markers"]), (right["name"], right["markers"]))

    def test_raised_stars_and_repeated_note(self):
        a = source(
            row("Alain Girard(*), Hélène Roy(**), Élise Perrin(***)", 108),
            row("(*) Université A", 420),
            row("(**) Université B", 435),
            row("(***) Université A", 449),
        )
        authors = [author("Élise Perrin"), author("Hélène Roy"), author("Alain Girard")]
        notes = [
            Note("Université A", [a.rows(1)[1], a.rows(1)[3]], "*", set(), "note"),
            Note("Université B", [a.rows(1)[2]], "**", set(), "note"),
        ]
        connect(a, authors, notes)
        self.assertEqual(
            [u["affiliation"] for u in authors],
            ["Université A", "Université B", "Université A"],
        )

    def test_mismatched_marker_blocks_guess(self):
        a = source(row("A. Girard et M. Picard", 120), row("Université A", 156))
        authors = [author("Alain Girard", "1"), author("Maxime Picard", "2")]
        notes = [Note("Université A", [a.rows(1)[1]], "3", set(), "byline")]
        self.assertFalse(connect(a, authors, notes))
        self.assertTrue(all(u["affiliation"] is None for u in authors))

    def test_unmarked_roster_without_signature_is_ambiguous(self):
        a = source(
            row("Clara Lima e Ana Costa", 85),
            row("Instituto de Ensino", 345),
            row("Instituto de Pesquisa", 365),
        )
        authors = [author("Clara Lima"), author("Ana Costa")]
        notes = [Note(r.text, [r], "", set(), "byline") for r in a.rows(1)[1:]]
        self.assertFalse(connect(a, authors, notes))

    def test_shared_surname_cannot_stand_in_for_both_people(self):
        a = source(
            row("Anne Dubois, Jean Dubois", 90),
            row("Anne Dubois, professeure, Université du Québec", 540),
        )
        authors = [author("Jean Dubois"), author("Anne Dubois")]
        notes = [Note("Université du Québec", [a.rows(1)[1]], "", {0, 1}, "signature")]
        connect(a, authors, notes)
        self.assertIsNone(authors[0]["affiliation"])
        self.assertEqual(authors[1]["affiliation"], notes[0].value)

    def test_not_a_range_across_postal_address(self):
        a = source(
            row("B. Blanc1 C. Martin2", 130),
            row("1 Société A, Cedex 1; 2 Laboratoire de physique", 480),
        )
        authors = [author("Bernard Blanc", "1"), author("Chloé Martin", "2")]
        notes = [Note("Laboratoire de physique", [a.rows(1)[1]], "2", set(), "note")]
        connect(a, authors, notes)
        self.assertIsNone(authors[0]["affiliation"])

    def test_incompatible_notes_with_same_number_abstain(self):
        a = source(
            row("Marie Picard1", 90),
            row("1 Université de Lille", 456),
            row("1 Université de Paris", 474),
        )
        notes = [Note(r.text[2:], [r], "1", set(), "note") for r in a.rows(1)[1:]]
        self.assertFalse(connect(a, [author("Marie Picard", "1")], notes))
