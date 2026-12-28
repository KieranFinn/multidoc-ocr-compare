"""Evidence checks for legacy reference lists composed only of footnotes."""

import unittest

from layoutx.latin import library
from layoutx.latin.note_quality import select
from layoutx.ru.source import Article


def box(y, value, kind="Footnote", x=60, height=16):
    return {"box": [x, y, x + 235, y + height], "type": kind, "uid": f"b{y}", "main_text": value}


def record(y, value, n=1, page=1, style="footnote"):
    return {"page": page, "uid": f"b{y}", "num": str(n), "raw": value, "style": style}


def run(pages, refs, old=(), lang="fr", native=None):
    lines = native or [[] for _ in pages]
    a = Article({"sha256": "test", "pages": [{"w": 600, "h": 800, "lines": p} for p in lines]}, ".")
    a.language = a.profile = lang
    a._ocr = {i: {"w": 600, "h": 800, "unified": p} for i, p in enumerate(pages, 1)}
    return select(a, list(library.blocks(a, 1)), 1, refs, list(old))


class TestLatinNoteQuality(unittest.TestCase):
    def test_legacy_nonworks_rejected(self):
        for text in (
            "Mestrando em História na Universidade de São Paulo. Contato: nome@example.org",
            "Institut des Alpes, 32 avenue des Moulins, Paris. Tél. : 04 20 00 00 00",
            "Links: https://social.example.org/sport e https://social.example.org/basket/",
            "Avec 230 clubs, la fédération en 2012 occupe le premier rang en nombre de licenciés.",
            "00 2.00 3.00 4.00 5.00 6.00. Insuficiência de informações.",
            "La promotion avait repris ses cours à Paris, en 1946, puis en 1947 et en 1948.",
            "Ibid., p. 38.",
            "Anicius, ancien nom du Puy.",
        ):
            with self.subTest(text=text):
                r = record(630, text)
                self.assertEqual(([], []), run([[box(630, "1 " + text)]], [r], [r]))

    def test_fresh_notes_replace_numbered_article_paragraph(self):
        paragraph = "1. Les ventes du livre à Paris depuis 1990 ont beaucoup progressé."
        a = "Paul Martin, La forêt du Sud, Paris, Gallimard, 2004."
        b = "Marie Picard et Jean Vidal (2009), Le couvert forestier, Paris, Colin."
        kept, extra = run(
            [
                [box(150, paragraph, "Text")],
                [
                    box(455, "NOTES", "Section-header"),
                    box(499, "1. " + a, "Text"),
                    box(617, "2. " + b, "Text"),
                ],
            ],
            [record(150, paragraph)],
        )
        self.assertEqual([], kept)
        self.assertEqual([a, b], [item[1] for item in extra])
        self.assertTrue(all(group[0].page == 2 for _, _, group, _ in extra))

    def test_supplement_does_not_replace_printed_list(self):
        ref = record(250, "Beaufort A., Une anthologie. Paris, 1998.", style="authoryear")
        old = record(512, "Paul Martin, La ville, Paris, Gallimard, 2002.")
        kept, extra = run(
            [
                [
                    box(250, ref["raw"], "Text"),
                    box(450, "Notes", "Section-header"),
                    box(512, "1. " + old["raw"], "Text"),
                    box(598, "2. Alice Duval, Les jardins, Paris, Gallimard, 2009.", "Text"),
                    box(650, "AUTEURS", "Section-header"),
                    box(702, "3. Alice Duval, De Lorient à Paris, Gallimard, 2000.", "Text"),
                ]
            ],
            [ref],
            [old],
        )
        self.assertEqual([ref], kept)
        self.assertEqual([2], [n for n, *_ in extra])
        self.assertTrue(extra[0][-1])

    def test_footnote_occurrences_with_separate_numbers_preserve_column_order(self):
        citation = "Marie Duval, Histoire de la forêt, Paris, Gallimard, 2002."
        kept, extra = run(
            [
                [
                    box(306, "Notes", "Section-header"),
                    box(328, "35 " + citation, "Text", x=316),
                    box(344, "34 " + citation, "Text"),
                ]
            ],
            [record(344, citation, 34)],
        )
        self.assertFalse(kept)
        self.assertEqual([34, 35], [n for n, *_ in extra])

    def test_same_marker_in_duplicate_ocr_block_is_not_counted_twice(self):
        text = "Marie Deschamps, Le métier à tisser, Paris, Gallimard, 2005."
        kept, extra = run(
            [
                [
                    box(605, "2 " + text),
                    box(612, "2 " + text),
                ]
            ],
            [record(605, text, 2)],
            [record(605, text, 2)],
        )
        self.assertEqual(1, len(kept) + len(extra))

    def test_clear_author_year_and_link_preserved(self):
        t = "Vidal C., 2020. https://journals.example.org/education/2701"
        r = record(610, t)
        kept, extra = run([[box(610, "(1) " + t, "Text")]], [r])
        self.assertEqual(1, len(kept) + len(extra))

    def test_named_web_publication_and_unlabelled_url_differ(self):
        text = "Pour plus de détails, voir « Rapport annuel sur les forêts » sur www.example.org/rapport."
        kept, extra = run(
            [
                [
                    box(621, "1 " + text),
                    box(655, "2 https://example.org/contact"),
                ]
            ],
            [record(621, text), record(655, "https://example.org/contact", 2)],
        )
        self.assertEqual(1, len(kept) + len(extra))

    def test_mislabeled_ocr_box_falls_back_to_printed_note(self):
        a = "Legrand P., « Les plantes des Alpes », Séminaire de botanique du 3 mars 2001."
        link = "https://example.org/contact"
        native = [
            [
                [61, 655, 410, 665, 8, 0, 8, "1 " + a],
                [61, 669, 410, 679, 8, 0, 8, "2 " + link],
            ]
        ]
        kept, extra = run(
            [
                [
                    box(
                        60,
                        "1 " + a + " 2 " + link + " Le paragraphe suivant n'est pas une citation.",
                        height=650,
                    )
                ]
            ],
            [record(60, link, 2)],
            native=native,
        )
        self.assertFalse(kept)
        self.assertEqual([a], [q[1] for q in extra])

    def test_labelled_interview_with_printed_date_and_author(self):
        b = (
            "Le festival est transmis par la radio locale. Actualité Sociale du 18 mars 2018 : "
            "« Sur les routes du Nord », entretien avec Marie Bernard. https://example.org/entretien"
        )
        kept, extra = run([[box(630, b)]], [record(630, "https://example.org/entretien")])
        self.assertFalse(kept)
        self.assertEqual(1, len(extra))
        self.assertTrue(extra[0][1].startswith("Actualité Sociale du 18 mars 2018"))

    def test_named_short_reference_is_not_bare_ibid(self):
        t = "Jean Martin, Histoire du théâtre, cit., p. 381."
        kept, extra = run([[box(633, "1 " + t)]], [record(633, t)])
        self.assertEqual(1, len(kept) + len(extra))

    def test_numbered_edition_kept_with_its_work(self):
        t = "Silva, João. História brasileira. São Paulo, Editora Luz, 1975.\n2. ed. rev., 1978, p. 35."
        kept, extra = run([[box(611, "1 " + t)]], [record(611, t)], lang="pt")
        self.assertEqual(1, len(kept) + len(extra))
        self.assertIn("2. ed.", (kept[0]["raw"] if kept else extra[0][1]))

    def test_mismatched_uid_cannot_restore_fabricated_citation(self):
        record_from_other_page = record(201, "Blanc J., La mer, Paris, Gallimard, 1998.")
        self.assertEqual(([], []), run([[box(201, "1 Traduction de l'auteur.")]], [record_from_other_page]))

    def test_parenthesised_star_and_explicit_chapter(self):
        printed = "Recomendaria para Consulta João F. Santos — A Economia Política, cap. 3."
        kept, extra = run([[box(615, "(*) " + printed)]], [record(615, printed, "*")], lang="pt")
        self.assertEqual(1, len(kept) + len(extra))

    def test_legacy_merged_candidate_cannot_duplicate_a_following_work(self):
        older = "Cette remarque porte sur le texte précédent."
        newer = "Paul Martin, Histoire des forêts, Paris, Gallimard, 2011."
        combined = "<sup>7</sup> " + older + "\n<sup>8</sup> " + newer
        kept, extra = run([[box(540, combined)]], [record(540, older + " 8 " + newer, 7)])
        self.assertEqual([], kept)
        self.assertEqual([(8, newer)], [(q[0], q[1]) for q in extra])

    def test_locator_is_not_a_note_and_book_volume_is_not_a_slash_list(self):
        a = "Dupont P., Le commerce, Paris, Gallimard, 1994, pt. 64. Charles décrit sa thèse."
        b = "Marie Blanc, Apprentissage et école. 2/ Le fonctionnement des écoles. Paris, PUF, 2000."
        kept, extra = run([[box(590, "9 " + a), box(661, "10 " + b)]], [record(590, a, 9)])
        self.assertEqual([], kept)
        self.assertEqual([a, b], [q[1] for q in extra])

    def test_slash_list_still_recovers_individually_printed_works(self):
        a = "Paul Denis, Le commerce, Paris, Gallimard, 1994."
        b = "Marie Blanc, Les écoles. Paris, PUF, 2000."
        _, extra = run([[box(590, "9/ " + a + " 10/ " + b)]], [record(590, a, 9)])
        self.assertEqual([9, 10], [q[0] for q in extra])

    def test_origin_of_this_paper_not_a_cited_work(self):
        t = "Este artigo é a versão modificada de uma tese de doutorado na Universidade de São Paulo, 2018."
        self.assertEqual(([], []), run([[box(560, "* " + t)]], [record(560, t, "*")], lang="pt"))


if __name__ == "__main__":
    unittest.main()
