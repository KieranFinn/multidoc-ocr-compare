"""Separately printed title bands, article boundaries and negative examples."""

import tempfile
import unittest
from pathlib import Path

from layoutx.latin import french, headings, translations
from layoutx.ru.source import Article


def line(y, text, size=14, *, block=None, bold=True):
    return [40, y, 510, y + size, size, 16 if bold else 0, block if block is not None else int(y), text]


def article(*pages, lang="pt"):
    a = Article({"sha256": "0" * 64, "pages": [{"w": 600, "h": 800, "lines": page} for page in pages]}, ".")
    a._ocr = {p: {} for p in range(1, len(pages) + 1)}
    a.language = a.profile = lang
    a.title_rows = a.lines(1)[:1]
    return a


def _parallel(article, lines):
    box = [35, 30, 565, 370]
    readings = [{"box": [40, y, 520, y + 14], "text": s} for y, s in lines]
    article._ocr[1] = {
        "w": 600,
        "h": 800,
        "unified": [
            {
                "box": box,
                "uid": "u0",
                "main_text": " ".join(s for _, s in lines),
                "members": {"a": readings, "b": [{**r, "text": r["text"].lstrip("# ")} for r in readings]},
            }
        ],
    }


_CASES_TEST_TITLE_REJECTS_NON_HEADING_EVIDENCE = [
        "PACS.07.20.Ym - Other thermal instruments and systems",
        "Distributed under a Creative Commons CC BY license",
        "This study investigates learning in primary schools.",
        "Palavras-chave: forest; analysis; children",
        "Mots-clés : Forest management and design",
        "Descritores: Risk factors and public health",
        "Law and the modern world, Journal of Teaching",
        "The study of language in the second grade, 2023. – New aspects",
        "To appear in: Journal of Teaching",
    ]

_CASES_TEST_SEPARATORS_ATTESTED_IN_BOTH_PRINTED_LAYERS = [
        (
            "Le10e anniversaire du prix annuel",
            "LE 10E ANNIVERSAIRE DU PRIX ANNUEL",
            "Le 10e anniversaire du prix annuel",
        ),
        (
            "Deux solutions en France et en Espagne:",
            "Deux solutions : en France et en Espagne",
            "Deux solutions : en France et en Espagne",
        ),
    ]


class LatinHeadingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_spacing_uses_two_distinct_gaps_and_the_same_letters(self):
        text = "A B C D E F G H"
        rows = [
            (i * 7 + (9 if i >= 4 else 0), 0, i * 7 + 5 + (9 if i >= 4 else 0), 10, t)
            for i, t in enumerate(text.split())
        ]
        assert headings._spaced(rows, text, 7) == "ABCD EFGH"
        assert headings._spaced(rows, text + " I", 7) is None
        assert (
            headings._spaced([(i * 7, 0, i * 7 + 5, 10, t) for i, t in enumerate(text.split())], text, 7) is None
        )

    def test_rejoin_only_attested_words_and_keep_intentional_hyphens(self):
        text = "O med o de cair e o debate on-line"
        body = "O medo de cair, medo de andar, medo ao sair de casa. O debate online online online online."
        a = article([line(40, text), line(190, body, 10)])
        m = {"title": {"value": text}}
        headings.apply(a, m)
        assert m["title"]["value"] == "O medo de cair e o debate on-line"
        assert a.evidence["title"]["before"] == text
        other = article([line(60, text), line(250, "medo não se repete")])
        m = {"title": {"value": text}}
        headings.apply(other, m)
        assert m["title"]["value"] == text

    def test_accents_require_independent_spelling_not_just_an_ocr_guess(self):
        text = "Genero e educacao musical"
        a = article([line(40, text)])
        a._ocr[1] = {
            "w": 600,
            "h": 800,
            "unified": [
                {"box": [40, 45, 500, 96], "main_text": "Gënero e educação musical"},
                {"box": [40, 178, 500, 380], "main_text": "Gênero. Debate sobre gênero e educacao musical."},
            ],
        }
        m = {"title": {"value": text}}
        headings.apply(a, m)
        assert m["title"]["value"] == "Gênero e educacao musical"

    def test_three_languages_in_one_block_do_not_bleed_into_the_translation(self):
        title = "Medo de cair e frequência de quedas"
        en = "Fear of falling and risk of falls"
        es = "Miedo de caer y riesgo de caídas"
        a = article([line(58, title), line(82, en, 12, block=15), line(98, es, 12, block=15)])
        _parallel(a, [(58, "# " + title), (82, en + "\n" + es)])
        m = {"title": {"value": title}}
        translations.apply(a, m)
        assert m["title_en"]["value"] == en
        assert m["title_en"]["box"][1] == 82

    def test_affiliation_after_a_title_is_not_a_parallel_heading(self):
        title = "La gouvernance et les institutions publiques"
        org = "Academy of Agriculture, City of London"
        a = article([line(58, title), line(82, org)], lang="fr")
        _parallel(a, [(58, "# " + title), (82, org)])
        m = {"title": {"value": title}, "affiliations": [org]}
        translations.apply(a, m)
        assert not (m.get("title_en") or {}).get("value")

    def test_styled_english_title_keeps_subtitle_and_entire_first_sentence(self):
        title = "Répartition des nutriments dans un sol brun. Conséquences pour la fertilité à long terme"
        en = "Nutrient distribution in the soil. Consequences for long-term fertility"
        body = "The study examines the effect of weather on the soil in the region and the changes of nutrients in both seasons."
        a = article([line(56, title), line(132, "Summary — " + en + ". " + body, 10)], lang="fr")
        _parallel(a, [(132, "**Summary — " + en + ".** " + body)])
        m = {"title": {"value": title}, "abstract_en": {"value": en + ". " + body, "page": 1}}
        translations.apply(a, m)
        assert m["title_en"]["value"] == en
        assert m["abstract_en"]["value"] == body

    def test_unlabelled_opening_sentence_is_not_trimmed_as_a_title(self):
        first = "The coast is a region of outstanding natural beauty."
        body = "The study examines the effect of weather on the soil in the region and the changes of nutrients in both seasons."
        a = article([line(80, "Abstract"), line(120, first + " " + body, 10)], lang="fr")
        m = {"title": {"value": "Une région naturelle"}, "abstract_en": {"value": first + " " + body, "page": 1}}
        translations.apply(a, m)
        assert m["abstract_en"]["value"] == first + " " + body

    def test_continuation_needs_same_block_and_same_size(self):
        title = "Florestas tropicais em Porto Alegre,"
        for block, size, expected in [(5, 14, title + " RS"), (12, 14, title), (5, 9, title)]:
            a = article([line(90, title, block=5), line(107, "RS", size, block=block)])
            m = {"title": {"value": title}}
            headings.apply(a, m)
            assert m["title"]["value"] == expected

    def test_raised_footnotes_do_not_remove_a_real_number(self):
        a = article([line(100, "Localização de florestas urbanas1,2")])
        a.pages[0]["superscripts"] = {"0": ("1,2", "Localização de florestas urbanas")}
        a._lines.clear()
        a.title_rows = a.lines(1)
        m = {"title": {"value": "Localização de florestas urbanas1,"}}
        headings.apply(a, m)
        assert m["title"]["value"] == "Localização de florestas urbanas"
        b = article([line(120, "A prevenção do diabetes tipo 2")])
        m = {"title": {"value": b.first[0].text}}
        headings.apply(b, m)
        assert m["title"]["value"].endswith("tipo 2")

    def test_journal_url_and_archive_instruction_are_not_english_fields(self):
        a = article(
            [line(57, "To cite this version: HAL Id: example"), line(100, "The French Journal of Health")],
            [line(80, "Santé et politiques publiques"), line(129, "Résumé")],
            lang="fr",
        )
        a.article_start = 2
        m = {
            "title": {"value": "Santé et politiques publiques"},
            "title_en": {"value": a.first[0].text},
            "journal": {"value": "Santé Publique"},
            "journal_en": {"value": "www.example.com"},
        }
        translations.apply(a, m)
        assert not m["title_en"]["value"] and not m["journal_en"]["value"]
        assert not a.absences and not a.flags

    def test_binding_continuation_and_bilingual_end_summary(self):
        title = "A relevância da análise contábil para empresas familiares"
        a = article(
            [line(90, title)],
            [
                line(110, "THE RELEVANCE OF ACCOUNTING"),
                line(132, "ANALYSIS FOR FAMILY BUSINESSES"),
                line(180, "Abstract: This paper examines the impact of a new law.", 10, bold=False),
            ],
        )
        m = {
            "title": {"value": title},
            "abstract_en": {"page": 2, "value": "This paper examines the impact of a new law."},
        }
        translations.apply(a, m)
        assert m["title_en"]["value"] == "THE RELEVANCE OF ACCOUNTING ANALYSIS FOR FAMILY BUSINESSES"
        assert a.evidence["title_en"]["page"] == 2

    def test_title_rejects_non_heading_evidence(self):
        for _case_index, bad in enumerate(_CASES_TEST_TITLE_REJECTS_NON_HEADING_EVIDENCE):
            with self.subTest(bad=bad):
                a = article([line(80, "Une recherche sur les enfants"), line(124, bad), line(174, "Abstract")], lang="fr")
                m = {"title": {"value": a.first[0].text}, "abstract_en": {"page": 1, "value": "English content."}}
                translations.apply(a, m)
                assert not (m.get("title_en") or {}).get("value")

    def test_split_deposit_title_requires_both_bands_in_body(self):
        primary = "Les politiques de gestion des forêts"
        english = "Forest management policies in France"
        title = primary + " " + english + " Par"
        a = article([line(40, title)], [line(80, primary), line(114, english), line(160, "Par", 10)], lang="fr")
        m = {}
        french._display_title(a, m, title, a.first)
        translations.apply(a, m)
        assert m["title"]["value"] == primary
        assert m["title_en"]["value"] == english
        assert m["title_en"]["page"] == 2
        b = article([line(40, title)], [line(80, primary)], lang="fr")
        french._display_title(b, m, title, b.first)
        assert m["title"]["value"] == title

    def test_cover_ending_in_preposition_uses_body_before_byline(self):
        title = "LA REPRÉSENTATION DES VILLES DANS UNE ŒUVRE DE"
        a = article(
            [line(40, title)],
            [line(60, title), line(83, "AMINA ROUX"), line(117, "Par", 12), line(142, "JACQUES BLANC", 12)],
            lang="fr",
        )
        m = {}
        french._display_title(a, m, title, a.first)
        assert m["title"]["value"] == title + " AMINA ROUX"

    def test_citation_tail_excluded_without_trimming_book_reviews(self):
        article_title = "Historicité des correspondances scientifiques"
        a = article(
            [line(30, "HAL Id: hal-000000")], [line(47, article_title, 20), line(80, "Jane Gray", 12)], lang="fr"
        )
        a.article_start = 2
        m = {"title": {"value": article_title + ", Science, 2021, n° 152."}}
        headings.apply(a, m)
        assert m["title"]["value"] == article_title
        review = "Études sur la ville. Paris, 2021, 342 p."
        m["title"] = {"value": review}
        headings.apply(a, m)
        assert m["title"]["value"] == review

    def test_subtitle_requires_a_matching_end_in_two_independent_readings(self):
        primary = "Risco cardiológico na população brasileira:"
        suffix = "Estudo de um grupo de adultos"
        full = primary + " " + suffix
        a = article([line(62, primary, 16), line(81, suffix, 16), line(118, "Clara Pinto", 11)])
        _parallel(a, [(62, full)])
        m = {"title": {"value": primary}}
        headings.apply(a, m)
        assert m["title"]["value"] == full
        a._ocr[1]["unified"][0]["members"].pop("b")
        m = {"title": {"value": primary}}
        headings.apply(a, m)
        assert m["title"]["value"] == primary

    def test_do_not_extend_a_title_into_the_names_on_the_next_line(self):
        title = "Matières et méthodes de classification"
        author = "Claire Benoit"
        a = article([line(65, title, 24), line(95, author, 18), line(125, "Résumé", 10)], lang="fr")
        _parallel(a, [(65, title + " " + author)])
        m = {"title": {"value": title}, "authors": [{"name": author}]}
        headings.apply(a, m)
        assert m["title"]["value"] == title

    def test_cover_can_abbreviate_a_title_and_append_the_journal(self):
        lead = "Développement des activités"
        tail = "les perspectives de la mise en valeur des territoires"
        full = lead + " à la campagne : " + tail
        a = article([line(60, full, 17), line(97, "Claire Benoit", 10)], lang="fr")
        _parallel(a, [(60, full)])
        cover = lead + " AC : " + tail + ". Revue du tourisme, Paris, Vol. 3, pp 10-20.\x00"
        m = {"title": {"value": cover}}
        headings.apply(a, m)
        assert m["title"]["value"] == full
        m["title"] = {"value": cover.replace("territoires", "régions")}
        headings.apply(a, m)
        assert m["title"]["value"].endswith("\x00")

    def test_separators_attested_in_both_printed_layers(self):
        for _case_index, (cover, printed, expected) in enumerate(_CASES_TEST_SEPARATORS_ATTESTED_IN_BOTH_PRINTED_LAYERS):
            with self.subTest(cover=cover, printed=printed, expected=expected):
                a = article([line(50, printed, 17)], lang="fr")
                _parallel(a, [(50, printed)])
                m = {"title": {"value": cover}}
                headings.apply(a, m)
                assert m["title"]["value"] == expected
