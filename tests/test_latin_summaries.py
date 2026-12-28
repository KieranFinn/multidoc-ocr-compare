"""Synthetic source contracts for Portuguese and French lexical bands."""

import unittest

from layoutx.latin.summaries import _verified_formula, apply
from layoutx.ru.source import Article

PT = (
    "Este artigo analisa o papel das universidades públicas e a sua relação com o ensino "
    "e a formação dos jovens no Brasil, com base em uma pesquisa de campo."
)
FR = (
    "Cet article présente une étude des échanges entre les écoles et les familles dans "
    "deux régions françaises. Les résultats sont comparés à ceux de la précédente enquête."
)
EN = (
    "This study examines the role of schools in the community and looks at how these "
    "interactions influence the performance of children during the academic year."
)
ES = (
    "Este estudio analiza la importancia de los intercambios en las escuelas para el "
    "desarrollo de los niños y las relaciones con sus familias en el país."
)
BODY = (
    "Le texte examine la vie des écoles et les difficultés des élèves. En résumé, "
    "la place des familles dans le développement des échanges demeure importante."
)


def line(y, text, x=60, end=530, size=10, block=None):
    return [x, y, end, y + size, size, 4, y if block is None else block, text]


def article(language, *pages, ocr=None):
    doc = {"sha256": "test", "pages": [{"w": 600, "h": 800, "lines": p} for p in pages]}
    a = Article(doc, ".")
    a.language = a.profile = language
    a._ocr = ocr or {p: {} for p in range(1, len(pages) + 1)}
    return a


class TestLatinSummaries(unittest.TestCase):
    def test_formula_needs_matching_translation_fraction_sequence_and_body(self):
        token = r"Na_{2/3}Li_{1/3}Mn_{4/3}O_{2}"
        flat = "Na213Li113Mn413O2"
        fr = "Cet article étudie un composé de formule " + flat + " (X = Y). " + FR
        en = "This work evaluates an oxide with formula " + flat + " (X = Y). " + EN
        blocks = [
            {"box": [40, y, 550, y + 15], "main_text": s.replace(flat, token)}
            for y, s in ((90, fr), (140, en), (300, "Corps du texte " + flat))
        ]
        a = article(
            "fr",
            [line(90, fr), line(140, en), line(300, "Corps du texte")],
            ocr={1: {"w": 600, "h": 800, "unified": blocks}},
        )
        rows = a.lines(1)
        paired = {("fr", "abstract"): (fr, rows[:1]), ("en", "abstract"): (en, rows[1:2])}
        fixed, evidence = _verified_formula(a, paired)
        self.assertIn("Na₂⁄₃Li₁⁄₃Mn₄⁄₃O₂", fixed["fr", "abstract"][0])
        self.assertEqual(token, evidence["formula"])
        self.assertEqual(300, evidence["body"]["box"][1])
        blocks[0]["main_text"] = fr.replace(flat, token.replace("1/3", "1/2"))
        self.assertIsNone(_verified_formula(a, paired))
        blocks[0]["main_text"] = fr.replace(flat, token)
        blocks.pop()
        self.assertIsNone(_verified_formula(a, paired))

    def test_excerpt_suffix_only_establishes_absence_for_a_complete_signed_article(self):
        for end, pages, expected in (("P.M.", "88", True), ("P.M.", "88-89", False), ("P.C.", "88", False)):
            a = article(
                "fr",
                [line(70, "To cite this version: Les écoles, pp.88.")],
                [
                    line(58, "Les écoles", size=23),
                    line(135, "(résumé)", size=16),
                    line(200, "par Pierre MARTIN", size=14),
                    line(345, FR + " " + BODY),
                    line(560, BODY),
                    line(666, end),
                    line(760, "88"),
                ],
                ocr={
                    1: {},
                    2: {
                        "w": 600,
                        "h": 800,
                        "unified": [{"box": [10, 120, 300, 150], "main_text": "(résumé)"}],
                    },
                },
            )
            m = {"pages": {"value": pages}, "authors": [{"name": "P. Martin"}]}
            apply(a, m)
            self.assertIsNone(m["abstract"]["value"])
            self.assertEqual(expected, "abstract" in a.absences)
            self.assertEqual(not expected, "abstract" in a.flags)

    def test_pt_main_and_translations_use_declared_labels(self):
        a = article(
            "pt",
            [
                line(80, "Resumo: " + PT),
                line(110, "Palavras-chave: Educação. Ensino superior. Pesquisa de campo."),
                line(140, "Resumen: " + ES),
                line(170, "Palabras clave: educación; escuela; familias."),
                line(200, "Abstract: " + EN),
                line(230, "Key words: Schools; Families; Academic performance."),
                line(260, "Introdução"),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(PT, m["abstract"]["value"])
        self.assertEqual(EN, m["abstract_en"]["value"])
        self.assertEqual(["Educação", "Ensino superior", "Pesquisa de campo"], m["keywords"])
        self.assertEqual(["Schools", "Families", "Academic performance"], m["keywords_en"])
        self.assertEqual(len(m["keywords_lines"]), 2)
        self.assertFalse(a.absences or a.flags)

    def test_fr_tail_preserves_page_evidence(self):
        a = article(
            "fr",
            [line(300, BODY)],
            [line(80, "Bibliographie")],
            [
                line(100, "LE RÔLE DES ÉCOLES (Résumé)"),
                line(122, FR),
                line(152, "écoles / échanges / éducation"),
                line(200, "Summary"),
                line(222, EN),
                line(258, "Keywords: schools, families, exchanges."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(FR, m["abstract"]["value"])
        self.assertEqual(3, a.evidence["abstract"]["page"])
        self.assertEqual(["écoles", "échanges", "éducation"], m["keywords"])
        self.assertEqual(EN, m["abstract_en"]["value"])
        self.assertEqual(["schools", "families", "exchanges"], m["keywords_en"])

    def test_continuation_ignores_running_header_and_correspondence(self):
        a = article(
            "pt",
            [
                line(606, "Resumo"),
                line(
                    626,
                    "Este artigo examina a importância da participação das famílias e",
                ),
                line(688, "* https://orcid.org/0000-0000"),
            ],
            [
                line(20, "Revista de Educação"),
                line(82, "da comunidade local na educação das crianças."),
                line(108, "Palavras-chave: educação, escola, família."),
                line(155, "Introdução"),
                line(170, PT),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(
            "Este artigo examina a importância da participação das famílias e "
            "da comunidade local na educação das crianças.",
            m["abstract"]["value"],
        )
        self.assertEqual((1, 2), tuple(a.evidence["abstract"][k] for k in ("page", "page_end")))
        self.assertEqual(["educação", "escola", "família"], m["keywords"])

    def test_fr_shared_heading_divides_translations(self):
        a = article(
            "fr",
            [
                line(85, "RÉSUMÉS"),
                line(105, FR),
                line(124, EN),
                line(150, "INDEX"),
                line(170, "Mots-clés : écoles, échanges, parents"),
                line(196, "Keywords: schools, exchanges, parents"),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(FR, m["abstract"]["value"])
        self.assertEqual(EN, m["abstract_en"]["value"])
        self.assertEqual(["écoles", "échanges", "parents"], m["keywords"])

    def test_fr_ocr_fused_rubrics(self):
        a = article(
            "fr",
            [],
            ocr={
                1: {
                    "w": 600,
                    "h": 800,
                    "unified": [
                        {
                            "box": [60, 60, 530, 175],
                            "uid": "source",
                            "main_text": "Reçu le 31 mai. Résumé. — "
                            + FR
                            + " Mots-clés : école, famille, projet.",
                        },
                    ],
                }
            },
        )
        m = {}
        apply(a, m)
        self.assertEqual(FR, m["abstract"]["value"])
        self.assertEqual("source", m["abstract"]["uid"])
        self.assertEqual(["école", "famille", "projet"], m["keywords"])

    def test_geometric_sidebar_is_independent_of_main_column(self):
        a = article(
            "pt",
            [
                line(100, "Resumo", 200, 245),
                line(100, "Descritores", 30, 98),
                line(112, "Educação;", 30, 98),
                line(112, PT[: PT.index("e a formação")], 200, 565),
                line(125, "Formação;", 30, 98),
                line(125, PT[PT.index("e a formação") :], 200, 565),
                line(138, "Brasil.", 30, 98),
                line(180, "Introdução"),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(PT, m["abstract"]["value"])
        self.assertEqual(["Educação", "Formação", "Brasil"], m["keywords"])

    def test_unmarked_paragraph_must_be_bounded(self):
        a = article(
            "fr",
            [
                line(45, "Les écoles et les familles", size=17),
                line(95, FR),
                line(109, "Mots clés : écoles, échanges, éducation."),
                line(150, "Introduction"),
                line(166, BODY),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(FR, m["abstract"]["value"])
        self.assertEqual(["écoles", "échanges", "éducation"], m["keywords"])

    def test_body_mentions_and_english_translation_are_not_local_fields(self):
        a = article(
            "fr",
            [
                line(98, "Abstract: " + EN),
                line(130, "Keywords: education, families."),
                line(170, "Introduction"),
                line(190, BODY),
                line(
                    210,
                    "Ce thème ne se résume pas au projet inscrit dans les mots clés des auteurs.",
                ),
            ],
        )
        m = {"abstract": {"value": BODY}, "keywords": ["education", "families"]}
        apply(a, m)
        self.assertIsNone(m["abstract"]["value"])
        self.assertEqual([], m["keywords"])
        self.assertEqual({"abstract", "keywords"}, set(a.absences))
        self.assertEqual(EN, m["abstract_en"]["value"])
        self.assertTrue(a.absences["abstract"]["pages"])

    def test_empty_or_damaged_layer_never_proves_nonpublication(self):
        for page in (
            [],
            [line(100, "RÉSUMÉ"), line(124, "\x03" * 165), line(140, "Mots-clés :")],
        ):
            with self.subTest(page=page):
                a = article("fr", page)
                m = {}
                apply(a, m)
                self.assertFalse(a.absences)
                self.assertEqual({"abstract", "keywords"}, set(a.flags))

    def test_label_without_value_needs_review(self):
        a = article(
            "pt",
            [
                line(90, "Resumo"),
                line(111, "Palavras-chave:"),
                line(147, "Introdução"),
                line(163, PT + " " + PT),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual({"abstract", "keywords"}, set(a.flags))
        self.assertFalse(a.absences)
        self.assertIsNone(m["abstract"]["value"])
        self.assertFalse(m["keywords"])

    def test_article_start_excludes_foreword_in_collected_issue(self):
        a = article("fr", [line(80, "Résumé: " + BODY)], [line(85, "Résumé: " + FR)])
        a.article_start = 2
        m = {}
        apply(a, m)
        self.assertEqual(FR, m["abstract"]["value"])
        self.assertEqual(2, a.evidence["abstract"]["page"])

    def test_missing_label_in_main_language_does_not_promote_spanish_translation(self):
        a = article(
            "pt",
            [
                line(50, "Resumen: " + ES),
                line(90, "Palabras clave: educación, proyecto."),
                line(130, "Introdução"),
                line(150, " ".join([PT] * 8)),
            ],
        )
        m = {}
        apply(a, m)
        self.assertIsNone(m["abstract"]["value"])
        self.assertEqual([], m["keywords"])
        self.assertEqual({"abstract", "keywords"}, set(a.absences))

    def test_actual_spanish_article_keeps_printed_summary(self):
        a = article(
            "pt",
            [
                line(50, "Resumen: " + ES),
                line(90, "Palabras clave: educación, proyecto."),
                line(125, "Abstract: " + EN),
                line(165, "Keywords: education, project."),
                line(214, " ".join([ES] * 8)),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(ES, m["abstract"]["value"])
        self.assertEqual(["educación", "proyecto"], m["keywords"])
        self.assertIn("_es_", a.evidence["abstract"]["rule"])

    def test_multiple_papers_are_flagged_without_mixing_bands(self):
        a = article(
            "pt",
            [
                line(50, "Resumo: " + PT),
                line(86, "Palavras-chave: Brasil, economia."),
                line(213, "Resumo: " + PT),
                line(247, "Palavras-chave: França, sociedade."),
            ],
            [
                line(60, "Resumo: " + PT),
                line(100, "Palavras-chave: educação, arte."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual({"abstract", "keywords"}, set(a.flags))
        self.assertFalse(a.absences or m["keywords"] or m["abstract"]["value"])

    def test_thesis_collection_requires_both_printed_title_and_author(self):
        title = "Efeito das diferenças regionais na educação"
        full = "Objetivo: " + PT + " Material e métodos: " + PT + " Resultados: " + PT
        first = [
            line(42, "Palavras-chave: Banco, Crédito."),
            line(87, "Resumo de Tese", 463, 554),
            line(121, title, size=16),
            line(148, "Tese de Doutorado apresentada em 2005."),
            line(174, "Autor: Ana Castro"),
            line(212, "Objetivo: " + PT, 52, 273),
            line(230, "Material e métodos: " + PT, 52, 273),
            line(213, "Resultados: " + PT, 316, 552),
            line(249, "Palavras-chave: Ensino. Escolas. Formação.", 316, 552),
            line(299, "Resumo de Tese", 463, 554),
            line(328, "Um tema diferente", size=16),
        ]
        last = [line(83, "Palavras-chave: Proteção, Investimento.")]
        for candidate, author, correct in (
            (title, "Ana Castro", True),
            (title, "Ana Silva", False),
            ("Educação infantil", "Ana Castro", False),
        ):
            with self.subTest(candidate=candidate, author=author):
                a = article("pt", first, last)
                m = {"title": {"value": candidate}, "authors": [{"name": author}]}
                apply(a, m)
                if correct:
                    self.assertEqual(full, m["abstract"]["value"])
                    self.assertEqual(["Ensino", "Escolas", "Formação"], m["keywords"])
                    self.assertIn("matched_thesis", a.evidence["abstract"]["rule"])
                    self.assertFalse(a.flags)
                else:
                    self.assertEqual({"abstract", "keywords"}, set(a.flags))
                    self.assertFalse(m["abstract"]["value"] or m["keywords"])

    def test_review_form_does_not_indicate_a_printed_abstract(self):
        a = article(
            "pt",
            [line(98, PT + " " + PT)],
            [
                line(132, "Título"),
                line(155, "Resumo", block=9),
                line(166, "Está bem estruturado?", block=9),
                line(177, "Tem coerência?", block=9),
                line(188, "Tamanho está adequado?", block=9),
                line(207, "Introdução"),
            ],
        )
        m = {}
        apply(a, m)
        self.assertIsNone(m["abstract"]["value"])
        self.assertEqual("pt_review_checklist", a.absences["abstract"]["rule"])
        self.assertNotIn("abstract", a.flags)

    def test_fr_detached_labels_and_terms_in_left_margin(self):
        a = article(
            "fr",
            [
                line(100, "RÉSUMÉ", 35, 87),
                line(103, FR[: FR.index("familles")], 175, 559),
                line(118, "Écoles,", 35, 75),
                line(118, FR[FR.index("familles") : FR.index("Les résultats")], 175, 559),
                line(130, "Familles.", 35, 113),
                line(130, FR[FR.index("Les résultats") :], 175, 559),
                line(145, "Summary", 35, 97),
                line(145, EN, 175, 559),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(FR, m["abstract"]["value"])
        self.assertEqual(EN, m["abstract_en"]["value"])
        self.assertEqual(["Écoles", "Familles"], m["keywords"])

    def test_pt_period_keywords_and_unlabelled_inline_terms(self):
        a = article(
            "pt",
            [
                line(70, "RESUMO " + PT + " Ensino; Formação; Educação."),
                line(124, "Abstract: " + EN + " Keywords: Schools; Parents; Families."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(PT, m["abstract"]["value"])
        self.assertEqual(["Ensino", "Formação", "Educação"], m["keywords"])
        self.assertEqual(["Schools", "Parents", "Families"], m["keywords_en"])

    def test_fr_keyword_label_can_fall_on_previous_page(self):
        a = article(
            "fr",
            [line(710, "Résumé : " + FR), line(749, "Mots clés :")],
            [
                line(29, "Revue 2010"),
                line(90, "enseignement, économie, société."),
                line(135, "Introduction"),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(["enseignement", "économie", "société"], m["keywords"])
        self.assertEqual(2, a.evidence["keywords"]["page"])

    def test_fr_label_on_english_content_is_not_french_abstract(self):
        a = article("fr", [line(90, "Résumé : " + EN)])
        m = {}
        apply(a, m)
        self.assertFalse(m["abstract"]["value"])
        self.assertIn("abstract", a.flags)
        self.assertEqual(EN, m["abstract_en"]["value"])

    def test_sole_english_passage_needs_two_agreeing_readings(self):
        text = "Résumé. " + EN + " " + EN
        for second, agree in ((text, True), ("Résumé.", False)):
            with self.subTest(agree=agree):
                a = article(
                    "fr",
                    [line(80, text)],
                    ocr={
                        1: {
                            "w": 600,
                            "h": 800,
                            "unified": [
                                {
                                    "box": [60, 80, 530, 185],
                                    "uid": "source",
                                    "main_text": second,
                                },
                            ],
                        }
                    },
                )
                m = {}
                apply(a, m)
                self.assertIsNone(m["abstract"]["value"])
                self.assertEqual(EN + " " + EN, m["abstract_en"]["value"])
                if agree:
                    self.assertEqual("fr_english_under_resume", a.absences["abstract"]["rule"])
                else:
                    self.assertIn("abstract", a.flags)

    def test_detached_issue_index_cannot_prove_nonpublication(self):
        for entry, page, before in (
            ("Résumés (français, anglais). 311", "311", False),
            ("125. Cahiers. 171. Biolines. Résumés. 189. Abonnement.", "171", True),
        ):
            with self.subTest(entry=entry):
                pages = [[line(113, FR + " " + FR)], [line(565, entry)]]
                a = article("fr", *(pages[::-1] if before else pages))
                if before:
                    a.article_start = 2
                m = {"pages": {"value": "65-81"}}
                apply(a, m)
                self.assertFalse(m["abstract"]["value"])
                self.assertNotIn("abstract", a.absences)
                self.assertIn(page, a.flags["abstract"])

    def test_cover_and_image_alone_cannot_prove_nonpublication(self):
        a = article(
            "fr",
            [line(95, "To cite this version: " + FR)],
            [],
            ocr={
                1: {},
                2: {
                    "w": 600,
                    "h": 800,
                    "unified": [
                        {"type": "Picture", "box": [25, 25, 550, 730], "main_text": ""},
                    ],
                },
            },
        )
        apply(a, {})
        self.assertFalse(a.absences)
        for field in ("abstract", "keywords"):
            self.assertIn("图像", a.flags[field])

    def test_summary_is_part_of_title_not_an_independent_section(self):
        a = article(
            "fr",
            [
                line(89, "La politique territoriale en France", size=22),
                line(127, "(résumé)", 402, 511, size=17),
                line(162, "par Jean MARTIN", 333, 512),
                line(214, BODY + " " + BODY),
            ],
        )
        m = {}
        apply(a, m)
        self.assertFalse(m["abstract"]["value"])
        self.assertIn("abstract", a.flags)

    def test_collected_abstracts_require_same_pdf_citation(self):
        a = article(
            "fr",
            [
                line(260, "Les échanges scolaires et les familles", size=16),
                line(301, "Alice Martin", size=14),
                line(341, "To cite this version:"),
                line(399, "Alice Martin. Les échanges scolaires et les familles."),
            ],
            [
                line(80, "RÉSUMÉS"),
                line(114, BODY),
                line(165, "Alice Martin", block=3),
                line(184, "Les échanges scolaires et les familles", block=3),
                line(206, FR + " " + FR, block=4),
            ],
            [
                line(76, "RÉSUMÉS"),
                line(128, "Alice Martin", block=6),
                line(149, "School exchanges and families", block=6),
                line(173, EN + " " + EN, block=7),
            ],
            [
                line(83, "RÉSUMÉS"),
                line(112, BODY),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(FR + " " + FR, m["abstract"]["value"])
        self.assertEqual(EN + " " + EN, m["abstract_en"]["value"])
        self.assertEqual(2, a.evidence["abstract"]["page"])
        self.assertEqual(3, a.evidence["abstract_en"]["page"])

    def test_english_rubric_with_local_terms_keeps_the_real_translation(self):
        a = article(
            "pt",
            [
                line(125, "Resumo: " + PT),
                line(
                    225,
                    "Index terms: Plantas. Técnicas de cultivo. Adubação. Produção.",
                ),
            ],
            [
                line(78, "Summary: " + EN),
                line(177, "Index terms: Plants. Cultivation. Fertilization. Production."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(["Plantas", "Técnicas de cultivo", "Adubação", "Produção"], m["keywords"])
        self.assertEqual(["Plants", "Cultivation", "Fertilization", "Production"], m["keywords_en"])
        self.assertEqual(2, a.evidence["keywords_en"]["page"])

    def test_french_terms_under_english_heading_require_language_evidence(self):
        for words, local in (
            ("Écologie; littérature orale; théâtres.", True),
            ("English poetry; music; schools.", False),
        ):
            with self.subTest(words=words):
                a = article("fr", [line(80, "Résumé: " + FR), line(152, "Keywords: " + words)])
                m = {}
                apply(a, m)
                self.assertEqual(local, bool(m["keywords"]))
                self.assertEqual(not local, bool(m["keywords_en"]))

    def test_unmarked_bilingual_lead_after_classification(self):
        a = article(
            "pt",
            [
                line(65, "Economia da educação", size=19),
                line(113, "João da Costa"),
                line(
                    155,
                    "Keywords: Sistema educacional; Educação; Técnicas de avaliação.",
                ),
                line(176, "JEL Code: I21; I22."),
                line(204, "A análise foi feita no Brasil.", block=4),
                line(217, PT, block=4),
                line(230, "Este trabalho apresenta os efeitos para as escolas.", block=4),
                line(257, "The analysis was carried out in Brazil.", block=5),
                line(270, EN, block=5),
                line(283, "The paper shows the effects on schools.", block=5),
                line(327, "1. INTRODUÇÃO", size=14),
                line(358, PT),
            ],
        )
        m = {}
        apply(a, m)
        self.assertTrue(m["abstract"]["value"].startswith("A análise"))
        self.assertTrue(m["abstract_en"]["value"].endswith("effects on schools."))
        self.assertNotIn("INTRODUÇÃO", m["abstract_en"]["value"])
        self.assertIn("bilingual", a.evidence["abstract"]["rule"])
        self.assertFalse(m["keywords_en"])

    def test_repository_cover_and_bilingual_body_columns_are_not_abstracts(self):
        left = [line(197 + i * 12, FR, 56, 284, block=1) for i in range(3)]
        right = [line(197 + i * 12, EN, 312, 562, block=2) for i in range(3)]
        a = article("fr", [line(170, "To cite this version:"), *left, *right], left + right)
        m = {}
        apply(a, m)
        self.assertFalse(m["abstract"]["value"] or m["abstract_en"]["value"])

    def test_bilingual_unmarked_pairs_with_two_equivalences_are_terms(self):
        a = article(
            "fr",
            [
                line(95, "Résumé — " + FR),
                line(130, "Arbor = arbre / Folium = feuille"),
                line(176, "Summary — " + EN),
                line(202, "Arbor = tree / Folium = leaf"),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(["Arbor = arbre", "Folium = feuille"], m["keywords"])
        self.assertEqual(["Arbor = tree", "Folium = leaf"], m["keywords_en"])

    def test_single_slash_in_a_sentence_is_not_a_keyword_list(self):
        a = article(
            "fr",
            [
                line(95, "Résumé — " + FR),
                line(115, "Le sujet dépend de la motivation des parents / des enfants."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertFalse(m["keywords"])

    def test_repository_links_in_references_do_not_mask_a_real_abstract(self):
        a = article(
            "pt",
            [
                line(80, "Referências"),
                line(124, "abstract=123456."),
                line(140, "38. A. Silva (2019). " + EN),
                line(230, "summary?doi=10.1000/12"),
            ],
            [
                line(83, "Abstract"),
                line(118, EN),
                line(154, "Keywords: pupils, schools."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(EN, m["abstract_en"]["value"])
        self.assertEqual(2, a.evidence["abstract_en"]["page"])

    def test_foreign_abstract_heading_does_not_turn_german_into_english(self):
        a = article(
            "fr",
            [
                line(107, "Résumé — " + FR),
                line(142, "Abstract"),
                line(
                    169,
                    "Die Schule und die Stadt sind mit dem Gebiet und den Eltern der Kinder verbunden. "
                    "Die Wahl der Schule ist auch ein Teil der Politik und der Kultur der Gesellschaft.",
                ),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(FR, m["abstract"]["value"])
        self.assertFalse(m["abstract_en"]["value"])

    def test_abstracts_index_in_english_can_introduce_french_content(self):
        a = article(
            "fr",
            [line(80, BODY)],
            [
                line(105, "ABSTRACTS", size=15),
                line(145, FR),
                line(169, FR),
                line(215, "INDEX"),
                line(238, "Mots-clés: écoles, parents, enfants."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(FR + " " + FR, m["abstract"]["value"])
        self.assertFalse(m["abstract_en"]["value"])

    def test_explicit_english_summary_stops_before_french_main_text(self):
        a = article(
            "fr",
            [
                line(84, "Abstract: " + EN + " " + EN),
                line(104, FR + " " + FR),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(EN + " " + EN, m["abstract_en"]["value"])

    def test_english_passage_with_french_caption_keeps_the_only_english_term_list(self):
        title = "Résumé: " + EN + " " + EN
        labels = "Mots-clés: schools, academic performance, children"
        a = article(
            "fr",
            [line(70, title), line(230, labels)],
            ocr={
                1: {
                    "w": 600,
                    "h": 800,
                    "unified": [
                        {"box": [60, 70, 530, 190], "main_text": title},
                        {"box": [60, 230, 530, 250], "main_text": labels},
                    ],
                }
            },
        )
        m = {}
        apply(a, m)
        self.assertEqual(["schools", "academic performance", "children"], m["keywords_en"])
        self.assertFalse(m["keywords"])
        self.assertIn("keywords", a.absences)
        self.assertEqual(EN + " " + EN, m["abstract_en"]["value"])

    def test_foreign_keywords_do_not_convert_a_french_abstract_to_english(self):
        a = article(
            "fr",
            [
                line(75, "Résumé: " + FR),
                line(139, "Mots-clés: écoles, parents, familles."),
                line(186, "Abstract: " + EN),
                line(234, "Keywords: schools, parents, families."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertEqual(["écoles", "parents", "familles"], m["keywords"])
        self.assertEqual(["schools", "parents", "families"], m["keywords_en"])

    def test_english_abstract_continues_after_author_notes(self):
        a = article(
            "pt",
            [
                line(542, "Abstract: " + EN + " More than half of the families"),
                line(562, "1Escola de Educação, Universidade Nacional", size=7),
            ],
            [
                line(20, "Author names", size=8),
                line(
                    85,
                    "were found to be involved in the different activities of the school.",
                ),
                line(116, "Keywords: education; children; families."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertIn("families were found", m["abstract_en"]["value"])
        self.assertNotIn("Escola", m["abstract_en"]["value"])
        self.assertEqual(2, a.evidence["abstract_en"]["page_end"])

    def test_unrelated_printed_translation_is_preserved_for_review(self):
        a = article(
            "pt",
            [
                line(
                    90,
                    "Resumo: " + PT + " A qualidade da nutrição e a transmissão das doenças respiratórias.",
                ),
                line(132, "Palavras-chave: Nutrição; Qualidade; Transmissão."),
                line(171, "Abstract: Objective: " + " ".join([EN] * 4)),
                line(206, "Keywords: nutrition; quality; transmission."),
            ],
        )
        m = {}
        apply(a, m)
        self.assertIn("abstract_en", a.flags)
        self.assertTrue(m["abstract_en"]["value"].startswith("Objective:"))
        self.assertFalse(a.absences)


if __name__ == "__main__":
    unittest.main()
