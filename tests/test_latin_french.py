"""Regression cases for French article covers, original mastheads and printed pages."""

import unittest

from layoutx.latin.french import apply
from layoutx.ru.source import Article

TITLE = "Forêts, prairies et diversité végétale"
NAMES = "Éva Bourdon, Alain Delmas"
BODY = (
    "Les observations ont été conduites dans cinq départements français sur des parcelles "
    "forestières et agricoles. Les résultats sont présentés dans la deuxième partie."
)


def line(y, text, size=10, *, bold=False, x=45):
    return [x, y, x + 250, y + size, size, 16 if bold else 0, int(y), text]


def article(*pages):
    data = {"sha256": "0" * 64, "pages": [{"w": 600, "h": 800, "lines": lines} for lines in pages]}
    a = Article(data, ".")
    a._ocr = {p: {} for p in range(1, len(pages) + 1)}
    a.profile = a.language = "fr"
    return a


def cover(locator="2024, 12 (2), pp. 14-37.", *, names=NAMES, title=TITLE, ref_title=None):
    return [
        line(48, title, 17, bold=True),
        line(89, names, 13),
        line(180, "To cite this version :", 11, bold=True),
        line(215, f"{names}. {ref_title or title}. Revue de botanique, {locator}"),
        line(265, "HAL Id: hal-0987654321"),
        line(294, "Submitted on 15 Dec 2025"),
    ]


def ocr(a, page, text, y=25):
    a._ocr[page] = {
        "w": 600,
        "h": 800,
        "unified": [{"main_text": text, "box": [40, y, 560, y + 14], "uid": "proof"}],
    }


def extract(a, initial=None):
    m = {} if initial is None else initial
    assert apply(a, m)
    return {k: v.get("value") if isinstance(v, dict) else v for k, v in m.items()}


class FrenchCoverTests(unittest.TestCase):
    def test_missing_parenthesis_requires_two_independent_printed_headings(self):
        title = TITLE + " (Côte-d’Or"
        printed = [line(100, TITLE), line(125, "(Côte-d’Or)")]
        a = article(cover(title=title), printed, [line(56, title + ")")])
        self.assertEqual(title + ")", extract(a)["title"])
        self.assertEqual((2, 3), (a.evidence["title"]["page"], a.evidence["title"]["page_end"]))
        b = article(cover(title=title), printed + [line(170, title + ")")], [line(150, BODY)])
        self.assertEqual(title, extract(b)["title"])

    def test_cover_publication_and_person_locations(self):
        a = article(cover(), [line(150, "Éva BOURDON1*, Alain DELMAS2"), line(225, BODY)])
        first = a.first
        m = extract(a)
        self.assertEqual((TITLE, "Revue de botanique"), (m["title"], m["journal"]))
        self.assertEqual([2024, 12, 2, "14-37"], [m[k] for k in ("year", "volume", "issue", "pages")])
        self.assertEqual(["Éva Bourdon", "Alain Delmas"], [p["name"] for p in m["authors"]])
        self.assertEqual([["1", "*"], ["2"]], [p["markers"] for p in m["authors"]])
        self.assertEqual([2, 2], [p["page"] for p in m["authors"]])
        self.assertEqual([2, 2], [row.page for row in a.byline_rows])
        self.assertEqual(1, a.start)
        self.assertIs(first, a.first)
        self.assertFalse(a.absences or a.flags)

    def test_ocr_does_not_discard_repeated_star_markers(self):
        names = NAMES + ", Loïc Durand"
        a = article(cover(names=names), [line(130, names)])
        ocr(a, 2, "Éva BOURDON *, Alain DELMAS **, Loïc DURAND ***\n* Institut national", y=130)
        m = extract(a)
        self.assertEqual([["*"], ["**"], ["***"]], [p["markers"] for p in m["authors"]])
        self.assertTrue(all(p["uid"] == "proof" for p in m["authors"]))

    def test_ocr_institution_prefix_is_not_a_person_marker(self):
        a = article(cover(), [line(138, NAMES)])
        ocr(a, 2, "Éva BOURDON $ ^{1*} $, Alain DELMAS $ ^{1} $ INRA station", y=138)
        self.assertEqual([["1", "*"], []], [p["markers"] for p in extract(a)["authors"]])

    def test_affiliation_letters_and_leading_numbers_require_matching_org_labels(self):
        a = article(
            cover(),
            [
                line(148, "Éva Bourdona,b,*, Alain Delmasc"),
                line(176, "a Université de Paris"),
                line(194, "b Institut de botanique"),
                line(218, "c Laboratoire des sols"),
            ],
        )
        self.assertEqual([["a", "b", "*"], ["c"]], [p["markers"] for p in extract(a)["authors"]])
        b = article(
            cover(),
            [
                line(148, "1Éva Bourdon, 2*Alain Delmas"),
                line(176, "1Université de Paris"),
                line(194, "2Institut de botanique"),
            ],
        )
        self.assertEqual([["1"], ["2", "*"]], [p["markers"] for p in extract(b)["authors"]])
        c = article(cover(), [line(148, "Éva Bourdona, Alain Delmas"), line(176, BODY)])
        self.assertFalse(any(p["markers"] for p in extract(c)["authors"]))

    def test_supplement_and_letter_prefixed_pages(self):
        a = article(cover("2015, 21 (Suppl1), pp. S12–S19. ⟨10.1234/abc.25⟩"))
        m = extract(a)
        self.assertEqual((21, "Suppl1", "S12-S19"), (m["volume"], m["issue"], m["pages"]))

    def test_deposit_date_and_doi_suffix_are_never_publication_evidence(self):
        a = article(cover("À paraître. 10.12345/n.42.2024/7"), [line(120, BODY)])
        m = extract(a, {"year": {"value": 2025}, "issue": {"value": 7}, "pages": {"value": "1-2"}})
        self.assertIsNone(m["year"])
        self.assertIsNone(m["issue"])
        self.assertIsNone(m["pages"])
        self.assertEqual({"year", "volume", "issue", "pages"}, set(a.absences))
        self.assertIn("待刊", a.absences["year"]["reason"])

    def test_hal_number_qualified_by_printed_volume(self):
        a = article(cover("2018, 12, pp. 42-59."), [line(36, "Vol. 12 (2/3) printemps 2018")])
        m = extract(a)
        self.assertEqual((12, "2/3"), (m["volume"], m["issue"]))
        self.assertEqual(2, a.evidence["issue"]["page"])

    def test_explicit_reference_overrides_internal_counter(self):
        a = article(
            cover("2023."),
            [
                line(33, "Revue de botanique, Vol. 9, Fasc. 3, pp. 40–42."),
                line(250, BODY),
                line(760, "1"),
            ],
            [line(760, "2")],
            [line(760, "3")],
        )
        m = extract(a)
        self.assertEqual((9, 3, "40-42"), (m["volume"], m["issue"], m["pages"]))

    def test_unknown_citation_is_a_review_not_a_documented_absence(self):
        a = article(cover(ref_title="Une autre publication"), [line(160, BODY)])
        extract(a)
        self.assertIn("publication", a.flags)
        self.assertFalse(a.absences)

    def test_conflicting_original_masthead_keeps_review(self):
        a = article(cover(), [line(35, "Botanique, 2023, 12 (2), 14-37."), line(140, TITLE)])
        self.assertEqual(2023, extract(a)["year"])
        self.assertIn("2024", a.flags["year"])
        self.assertEqual("fr_original_imprint", a.evidence["year"]["rule"])

    def test_unrecognised_designation_is_not_marked_unprinted(self):
        a = article(cover("2019, Section B-174 / Extrait, pp. 77-85."), [line(150, BODY)])
        extract(a)
        self.assertIn("volume", a.flags)
        self.assertIn("issue", a.flags)
        self.assertFalse(a.absences)

    def test_explicit_electronic_imprint_pagination_overrides_viewer(self):
        a = article(cover("2018, 3."), [line(132, "Pagination : 21 – 36"), line(751, "1")], [line(751, "2")])
        self.assertEqual("21-36", extract(a)["pages"])
        self.assertFalse("pages" in a.flags)

    def test_unexpanded_et_al_is_flagged(self):
        a = article(cover(names=NAMES + ", et al."), [line(45, BODY)])
        self.assertEqual(2, len(extract(a)["authors"]))
        self.assertIn("byline_length", a.flags)

    def test_expands_et_al_only_after_matching_signature(self):
        a = article(
            cover(names=NAMES + ", et al."),
            [
                line(105, "Éva Bourdon, Alain Delmas, Marie Laurent, Anne Dupré"),
                line(200, "Résumé"),
            ],
        )
        names = [p["name"] for p in extract(a)["authors"]]
        self.assertEqual(["Éva Bourdon", "Alain Delmas", "Marie Laurent", "Anne Dupré"], names)

    def test_collected_issue_uses_matching_title_and_reverse_byline(self):
        a = article(
            cover(),
            [line(100, "Comité de rédaction")],
            [line(90, "Avant-propos")],
            [line(130, "Sommaire")],
            [line(90, TITLE, 16), line(131, "BOURDON Éva"), line(162, "Alain DELMAS")],
        )
        m = extract(a)
        self.assertEqual(5, a.article_start)
        self.assertEqual([5, 5], [p["page"] for p in m["authors"]])
        self.assertEqual(1, a.start)

    def test_collected_issue_does_not_reuse_bibliography_authors(self):
        a = article(
            cover(),
            [line(90, TITLE, 16)],
            [line(130, BODY)],
            [line(130, BODY)],
            [line(30, TITLE, 8), line(65, "BOURDON Éva, DELMAS Alain, 2008.")],
        )
        m = extract(a)
        self.assertFalse(hasattr(a, "article_start"))
        self.assertEqual([1, 1], [p["page"] for p in m["authors"]])


class FrenchPagesTests(unittest.TestCase):
    def test_missing_signer_needs_the_repeated_complete_roster(self):
        roster = "Marie Brun – Éva Bourdon – Alain Delmas"
        for other, count in ((roster.upper(), 3), ("Bourdon - Delmas", 2)):
            a = article(
                cover(),
                [line(90, TITLE, 17), line(137, roster, 12), line(188, BODY)],
                [line(36, other, 8), line(110, BODY)],
            )
            names = extract(a)["authors"]
            self.assertEqual(count, len(names))
            if count == 3:
                self.assertEqual("Marie Brun", names[0]["name"])
                self.assertEqual(3, a.evidence["authors"]["repeated_byline"]["page"])

    def test_unprinted_interior_folio_is_not_described_as_visible(self):
        a = article(
            cover("2024, 12 (2)."),
            [line(96, TITLE), line(277, BODY)],
            [line(120, BODY), line(748, "2")],
            [line(120, BODY)],
            [line(120, BODY), line(748, "■4 " + TITLE)],
            [line(120, BODY), line(748, "5")],
            [line(120, BODY), line(748, "6")],
        )
        m = {}
        apply(a, m)
        self.assertEqual(m["pages"]["value"], "1-6")
        self.assertIn("2、4–6", a.flags["pages"])
        self.assertEqual(a.evidence["pages"]["printed"]["span"], "2、4–6")

    def test_text_after_a_short_folio_run_needs_both_endpoints(self):
        a = article(
            cover("2024, 12 (2)."),
            [line(96, TITLE), line(277, BODY)],
            [line(120, BODY), line(748, "2")],
            [line(120, BODY), line(748, "3")],
            [line(45, "précis en ce sens"), *[line(y, BODY) for y in range(110, 610, 80)]],
        )
        m = {}
        apply(a, m)
        self.assertIn("续文", a.flags["pages"])
        self.assertEqual(a.evidence["pages"]["trailing_text"]["page"], 5)

    def test_unpaginated_references_after_printed_range_need_review(self):
        a = article(
            cover("2024, 12 (2)."),
            [line(96, TITLE), line(277, BODY), line(750, "21")],
            [line(120, BODY), line(748, "22")],
            [line(98, "Références bibliographiques"), *[line(y, BODY) for y in range(130, 500, 70)]],
        )
        self.assertEqual("21-22", extract(a)["pages"])
        self.assertIn("结束页", a.flags["pages"])
        self.assertEqual(4, a.evidence["pages"]["trailing_bibliography"]["page"])
        self.assertEqual("22", a.evidence["pages"]["printed"]["last"]["quote"])

    def test_single_numbered_book_notice_requires_full_text_and_a_second_reading(self):
        for verified in (True, False):
            a = article(
                cover("2024, 12 (2)."),
                [line(50, "https://journals.example.org/"), line(90, "AVERTISSEMENT")],
                [
                    line(60, "Vient de paraître"),
                    line(100, TITLE),
                    line(118, NAMES),
                    line(140, "Editions, 2024, 340 pages"),
                    line(170, "ISBN : 9781234567890"),
                    line(200, BODY),
                    line(340, "Avec les contributions de : " + NAMES + "."),
                    line(760, "1"),
                ],
            )
            if verified:
                ocr(a, 3, TITLE + " ISBN : 9781234567890")
                a._ocr[3]["unified"].append({"main_text": "1", "box": [460, 760, 470, 775]})
            self.assertEqual("1", extract(a)["pages"])
            self.assertEqual(not verified, "pages" in a.flags)

    def test_report_contents_explicitly_numbers_intro_and_final_page(self):
        a = article(
            cover("2023."),
            [line(92, "INTRODUCTION"), line(160, BODY)],
            [line(26, "2")],
            [line(26, "3")],
            [
                line(26, "4"),
                line(100, "TABLE DES MATIÈRES"),
                line(125, "Introduction ..... 1"),
                line(145, "Table des matières ..... 4"),
            ],
        )
        self.assertEqual("1-4", extract(a)["pages"])
        self.assertNotIn("pages", a.flags)
        self.assertIn("Introduction ..... 1", a.evidence["pages"]["quote"])
        self.assertEqual(5, a.evidence["pages"]["page_end"])

    def test_report_contents_cannot_override_missing_or_contradictory_folios(self):
        for middle, last, start in (("3", "6", "1"), ("3", "4", "2"), ("", "4", "1")):
            a = article(
                cover("2023."),
                [line(92, "INTRODUCTION"), line(160, BODY)],
                [line(26, "2")],
                [line(26, middle)],
                [
                    line(26, "4"),
                    line(100, "TABLE DES MATIÈRES"),
                    line(125, f"Introduction ..... {start} Table des matières ..... {last}"),
                ],
            )
            self.assertEqual("2-4", extract(a)["pages"])
            self.assertIn("pages", a.flags)

    def test_reflowed_print_headers_confirm_an_ambiguous_range_but_keep_review(self):
        a = article(
            cover("2024, 7."),
            [
                line(58, "Copie du texte sans formatage."),
                line(81, "Revue de botanique 7 – P. 6 n 19"),
                line(115, TITLE),
                line(186, BODY),
            ],
            [line(480, "18 É. BOURDON & A. DELMAS"), line(515, "Revue de botanique 7 19 -")],
        )
        ocr(a, 2, f"Revue de botanique 7 – P. 6 n 19 {TITLE}", y=81)
        self.assertEqual("6-19", extract(a)["pages"])
        self.assertIn("P. 6 n 19", a.flags["pages"])
        self.assertEqual(3, a.evidence["pages"]["page_end"])

    def test_reflowed_headers_require_issue_title_author_and_both_end_folios(self):
        for name, issue, page, title in (
            ("MARTIN", 7, 19, TITLE),
            ("DELMAS", 8, 19, TITLE),
            ("DELMAS", 7, 22, TITLE),
            ("DELMAS", 7, 19, "Autre étude"),
        ):
            a = article(
                cover("2024, 7."),
                [
                    line(58, "Copie du texte sans formatage."),
                    line(81, "Revue de botanique 7 – P. 6 n 19"),
                    line(115, TITLE),
                    line(186, BODY),
                ],
                [line(480, f"18 É. BOURDON & A. {name}"), line(515, f"Revue de botanique {issue} {page} -")],
            )
            ocr(a, 2, f"Revue de botanique 7 – P. 6 n 19 {title}", y=81)
            self.assertIsNone(extract(a)["pages"])
            self.assertIn("pages", a.flags)

    def test_printed_page_sequence(self):
        a = article(cover("2023, n° 10."), *[[line(200, BODY), line(764, str(n))] for n in (32, 33, 34)])
        m = extract(a)
        self.assertEqual(("32-34", 10, None), (m["pages"], m["issue"], m["volume"]))
        self.assertEqual(4, a.evidence["pages"]["page_end"])
        self.assertIn("volume", a.absences)

    def test_inferred_start_never_silently_passes(self):
        a = article(
            cover("2014."),
            [line(87, TITLE, 15), line(180, BODY)],
            *[[line(240, BODY), line(760, str(n))] for n in (2, 3, 4)],
        )
        m = extract(a)
        self.assertEqual("1-4", m["pages"])
        self.assertIn("pages", a.flags)
        self.assertIn("2-4", a.evidence["pages"]["inference"])

    def test_single_page_number_missing_rest_needs_review(self):
        a = article(cover("2014."), [line(230, BODY), line(760, "29")], [line(300, BODY)])
        m = extract(a)
        self.assertIsNone(m["pages"])
        self.assertIn("pages", a.flags)
        self.assertNotIn("pages", a.absences)

    def test_logo_year_and_chart_labels_are_not_page_numbers(self):
        a = article(
            cover("2021."),
            [line(200, BODY)],
            [
                line(74, "Figure 3"),
                line(300, BODY),
                *[line(10 + n * 7, str(120 + n), 5) for n in range(9)],
            ],
        )
        a._ocr[2] = {
            "w": 600,
            "h": 800,
            "unified": [
                {"main_text": "Université de Lyon", "box": [33, 10, 132, 106]},
                {"main_text": "1573", "box": [40, 20, 80, 28]},
            ],
        }
        self.assertIsNone(extract(a)["pages"])
        self.assertIn("pages", a.absences)

    def test_cited_pages_and_deposit_length_are_not_folios(self):
        a = article(
            cover("2024."),
            [line(220, BODY), line(749, "1 Voir A. Gros, 1991, pp. 27-30.")],
            [line(180, BODY), line(739, "2 Voir C. Dufour, 2021, pp. 11-20.")],
        )
        m = extract(a, {"pages": {"value": "1-3"}})
        self.assertIsNone(m["pages"])
        self.assertIn("pages", a.absences)


class FrenchOriginalTests(unittest.TestCase):
    def test_original_masthead_in_ocr_and_split_native_title(self):
        a = article(
            [
                line(80, "Développe-", 18),
                line(110, "ment des forêts", 18),
                line(185, "Éva BOURDON Alain DELMAS"),
                line(260, BODY),
            ]
        )
        ocr(a, 1, "Botanique, 1988, 8 (2), 115-120.")
        m = extract(a)
        self.assertEqual(("Développement des forêts", "Botanique"), (m["title"], m["journal"]))
        self.assertEqual((1988, 8, 2, "115-120"), (m["year"], m["volume"], m["issue"], m["pages"]))
        self.assertEqual(2, len(m["authors"]))
        self.assertEqual("proof", a.evidence["pages"]["uid"])

    def test_unfamiliar_layout_leaves_existing_values_intact(self):
        a = article([line(60, TITLE), line(92, "Éva Bourdon"), line(175, BODY)])
        m = {"title": {"value": "titre existant"}}
        self.assertFalse(apply(a, m))
        self.assertEqual({"title": {"value": "titre existant"}}, m)
        self.assertFalse(a.flags or a.absences)
