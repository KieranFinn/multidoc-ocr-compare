"""Evidence constraints for supplementary French and Portuguese references."""

import unittest

from layoutx.latin import endnotes, library
from layoutx.ru.source import Article


def block(y, text, kind="Text", x=60, right=535, height=14):
    return {"type": kind, "box": [x, y, right, y + height], "uid": f"p{x}_{y}", "main_text": text}


def source(*pages, lang="fr", first=1, native=None):
    data = [{"w": 600, "h": 800, "lines": lines} for lines in (native or [[] for _ in pages])]
    a = Article({"sha256": "test", "pages": data}, ".")
    a.profile = a.language = lang
    a._ocr = {i: {"w": 600, "h": 800, "unified": page} for i, page in enumerate(pages, 1)}
    return endnotes.recover(a, library.blocks(a, first), first)


class TestLatinEndnotes(unittest.TestCase):
    def test_notes_split_superscript_and_normal_digits(self):
        candidates = source(
            [
                block(392, "Notas", "Section-header"),
                block(
                    424,
                    "<sup>1</sup> Ver Alves, Maria. *A cidade e a educação.* São Paulo, Editora Sol, 1996.\n"
                    "$ ^{2} $ Lima, Paulo. *As novas escolas.* Rio de Janeiro, 1997, p. 23.\n"
                    "(3) A tradução é minha.",
                ),
            ],
            lang="pt",
        )
        self.assertEqual([1, 2], [n for n, *_ in candidates])
        self.assertTrue(all(flag for *_, flag in candidates))
        self.assertTrue(candidates[0][1].startswith("Ver Alves"))
        self.assertEqual("p60_424", candidates[0][2][0].uid)

    def test_numbered_articles_in_one_ocr_block(self):
        candidates = source(
            [
                block(
                    641,
                    "1. Marie Denis, Les écoles de Lille, Paris, 1990, p. 380. "
                    "2. Paul Lambert, Le travail en ville, Paris, Gallimard, 2002. "
                    "3. Directrice adjointe du département de sciences politiques.",
                ),
            ]
        )
        self.assertEqual([1, 2], [n for n, *_ in candidates])
        self.assertTrue(candidates[0][1].endswith("p. 380."))

    def test_ocr_hyphenated_notes_and_wrapped_page_range(self):
        found = source(
            [
                block(
                    630,
                    "1 - Voir Thomas P., « Les cycles de la forêt », Revue des bois, 2015, p. 8-\n"
                    "11. 2 - André G., « Les arbres du Midi », Revue des bois, 2016, p. 32.",
                ),
            ]
        )
        self.assertEqual([1, 2], [n for n, *_ in found])
        self.assertTrue(found[0][1].endswith("11."))

    def test_cross_page_notes_and_no_date_when_title_and_author_explicit(self):
        found = source(
            [block(706, "Notas", "Section-header")],
            [
                block(84, "1 Ver Música: novos caminhos, de João Santos."),
                block(110, "2 Ver o conceito em João Santos e Pedro Souza."),
            ],
            lang="pt",
        )
        self.assertEqual(1, len(found))
        self.assertEqual(2, found[0][2][0].page)

    def test_note_and_journal_without_author_or_marker(self):
        found = source(
            [
                block(622, "(1) Revue de la nature, 1988, Essais de botanique, pp. 311-315.", "Footnote"),
                block(677, "Cf. Pierre Martin, Les sols du Midi. Paris, Éditions du Nord, 2018.", "Footnote"),
            ]
        )
        self.assertEqual([1, None], [n for n, *_ in found])
        self.assertTrue(all(flag for *_, flag in found))

    def test_pt_asterisk_precedes_reference(self):
        found = source(
            [block(688, "* FREIRE, P. — Educação em debate. Revista Social, 1975, p. 305.", "Footnote")],
            lang="pt",
        )
        self.assertEqual("*", found[0][0])
        self.assertTrue(found[0][1].startswith("FREIRE,"))

    def test_vancouver_orders_columns_retaining_numbers(self):
        found = source(
            [
                block(123, "2. Silva N. Pesquisa nacional. Rev Enferm. 2004;12(1):10-19.", x=325),
                block(166, "1. Souza M. Revisão crítica. Rev Enferm. 2003;11:51-55.", right=282),
            ],
            lang="pt",
        )
        self.assertEqual([1, 2], [n for n, *_ in found])
        self.assertTrue(all(t.startswith(str(n)) and not note for n, t, _, note in found))

    def test_anonymous_scientific_bibliography(self):
        found = source(
            [
                block(
                    620,
                    "Rousseau J (1997) *Revue des Alpes* 57-78\n"
                    "Van der Bois S, Petit C (1999) *Ann Biol* 19 (2), 451-474",
                ),
            ]
        )
        self.assertEqual(2, len(found))
        self.assertTrue(all(n is None and not note for n, _, _, note in found))

    def test_keyed_citations_link_last_column_continuation(self):
        found = source(
            [
                block(300, "Albert 2000 : ALBERT (J.). – Les poteries. Paris, 2000, p. 33-55.", right=288),
                block(420, "Brun 2001 : BRUN (N.). – Les urnes. Études, 2001, p. 20-32.", right=288),
                block(622, "Hamel 2003 : HAMEL (B.). – Les objets", right=288),
                block(52, "du site de Rive. Paris, 2003, p. 64-67.", x=315),
            ]
        )
        self.assertEqual(3, len(found))
        self.assertEqual(2, len(found[-1][2]))
        self.assertTrue(found[-1][1].endswith("p. 64-67."))

    def test_printed_sources_stop_before_acknowledgements(self):
        found = source(
            [
                block(560, "Sources :", "Section-header"),
                block(594, "- Blanc (A.), Le métier agricole, Paris, 1998.\n- Archives nationales."),
                block(640, "Remerciements :", "Section-header"),
                block(676, "- M. Philippe, Paris, 2004.\n- Mme Louise, Paris, 2009."),
            ]
        )
        self.assertEqual(2, len(found))
        self.assertFalse(any(note for *_, note in found))
        self.assertFalse(any("Philippe" in t for _, t, *_ in found))

    def test_explicit_secondary_bibliography_title_and_split_book_records(self):
        found = source(
            [
                block(252, "Éléments de bibliographie", "Section-header", x=320),
                block(
                    280,
                    "Rochard Pascal, La monnaie moderne, Économie, 1988\n"
                    "Delmas Léon, Les mécanismes bancaires, PUF, 1992",
                    x=320,
                ),
                block(298, "Dans cette période, l'inflation s'accroît en 1987.", right=270),
            ]
        )
        self.assertEqual(2, len(found))

    def test_references_with_one_plain_authored_citation(self):
        found = source(
            [
                block(480, "Références", "Section-header"),
                block(515, "VIDAL, Jean. Agriculture et sols en montagne. Paris, Gallimard, 1981."),
            ]
        )
        self.assertEqual(1, len(found))
        self.assertFalse(found[0][-1])

    def test_footnote_column_ignores_duplicate_ocr_and_running_copyright(self):
        first = "1. Pierre Marchand, « Les eaux », Revue d’Alsace, 1991, p. 51."
        found = source(
            [
                block(330, "Notes", "Section-header"),
                block(350, first),
                block(430, "© Éditions universitaires | Téléchargé le 31/01/2023"),
                block(600, "2. Marie Courtois, La forêt, Paris, 1987."),
            ],
            [block(100, first)],
        )
        self.assertEqual([1, 2], [n for n, *_ in found])
        self.assertEqual(1, found[0][2][0].page)

    def test_native_note_when_ocr_box_contains_next_page_body(self):
        note = "2 : La ville nouvelle, Pierre Marchand, Éditions de Lyon, 1992"
        native = [[65, 720, 479, 731, 9, 0, 7, note]]
        found = source(
            [
                block(
                    63,
                    note + " Le travail du siècle suivant se déroule dans le nord de la France.",
                    "Footnote",
                    height=699,
                )
            ],
            native=[native],
        )
        self.assertEqual(1, len(found))
        self.assertEqual(note.split(" : ")[1], found[0][1])
        self.assertEqual(720, found[0][2][0].line.y)

    def test_reading_box_requires_books_and_stops_at_main_article_column(self):
        native = [
            [85, 581, 237, 596, 13, 0, 5, "EN SAVOIR"],
            [
                85,
                625,
                418,
                634,
                8,
                0,
                6,
                "Les plantes de nos régions, Marie Durand, Éditions Le Champ, 1985.",
            ],
            [85, 649, 421, 658, 8, 0, 7, "La flore des Alpes, Paul Dupont, Paris, 1983."],
            [316, 669, 520, 680, 10, 0, 8, "Marc Albert, élève de la promotion 2024."],
        ]
        found = source([], native=[native])
        self.assertEqual(2, len(found))
        self.assertFalse(any("2024" in t for _, t, *_ in found))

    def test_pdf_hanging_indent_and_split_years(self):
        lines = [[50, 121, 255, 134, 13, 0, 1, "Références bibliographiques"]]
        for x in (50, 335):
            for row, name in enumerate(("Adam", "Bernard", "Colin")):
                y = 160 + row * 50
                lines.extend(
                    [
                        [x + 12, y, x + 155, y + 10, 9, 0, y, name + " G., 1 985 : La forêt"],
                        [x, y + 12, x + 199, y + 22, 9, 0, y, "des Alpes. Paris, p. 12-19."],
                    ]
                )
        found = source([], native=[lines])
        self.assertEqual(6, len(found))
        self.assertTrue(all(n is None and len(proof) == 2 and not note for n, _, proof, note in found))

    def test_cover_remains_outside_article(self):
        found = source(
            [
                block(150, "1. Paul Duc, « Une étude du marché », Paris, Presses du Nord, 2005.", "Footnote"),
            ],
            [block(155, "Le revenu moyen des ménages augmente encore en 1999.")],
            first=2,
        )
        self.assertFalse(found)

    def test_no_works_from_headings_or_web_links(self):
        self.assertFalse(
            source(
                [
                    block(290, "RÉFÉRENCES", "Section-header"),
                    block(335, "Figure 1 : Données de la ville de Paris, 2005.", "Caption"),
                    block(355, "Pour en savoir plus : www.exemple.fr/references/"),
                    block(436, "Bibliographie en ligne", "Section-header"),
                    block(459, "https://exemple.fr/bibliographie"),
                ]
            )
        )

    def test_numbered_prose_bios_and_contents_not_sources(self):
        self.assertFalse(
            source(
                [
                    block(100, "1. Introduction et présentation générale .......... 3"),
                    block(143, "2. Les problèmes de la ville de Paris et de ses environs en 2002."),
                    block(211, "3. Entre 1998 et 2005 nous avons recueilli les données de la région."),
                    block(255, "4. Évolution des revenus, 2008-2010 .......... 24"),
                    block(684, "1 Docteur en littérature, Université de Paris, 2004.", "Footnote"),
                    block(720, "2 Marie Vidal est professeur à Paris depuis 2005.", "Footnote"),
                ]
            )
        )

    def test_no_reference_from_single_observation_or_contact(self):
        self.assertFalse(
            source(
                [
                    block(583, "Notas", "Section-header"),
                    block(607, "1 A maioria das informações foi obtida entre 1995 e 2004."),
                    block(645, "2 A tradução de todos os excertos foi feita pelo autor."),
                    block(
                        673, "3 Prof. Dr. Santos, Universidade de São Paulo, 2008. E-mail: sam@example.org."
                    ),
                ],
                lang="pt",
            )
        )


if __name__ == "__main__":
    unittest.main()
