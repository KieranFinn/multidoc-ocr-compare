"""Portuguese title bands, signatures and publication evidence."""

import unittest

from layoutx.latin import portuguese as pt
from layoutx.ru.source import Article


def row(text, y, size=10, x=50, bold=False):
    return [x, y, x + 300, y + size, size, 16 if bold else 0, int(y), text]


def article(*pages):
    a = Article(
        {
            "sha256": "test",
            "pages": [{"w": 600, "h": 800, "lines": rows} for rows in pages],
        },
        ".",
    )
    a._ocr = {p: {} for p in range(1, a.count + 1)}
    a.profile = a.language = "pt"
    return a


def ocr(a, page, text, box, members=None):
    a._ocr[page] = {
        "w": 600,
        "h": 800,
        "unified": [{"main_text": text, "type": "Text", "box": box, "members": members or {}}],
    }


title = "A prática da medicina no sul do Brasil"
imprint = "Revista Exemplo, vol. XII, n. 2, p. 223-229, 2021"


def front(names):
    return [
        row(title, 80, 16, bold=True),
        row("The practice of medicine in Southern Brazil", 120, 12),
        row(names, 156),
        row("Resumo", 192, 12),
        row("O presente artigo descreve a história da medicina.", 212),
        row(imprint, 760),
    ]


class PortugueseTest(unittest.TestCase):
    def test_explicit_end_credit_overrides_unsigned_obituary(self):
        a = article(
            [row("OBITUÁRIO", 75, 18, bold=True)],
            [
                row("Texto escrito por Alice Martins, Fausto", 530),
                row("Lima e Ana Cardoso - Professores de Toxicologia.", 542),
            ],
        )
        m = {"abstain": True, "abstain_reason": "no_author_evidence"}
        pt.apply(a, m)
        self.assertEqual(
            [u["name"] for u in m["authors"]],
            ["Alice Martins", "Fausto Lima", "Ana Cardoso"],
        )
        self.assertFalse(m["abstain"])
        self.assertIsNone(m["abstain_reason"])
        self.assertNotIn("authors", a.absences)

    def test_mention_in_body_does_not_cancel_abstention(self):
        a = article(
            [row("OBITUÁRIO", 75, 18, bold=True)],
            [row("O texto escrito por Alice Martins foi publicado em 1984.", 530)],
        )
        m = {"abstain": True, "abstain_reason": "no_author_evidence"}
        pt.apply(a, m)
        self.assertFalse(m.get("authors"))
        self.assertTrue(m["abstain"])
        self.assertIn("authors", a.absences)

    def test_valid_credit_preserves_unrelated_abstention_reason(self):
        a = article(front("Ana Silva"))
        m = {"abstain": True, "abstain_reason": "other"}
        pt.apply(a, m)
        self.assertEqual(m["authors"][0]["name"], "Ana Silva")
        self.assertTrue(m["abstain"])
        self.assertEqual(m["abstain_reason"], "other")

    def test_group_authorship_is_not_applied_as_personal_affiliations(self):
        a = article(
            [
                row("Diretriz", 55, 11),
                row(title, 85, 16),
                row("Autoria", 113, 11),
                row("Sociedade Brasileira de Medicina", 125),
                row("Academia de Ciências", 137),
                row("Participantes", 162, 11),
                row("Martins E, Santos RC, Silva A", 174),
                row("Resumo", 191, 11),
            ]
        )
        m = {}
        pt.apply(a, m)
        self.assertEqual(
            m["corporate_authors"],
            ["Sociedade Brasileira de Medicina", "Academia de Ciências"],
        )
        self.assertEqual([u["name"] for u in m["authors"]], ["Martins E", "Santos RC", "Silva A"])
        self.assertTrue(all(u["role"] == "participant" and not u["affiliation"] for u in m["authors"]))

    def test_book_review_keeps_the_full_compound_surname(self):
        citation = "NIÑO VARGAS, Juan Camilo. 2024. Um novo estudo crítico da história. Lisboa. 280 pp."
        source = article([row("RESENHAS", 30), row(citation, 80, 14)])
        source.ocr_lines = lambda p: source.first
        result, _, _ = pt._specific_front(source, 1, "VARGAS, Juan Camilo.", [source.first[1]])
        self.assertEqual(result, citation)

    def test_tribute_keeps_signatures_beside_contacts_and_excludes_prose(self):
        def left(text, y, size, block):
            line = row(text, y, size)
            line[2] = 275
            line[6] = block
            return line

        source = article(
            [
                row("HOMENAGEM", 30),
                left("Maria de Oliveira:", 65, 20, 1),
                left("um exemplo para a nossa geração", 89, 15, 1),
                left("Ana Cristina Vieira", 205, 11, 2),
                left("ana@example.org", 248, 8, 3),
                row("Clara de Sousa", 215, 11, x=320),
                left("Ana Elizabete Mota", 270, 11, 4),
                left("mota@example.org", 312, 8, 5),
                left("Maria Luísa Moreira", 387, 11, 6),
            ]
        )
        text, _, people = pt._specific_front(source, 1, source.first[1].text, [source.first[1]])
        self.assertEqual(text, "Maria de Oliveira: um exemplo para a nossa geração")
        self.assertEqual(
            [name for _, name, _ in people],
            ["Ana Cristina Vieira", "Ana Elizabete Mota"],
        )

    def test_display_continuation_requires_the_same_block(self):
        for same in [True, False]:
            lead = row("Do registro civil ao cuidado:", 66, 20)
            follow = row("a construção da licença-paternidade", 90, 16)
            if same:
                follow[6] = lead[6]
            source = article([lead, follow])
            text, _ = pt._printed_band(source, 1, follow[7], [source.first[1]])
            self.assertEqual(text, (lead[7] + " " if same else "") + follow[7])

    def test_mixed_translation_and_authors_stay_out_of_title(self):
        source = article(
            [
                row(title, 80, 14, bold=True),
                row("The practice of medicine in Southern Brazil", 96, 14),
                row("Luiz Silva, Ana Santos", 112, 14),
            ]
        )
        text, lines = pt._printed_band(source, 1, pt._word_wrap(source.first), source.first)
        self.assertEqual(text, title)
        self.assertEqual(lines, source.first[:1])

    def test_conflicting_headers_warn_only_for_the_same_issue(self):
        for issue in (22, 23):
            h = "EM PAUTA - v. 14 - n. 22 - junho 2004"
            source = article(
                [row(h, 25), *front("Ana Silva")[:-1]],
                [row(f"EM PAUTA - v. 14 - n. {issue} - junho 2003", 25)],
            )
            m = {}
            pt.apply(source, m)
            self.assertEqual("year" in source.flags, issue == 22)

    def test_prefixed_star_belongs_to_the_following_author(self):
        source = article(front("A.B. AMARAL, *C.D. ALMEIDA, E.F. COSTA"))
        m = {}
        pt.apply(source, m)
        self.assertEqual(
            [(u["name"], u["markers"]) for u in m["authors"]],
            [("A.B. AMARAL", []), ("C.D. ALMEIDA", ["*"]), ("E.F. COSTA", [])],
        )

    def test_signature_continuations_and_interleaved_columns(self):
        rows = front("Ana Helena de Souza1, Beatriz Martins")
        rows[2][3] = 171
        rows[3:3] = [
            row("outra coluna de texto que não pertence ao nome", 160, 9, x=390),
            row("Costa2, Carlos Nunes", 168),
            row("Magalhães3", 180),
        ]
        a = article(rows)
        m = {}
        pt.apply(a, m)
        self.assertEqual(
            [u["name"] for u in m["authors"]],
            ["Ana Helena de Souza", "Beatriz Martins Costa", "Carlos Nunes Magalhães"],
        )

    def test_inverted_signatures_and_raised_labels(self):
        examples = [
            (
                "SILVA, J.M.2; DAL MAGRO, T.3",
                [("J.M. SILVA", ["2"]), ("T. DAL MAGRO", ["3"])],
            ),
            ("Ramos, Teresa de Moura (iii)", [("Teresa de Moura Ramos", ["III"])]),
            (
                "Ana Silva1¹, João Mendes2²",
                [("Ana Silva", ["1"]), ("João Mendes", ["2"])],
            ),
            ("Ana Silva†∗", [("Ana Silva", ["†", "*"])]),
        ]
        for text, expected in examples:
            with self.subTest(text=text):
                source = article([row(text, 125)])
                self.assertEqual(pt._pieces(pt._signed_text(source.first[0])), expected)

    def test_title_and_markers(self):
        for left, right in [(" I", " II"), ("1", "2"), ("*", "**"), (" (*)", " (**)")]:
            with self.subTest(left=left, right=right):
                a = article(front(f"Ana Maria Silva{left}, Paulo Costa{right}"))
                m = {}
                pt.apply(a, m)
                self.assertEqual(m["title"]["value"], title)
                self.assertEqual(
                    [u["name"] for u in m["authors"]],
                    ["Ana Maria Silva", "Paulo Costa"],
                )
                self.assertEqual(
                    [u["markers"] for u in m["authors"]],
                    [[left.strip(" ()")], [right.strip(" ()")]],
                )
                self.assertEqual(
                    [m[k]["value"] for k in ("journal", "year", "volume", "issue", "pages")],
                    ["Revista Exemplo", 2021, 12, 2, "223-229"],
                )
                self.assertEqual(a.byline_rows[0].y, 156)
                self.assertEqual(m["journal"]["page"], 1)
                self.assertFalse(a.flags)
                self.assertFalse(a.absences)

    def test_superscript_letters_are_not_part_of_surname(self):
        a = article(front("Ana Maria Silvaa, Paulo Costab"))
        a.pages[0]["superscripts"] = {"2": ["ab", "Ana Maria Silva, Paulo Costa"]}
        a._lines.clear()
        a.first = a.lines(1)
        m = {}
        pt.apply(a, m)
        self.assertEqual(
            [(u["name"], u["markers"]) for u in m["authors"]],
            [("Ana Maria Silva", ["a"]), ("Paulo Costa", ["b"])],
        )

    def test_compact_imprints(self):
        self.assertEqual(
            pt._read_imprint("R. Exemplo 2020; 24(3): 273-8"),
            {
                "journal": "R. Exemplo",
                "year": 2020,
                "volume": 24,
                "issue": 3,
                "pages": "273-278",
            },
        )
        self.assertEqual(pt._read_imprint("Rev. Med. Sul, Vol. 35, 2, 114-118 (2010)")["issue"], 2)
        self.assertIsNone(pt._read_imprint("ISSN 0123-4567"))
        self.assertIsNone(pt._read_imprint("Recebido em 14 de junho de 2022."))

    def test_unprinted_masthead_and_unsigned_interview(self):
        a = article(
            [
                row("Revista Perspectiva", 30),
                row("Entrevista com Paulo da Silva", 78, 16),
                row("Entrevista", 130, 14),
            ]
        )
        m = {"year": {"value": 2019}, "authors": [{"name": "Paulo da Silva"}]}
        pt.apply(a, m)
        self.assertEqual(m["interviewee"]["value"], "Paulo da Silva")
        self.assertFalse(m["authors"])
        self.assertFalse(m["year"]["value"])
        for k in ("year", "volume", "issue", "authors"):
            self.assertTrue(a.absences[k]["reason"])
            self.assertEqual(a.absences[k]["pages"], [1])
        self.assertIn("pages", a.flags)
        self.assertNotIn("pages", a.absences)

    def test_missing_text_and_references_do_not_supply_metadata(self):
        for rows in [
            [],
            [row("REFERÊNCIAS", 676), row("1. Rev Exemplo 2004; 21(2): 40-41", 745)],
        ]:
            with self.subTest(rows=rows):
                a = article(rows)
                m = {
                    "title": {"value": "Inventado"},
                    "authors": [{"name": "Nome Inválido"}],
                }
                pt.apply(a, m)
                for k in ("authors", "title", "journal", "year", "volume", "issue"):
                    self.assertIn(k, a.flags)
                    self.assertNotIn(k, a.absences)
                self.assertFalse(m["authors"])
                self.assertFalse(m["title"]["value"])

    def test_different_years_in_same_volume(self):
        a = article(front("Ana Maria Silva*"), [row(imprint.replace("2021", "2022"), 760)])
        m = {}
        pt.apply(a, m)
        self.assertIn("year", a.flags)
        self.assertIn("2021", a.flags["year"])
        self.assertIn("2022", a.flags["year"])
        self.assertNotIn("year", a.absences)

    def test_two_signed_theses_need_assignment_review(self):
        a = article(
            [
                row("Teses", 35, 11),
                row(title, 75, 16),
                row("Autor: Ana Silva", 110),
                row("Outra tese", 260, 16),
                row("Autor: Pedro Gomes", 290),
            ]
        )
        pt.apply(a, {})
        self.assertTrue({"title", "authors"}.issubset(a.flags))

    def test_thesis_entries_have_separate_proof_and_remain_under_review(self):
        a = article(
            [
                row("Resumo de Tese", 35),
                row(title, 60, 15),
                row("The practice of medicine in Brazil", 85, 11),
                row("Autora: Ana Silva", 106, 8),
                row("Orientador: João Ferreira", 116, 8),
                row("Resumo de Tese", 280),
                row("Outra pesquisa sobre medicina", 305, 15),
                row("Autor: Pedro Gomes", 345, 8),
            ],
            [
                row("Resumo de Tese", 55),
                row("Uma pesquisa sobre atividade física", 80, 15),
                row("Orientadora: Cláudia Santos", 118, 8),
            ],
        )
        pt.apply(a, {})
        entries = a.evidence["collection_entries"]["entries"]
        self.assertEqual(
            [(r["title"], r["authors"]) for r in entries],
            [(title, ["Ana Silva"]), ("Outra pesquisa sobre medicina", ["Pedro Gomes"])],
        )
        self.assertEqual(entries[0]["authors_evidence"]["quote"], "Autora: Ana Silva")
        self.assertNotEqual(entries[0]["authors_evidence"]["box"], entries[0]["title_evidence"]["box"])
        self.assertTrue({"title", "authors"}.issubset(a.flags))
        self.assertIn("2 组", a.flags["title"])

    def test_conference_titles_do_not_take_a_byline_from_the_next_column(self):
        a = article(
            [
                row("MELHORES COMUNICAÇÕES LIVRES", 20, 14),
                row("Avaliação do sistema de ensino", 60, 12),
                row("Uma segunda análise", 61, 12, x=310),
                row("Carlos Silva, João Gomes", 79, 8, x=310),
                row("Helena Martins, Ana Silva", 80, 8),
                row("Um terceiro estudo", 120, 12),
                row("Faculdade de Medicina", 140, 8),
            ]
        )
        pt._collection(a, 1)
        entries = a.evidence["collection_entries"]["entries"]
        self.assertEqual(
            [v["authors"] for v in entries], [["Helena Martins", "Ana Silva"], ["Carlos Silva", "João Gomes"]]
        )
        self.assertIn("authors", a.flags)

    def test_reviewer_signature_is_distinct_from_the_book_author(self):
        book = "ABREU, Ana. 2003. História e Memória. Lisboa. 324 pp."
        a = article(
            [
                row(book, 80, 9, bold=True),
                row("João Augusto de Lima", 105, 9, bold=True),
                row("SILVA, Paulo. 2012. Outra obra. 230 pp.", 220, 9, bold=True),
                row("Faculdade de Medicina", 245, 9, bold=True),
            ]
        )
        entries = list(pt._column_entries(a, 1, reviews=True))
        self.assertEqual([(r["title"], r["authors"]) for r in entries], [(book, ["João Augusto de Lima"])])

    def test_commentary_title_and_signature_can_cross_a_page_break(self):
        heading = "PESQUISA EM MEDICINA INTENSIVA"
        author = row("ANA PEREIRA LIMA", 115, 7, x=55, bold=True)
        author[2] = 185
        a = article(
            [row(heading, 525, 14, x=410, bold=True)],
            [author, row("Referências", 132, 9, x=40)],
        )
        ocr(a, 1, "Medicina " + heading + " A nutrição...", [408, 525, 575, 553])
        entries = list(pt._commentary_entries(a, 1))
        self.assertEqual([(e["title"], e["authors"]) for e in entries], [(heading, ["ANA PEREIRA LIMA"])])
        self.assertEqual(entries[0]["title_evidence"]["page"], 1)
        self.assertEqual(entries[0]["authors_evidence"]["page"], 2)

    def test_alternating_years_record_actual_pages_without_interpolation(self):
        a = article(
            *[
                [row(f"EM PAUTA - v. 14 - n. 22 - junho {year}", 25)] if year else []
                for year in (2004, 2003, 2004, 2003, None, 2003, 2004, 2003)
            ]
        )
        pt._publication(a, {}, 1)
        conflicts = a.evidence["year"]["conflicting_imprints"]
        self.assertEqual({r["year"]: r["pages"] for r in conflicts}, {2004: [1, 3, 7], 2003: [2, 4, 6, 8]})
        self.assertIn("偶数页", a.flags["year"])
        self.assertNotIn("奇数页", a.flags["year"])

    def test_misread_ordinal_needs_a_second_number_and_month(self):
        header = "Revista Exemplo VOL. 24, N9 3, SETEMBRO, 1966"
        self.assertEqual(pt._read_imprint(header)["issue"], 3)
        self.assertEqual(pt._read_imprint(header.replace("N9 3", "N9"))["issue"], 9)
        self.assertEqual(pt._read_imprint(header.replace("N9 3", "N9 1998"))["issue"], 9)

    def test_imprint_omits_the_date_place_and_repeated_folio(self):
        cases = [
            ("J Orthod 65 2011 Mar-Apr;16(2):65-74", "J Orthod"),
            ("J Orthod 43.e1 2011 Sept-Oct;16(5):43.e1-16", "J Orthod"),
            ("Anos 90, Porto Alegre, v. 14, n. 26, p.19-39, dez. 2007", "Anos 90"),
            (
                "Estudos de Psicologia I Campinas I 29(2) I 285-292 I abril - junho 2012",
                "Estudos de Psicologia",
            ),
            ("Avaliação, Campinas; Sorocaba, SP, v. 23, n. 02, p. 312-329, jul. 2018", "Avaliação"),
            ("Rev. Bras. Ed. Esp., Marília, Set.-Dez. 2005, v.11, n.3, p.373-394", "Rev. Bras. Ed. Esp"),
            ("Revista de F´ısica, vol. 12, n. 3, 2016", "Revista de Física"),
            (
                "Revista Brasileira de Pesquisa Brazilian Journal of Research vol. 39, n. 4, 2003",
                "Revista Brasileira de Pesquisa",
            ),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(pt._read_imprint(raw)["journal"], expected)

    def test_garbled_journal_requires_the_same_issue(self):
        for issue in [4, 5]:
            a = article([row("Ac::TA AMAZONICA 10(4): 835-839. 1980", 755)])
            ocr(a, 1, f"ACTA AMAZONICA 10({issue}): 835-839. 1980", [50, 755, 450, 765])
            m = {}
            pt._publication(a, m, 1)
            self.assertEqual(m["journal"]["value"] == "ACTA AMAZONICA", issue == 4)

    def test_display_font_accents_require_unchanged_words_and_body_support(self):
        a = article([row("A pratica da musica", 80, 22), row("A prática musical e a música", 190)])
        for value, valid in [
            ("A prática da música Ana Silva", True),
            ("A prätica da música", False),
            ("A prática de música", False),
            ("A prática da músicas", False),
        ]:
            with self.subTest(value=value):
                ocr(a, 1, value, [50, 80, 350, 120])
                found = pt._accented_heading(a, a.first[0].text, a.first[:1])
                self.assertEqual(bool(found), valid)
                if valid:
                    self.assertEqual(found[0], "A prática da música")

    def test_credentials_keep_the_number_for_the_preceding_author(self):
        a = article(front("Ana Silva, ACBC-PR1; João Costa, TCBC-RJ²; Maria Pereira3"))
        m = {}
        pt.apply(a, m)
        self.assertEqual(
            [(u["name"], u["markers"]) for u in m["authors"]],
            [("Ana Silva", ["1"]), ("João Costa", ["2"]), ("Maria Pereira", ["3"])],
        )

    def test_starred_principal_author_precedes_unmarked_coauthors(self):
        a = article(
            [
                row("EM PAUTA - v. 16 - n. 25 - junho 2005", 24),
                row("Estudos sobre a prática musical", 120, 24),
                row("José Pereira*", 230, 14),
                row("Ana Tavares", 255, 14),
                row("Cláudia Silva", 280, 14),
            ]
        )
        _, _, people = pt._specific_front(a, 1, a.first[1].text, [a.first[1]])
        self.assertEqual(
            [(name, marks) for _, name, marks in people],
            [("José Pereira", ["*"]), ("Ana Tavares", []), ("Cláudia Silva", [])],
        )

    def test_damaged_numerals_need_two_readings_in_printed_order(self):
        names = ["Ana Silva", "M. Cristina Oliveira-Lopes", "José Mendes", "Paulo Borges"]
        printed = [row(f"{name} ({mark})", 130 + 11 * i) for i, (name, mark) in enumerate(zip(names, "IZ34"))]
        a = article(printed)
        candidates = [(a.first[i], names[i], ["IZ34"[i]]) for i in (0, 2, 3)]
        lines = [f"{name} ({i + 1})" for i, name in enumerate(names)]
        merged = "\n".join(lines[i] for i in (0, 2, 1, 3))
        members = {
            "a": [{"text": merged}],
            "b": [{"text": "\n".join(lines)}],
        }
        ocr(a, 1, merged, [50, 139, 350, 175], members)
        self.assertIsNone(pt._numbered_column(a, 1, candidates))
        members["c"] = [{"text": line} for line in lines]
        result = pt._numbered_column(a, 1, candidates)
        self.assertEqual([(n, m) for _, n, m in result], list(zip(names, [["1"], ["2"], ["3"], ["4"]])))
        self.assertEqual([r.y for r, _, _ in result], [130, 141, 152, 163])
        members["c"][1]["text"] = names[1] + " (4)"
        self.assertIsNone(pt._numbered_column(a, 1, candidates))

    def test_split_surname_requires_a_matching_ocr_reading(self):
        rows = front("Ana Silva1; Beatriz Ca-")
        rows[3:3] = [row("valcanti2; Paulo Costa3.", 168, 7), row("R E S U M O", 185)]
        for spelling in ("Cavalcanti", "Cavalcante"):
            a = article(rows)
            ocr(a, 1, f"Ana Silva1; Beatriz {spelling}2; Paulo Costa3.", [50, 155, 355, 177])
            segments = pt._byline_segments(a, 1, a.first[:1])
            self.assertEqual(any("Cavalcanti2" in t for _, t in segments), spelling == "Cavalcanti")
            if spelling == "Cavalcanti":
                self.assertEqual(pt._pieces(segments[0][1])[-1], ("Paulo Costa", ["3"]))

    def test_starred_byline_uses_member_line_breaks_and_corresponding_notes(self):
        a = article(
            [
                row("Ana Silva*,", 100),
                row("Paulo Costa**,", 115),
                row("RESUMO - Dados", 157),
                row("*Médica; **Médico; ***Enfermeira", 742),
            ]
        )
        names = [(a.first[0], "Ana Silva", ["*"]), (a.first[1], "Paulo Costa", ["**"])]
        for last in ("Maria Nunes", "Maria Costa"):
            members = {
                "a": [{"text": "Ana Silva*,\nPaulo Costa**,\nMaria Nunes***\nRESUMO - Dados"}],
                "b": [{"text": f"Ana Silva*, Paulo Costa**, {last}***\nRESUMO - Dados"}],
            }
            ocr(a, 1, "Ana Silva*, Paulo Costa**, Maria Nunes*** RESUMO", [50, 99, 350, 200], members)
            result = pt._starred_continuation(a, 1, names)
            self.assertEqual(bool(result), last == "Maria Nunes")
            if result:
                self.assertEqual(result[-1][1:], ("Maria Nunes", ["***"]))
