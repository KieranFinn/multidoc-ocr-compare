"""Printed appointments require evidence tying the organization to the authors."""

from layoutx.latin import affiliations, portuguese_links
from layoutx.ru.source import Article


def _case(lang, authors, *pages):
    doc = {"sha256": "a" * 64, "pages": []}
    ocr = {}
    for p, entries in enumerate(pages, 1):
        lines, blocks = [], []
        for i, (y, text, kind) in enumerate(entries):
            lines.append([52, y, 510, y + 9, 9, 0, i, text])
            blocks.append(
                {
                    "uid": f"u{p}_{i}",
                    "type": kind,
                    "main_text": text,
                    "box": [52, y, 510, y + 9],
                }
            )
        doc["pages"].append({"w": 600, "h": 800, "lines": lines})
        ocr[p] = {"w": 600, "h": 800, "unified": blocks}
    a = Article(doc, ".")
    a._ocr = ocr
    a.language = a.profile = lang
    a.byline_rows = [r for r in a.lines(1) if r.y == 115]
    meta = {
        "title": {"value": "Florestas urbanas"},
        "journal": {"value": "Revue de botanique"},
        "authors": [
            {"name": name, "markers": markers, "affiliation": "stale"} for name, markers in authors
        ],
        "affiliations": ["stale"],
    }
    affiliations.apply(a, meta)
    return a, meta


def test_academic_footnote_markers_survive_markdown_cleanup():
    a, m = _case(
        "pt",
        [("Elisa Braga", ["*"]), ("Luana Souza", ["**"]), ("Ivo Rosa", ["***"])],
        [
            (115, "Elisa Braga*, Luana Souza**, Ivo Rosa***", "Text"),
            (
                145,
                "Resumo. Este trabalho estuda as florestas próximas a três cidades brasileiras.",
                "Text",
            ),
            (
                650,
                "* Doutoranda na Universidade de São Paulo. E-mail: elisa@example.org",
                "Footnote",
            ),
            (
                665,
                "** Professora no Instituto de Saúde Rural. E-mail: luana@example.org",
                "Footnote",
            ),
            (680, "*** Pesquisador na Universidade de São Paulo.", "Footnote"),
        ],
    )
    assert m["affiliations"] == [
        "Universidade de São Paulo",
        "Instituto de Saúde Rural",
    ]
    assert [t["affiliation"] for t in m["authors"]] == [
        m["affiliations"][0],
        m["affiliations"][1],
        m["affiliations"][0],
    ]
    assert {n["marker"] for n in a.evidence["affiliations"]["notes"]} == {
        "*",
        "**",
        "***",
    }
    assert not a.flags


def test_attached_letters_separate_two_units_within_one_line():
    a, m = _case(
        "pt",
        [("Ana Silva", ["a", "*"]), ("Marta Belo", ["b"]), ("Luís Reis", ["a"])],
        [
            (115, "Ana Silvaa,*, Marta Belob, Luís Reisa", "Text"),
            (
                130,
                "aUniversidade de Minas Gerais, Brasil, bUniversidade de São Carlos, Brasil",
                "Text",
            ),
            (148, "Resumo", "Section-header"),
            (675, "* Correspondência: Rua da Universidade, 40", "Footnote"),
        ],
    )
    left, right = m["affiliations"]
    assert left == "Universidade de Minas Gerais, Brasil"
    assert right == "Universidade de São Carlos, Brasil"
    assert [u["affiliation"] for u in m["authors"]] == [left, right, left]
    assert not a.flags


def test_ocr_bullet_in_brackets_may_be_a_shared_star():
    a, m = _case(
        "pt",
        [("Ana Silva", ["*"]), ("João Lima", ["*"])],
        [
            (115, "Ana Silva (*), João Lima (*)", "Text"),
            (150, "Resumo. Este estudo discute a biodiversidade de florestas.", "Text"),
            (
                690,
                "( •) - Instituto Nacional de Pesquisas da Amazônia, Manaus.",
                "Footnote",
            ),
        ],
    )
    assert m["affiliations"] == ["Instituto Nacional de Pesquisas da Amazônia, Manaus"]
    assert all(u["affiliation"] == m["affiliations"][0] for u in m["authors"])
    assert not a.flags


def test_association_posts_must_follow_the_actual_signer():
    for role in [
        "Membro da Comissão de Ética da Sociedade Brasileira de Medicina",
        "Presidente da Sociedade Brasileira de Medicina",
    ]:
        a, m = _case(
            "pt",
            [("Ana Silva", [])],
            [(115, "Uma nota", "Text")],
            [(490, "Ana Silva", "Text"), (504, role, "Text")],
        )
        assert m["affiliations"][0].endswith("Sociedade Brasileira de Medicina")
        assert m["authors"][0]["affiliation"] == m["affiliations"][0]
        assert not a.flags
    _, m = _case(
        "pt",
        [("Ana Silva", [])],
        [(115, "Ana Silva", "Text")],
        [
            (490, "Luís Faria", "Text"),
            (504, "Presidente da Sociedade Brasileira de Medicina", "Text"),
        ],
    )
    assert not m["affiliations"]


def test_private_clinic_requires_a_matching_name():
    for signed, expected in [("Ana Silva", True), ("Maria Lima", False)]:
        _, m = _case(
            "pt",
            [("Ana Silva", [])],
            [
                (115, "Ana Silva", "Text"),
                (129, f"Clínica privada da Dra. {signed}, São Paulo, Brasil", "Text"),
            ],
        )
        assert bool(m["affiliations"]) == expected
        if expected:
            assert m["affiliations"] == ["Clínica privada da Dra. Ana Silva"]


def test_shared_star_rejects_funding_contact_and_editorial_history():
    for line in [
        "(°) - Instituto Nacional de Pesquisa. Financiamento do projeto.",
        "(°) - Universidade de São Paulo, endereço para correspondência.",
        "(°) - Universidade de São Paulo. Recebido em 23/02/2019.",
    ]:
        _, m = _case(
            "pt",
            [("Ana Silva", ["*"]), ("João Lima", ["*"])],
            [
                (115, "Ana Silva (*), João Lima (*)", "Text"),
                (150, "Resumo. A equipe identificou uma tendência de queda.", "Text"),
                (689, line, "Footnote"),
            ],
        )
        assert not m["affiliations"]


def test_split_star_at_bottom_and_earlier_mention_do_not_compete():
    from layoutx.latin import portuguese_units as units

    data = {
        "sha256": "b" * 64,
        "pages": [
            {
                "w": 600,
                "h": 800,
                "lines": [
                    [80, 155, 240, 165, 9, 0, 1, "Ana Silva (*), João Lima (*)"],
                    [
                        64,
                        540,
                        360,
                        550,
                        9,
                        0,
                        2,
                        "Instituto Nacional de Pesquisas da Amazônia",
                    ],
                    [47, 688, 65, 698, 9, 0, 3, "( •) -"],
                    [
                        74,
                        688,
                        450,
                        698,
                        9,
                        0,
                        3,
                        "Instituto Nacional de Pesquisas da Amazônia, Manaus.",
                    ],
                ],
            }
        ],
    }
    a = Article(data, ".")
    a._ocr = {1: {}}
    a.byline_rows = a.first[:1]
    people = [
        {"name": "Ana Silva", "markers": ["*"]},
        {"name": "João Lima", "markers": ["*"]},
    ]
    notes = units._printed_units(a, 1, people, {"*"})
    assert len(notes) == 1 and notes[0].code == "*"
    assert notes[0].value == "Instituto Nacional de Pesquisas da Amazônia, Manaus"
    assert [r.y for r in notes[0].rows] == [688, 688]
    people[1]["markers"] = []
    assert not units._printed_units(a, 1, people, {"*"})


def test_earlier_column_biography_is_not_an_end_credit_affiliation():
    from layoutx.latin import portuguese_units as units

    a = Article(
        {
            "sha256": "b" * 64,
            "pages": [
                {
                    "w": 600,
                    "h": 800,
                    "lines": [
                        [
                            315,
                            520,
                            552,
                            532,
                            10,
                            0,
                            1,
                            "Texto escrito por Ana Silva e João Ataíde.",
                        ],
                        [
                            52,
                            541,
                            281,
                            551,
                            10,
                            0,
                            2,
                            "Foi professora da Universidade do Porto.",
                        ],
                        [311, 548, 548, 558, 10, 0, 3, "Universidade de Lisboa"],
                    ],
                }
            ],
        },
        ".",
    )
    a._ocr = {1: {}}
    credit, biography, post = sorted(a.rows(1), key=lambda r: r.y)
    a.byline_rows = [credit]
    wrong = affiliations.Note("Universidade do Porto", [biography], "", set(), "byline")
    valid = affiliations.Note("Universidade de Lisboa", [post], "", set(), "byline")
    assert not units._valid(a, wrong, 1, [])
    assert units._valid(a, valid, 1, [])


def test_shared_numbered_appointments_in_one_block():
    a, m = _case(
        "fr",
        [("Marc Henry", ["1"]), ("Pierre Laurent", ["2"])],
        [
            (115, "Marc Henry et Pierre Laurent", "Text"),
            (
                144,
                (
                    "1 Laboratoire de physique, Université de Lyon, 69000 Lyon, France\n"
                    "2 Institut de biologie, 25 avenue du Bois, 35000 Rennes, France"
                ),
                "Text",
            ),
            (
                190,
                "Résumé. Le premier jeu de données a été recueilli auprès des centres étudiés.",
                "Text",
            ),
        ],
    )
    assert [r["affiliation"] for r in m["authors"]] == [
        "Laboratoire de physique, Université de Lyon",
        "Institut de biologie",
    ]
    assert not a.flags


def test_reject_domain_publisher_and_cited_name():
    a, m = _case(
        "fr",
        [("Léa Roger", [])],
        [
            (115, "Léa Roger", "Text"),
            (134, "contact: lea.roger@univ-lyon.fr", "Text"),
            (148, "ENS Éditions", "Text"),
            (
                176,
                "Résumé. Les autres articles consacrés à ce problème sont analysés dans la revue.",
                "Text",
            ),
            (
                560,
                "Il y a vingt ans, Paul Léger, professeur à l’Université de Rennes, publiait une thèse.",
                "Text",
            ),
        ],
        [
            (47, "Bibliographie", "Section-header"),
            (
                75,
                "[7] ROGER, Léa. Laboratoire de travaux pratiques. Paris, 2015.",
                "Text",
            ),
        ],
    )
    assert not m["affiliations"]
    assert m["authors"][0]["affiliation"] is None
    assert "affiliations" in a.absences or "affiliations" in a.flags


def test_do_not_assign_ambiguous_units_in_source_order():
    a, m = _case(
        "pt",
        [("Elisa Braga", ["1"]), ("Luana Souza", ["2"])],
        [
            (115, "Elisa Braga1, Luana Souza2", "Text"),
            (135, "1 Universidade de São Paulo, Brasil.", "Text"),
            (
                170,
                "Resumo. As funções do laboratório são estudadas em detalhe no presente artigo.",
                "Text",
            ),
        ],
    )
    assert m["authors"][0]["affiliation"] == "Universidade de São Paulo, Brasil"
    assert m["authors"][1]["affiliation"] is None
    assert "author_affiliation" in a.flags


def test_an_empty_scan_is_review_not_an_absence():
    a, m = _case("fr", [("Elise Robert", [])], [(115, "Elise Robert", "Text")])
    assert m["affiliations"] == []
    assert "affiliations" in a.flags and "affiliations" not in a.absences


def test_article_has_no_institution_at_byline_or_in_notes():
    a, m = _case(
        "pt",
        [("Elisa Braga", [])],
        [
            (115, "Elisa Braga", "Text"),
            (
                180,
                (
                    "Resumo. Este trabalho analisa o papel das florestas e as alterações ambientais "
                    "associadas à mudança nas condições climáticas da região."
                ),
                "Text",
            ),
        ],
    )
    assert not m["affiliations"]
    assert a.absences["affiliations"]["rule"] == "pt_no_printed_affiliation"
    assert a.absences["affiliations"]["pages"] == [1]


def test_roman_numerals_joined_to_unit_names_disambiguate_ocr_markers():
    people = [("Maria Lopes", ["I"]), ("Rui Pereira", ["II"]), ("José Alves", ["III"])]
    _, meta = _case(
        "pt",
        people,
        [
            (115, "Maria LopesI, Rui PereiraII, José AlvesIII", "Text"),
            (610, "ISecretaria Municipal de Saúde de Niterói.", "Footnote"),
            (627, "IIDepartamento de Medicina, Universidade de São Paulo.", "Footnote"),
            (644, "IIICurso de Biologia, Universidade Federal de Goiás.", "Footnote"),
        ],
    )
    assert [v["affiliation"].split()[0] for v in meta["authors"]] == [
        "Secretaria",
        "Departamento",
        "Curso",
    ]


def test_superscripts_at_end_of_units_are_not_appended_to_names():
    a, m = _case(
        "pt",
        [("Rosa Nunes", ["1", "*"]), ("Daniel Costa", ["2"])],
        [
            (115, "Rosa Nunes1*, Daniel Costa2", "Text"),
            (
                150,
                "Hospital Santa Maria1; Universidade Estadual de Goiás2, Goiânia, Brasil",
                "Text",
            ),
            (164, "* Correspondência: Rua da Universidade, 923", "Footnote"),
        ],
    )
    assert [v["affiliation"] for v in m["authors"]] == [
        "Hospital Santa Maria",
        "Universidade Estadual de Goiás",
    ]
    assert not a.flags


def test_study_site_alone_is_not_an_author_affiliation():
    a, m = _case(
        "pt",
        [("Daniel Costa", [])],
        [
            (115, "Daniel Costa", "Text"),
            (
                192,
                "Resumo. Este trabalho analisa o período pós-operatório dos pacientes.",
                "Text",
            ),
            (
                687,
                "Trabalho realizado no Departamento de Ciência Clínica da Universidade Federal do Pará.",
                "Footnote",
            ),
        ],
    )
    assert not m["affiliations"]
    assert "affiliations" in a.flags and "affiliations" not in a.absences
    assert "Universidade" in a.evidence["study_site"]["quote"]


def test_repeated_signature_rows_can_share_a_unit():
    _, meta = _case(
        "pt",
        [("Ana Lopes", []), ("João Santos", []), ("Marta Martins", [])],
        [
            (115, "Ana Lopes", "Text"),
            (128, "Universidade do Porto", "Text"),
            (141, "João Santos", "Text"),
            (154, "Marta Martins", "Text"),
            (167, "Universidade de Lisboa", "Text"),
        ],
    )
    assert [u["affiliation"] for u in meta["authors"]] == [
        "Universidade do Porto",
        "Universidade de Lisboa",
        "Universidade de Lisboa",
    ]


def _native(rows):
    page = {
        "w": 600,
        "h": 800,
        "lines": [[x, y, end, y + 9, 9, 0, i, text] for i, (x, y, end, text) in enumerate(rows)],
    }
    article = Article({"sha256": "a" * 64, "pages": [page]}, ".")
    article.language = article.profile = "pt"
    article._ocr = {}
    article.byline_rows = [r for r in article.rows(1) if r.y == 115 and len(r.text) > 3]
    return article


def test_pt_initials_must_cover_each_author_unambiguously():
    article = _native(
        [
            (51, 115, 470, "Ana Pires, Marina de Souza e João Torres"),
            (51, 132, 510, "Instituto de Saúde. Porto (M.S.; J.T.); Universidade de Lisboa. Lisboa (A.P.)"),
        ]
    )
    authors = [{"name": n} for n in ["Ana Pires", "Marina de Souza", "João Torres"]]
    notes = portuguese_links._initials(article, 1, authors)
    assert [(q.value, q.people) for q in notes] == [
        ("Instituto de Saúde", {1, 2}),
        ("Universidade de Lisboa", {0}),
    ]
    authors[2]["name"] = "Antonio Paiva"
    assert not portuguese_links._initials(article, 1, authors)


def test_pt_detached_superscripts_need_a_touching_span_and_matching_note():
    article = _native(
        [
            (51, 115, 162, "Ana Gomes"),
            (161, 114, 164, "*"),
            (250, 115, 380, "Bruno Lima"),
            (402, 115, 410, "**"),
            (51, 650, 440, "* Universidade do Porto"),
            (51, 665, 440, "** Universidade do Minho"),
        ]
    )
    authors = [{"name": "Ana Gomes", "markers": []}, {"name": "Bruno Lima", "markers": []}]
    notes = [
        affiliations.Note(r.text.lstrip("* "), [r], r.text.split()[0], set(), "note")
        for r in article.rows(1)
        if r.y > 640
    ]
    portuguese_links._detached_markers(article, 1, authors, notes)
    assert [u["markers"] for u in authors] == [["*"], []]


def test_pt_inline_marker_requires_workplace_and_avoids_grant_or_degree():
    article = _native(
        [
            (51, 115, 450, "Ana Gomes1, Bruno Lima2, Maria Alves3"),
            (
                51,
                650,
                510,
                "1 Universidade do Porto. E-mail: ana@exemplo.pt,2 Professora da Universidade de Lisboa.",
            ),
            (51, 665, 510, "3 Apoio financeiro da Universidade do Minho."),
        ]
    )
    authors = [
        {"name": n, "markers": [str(i + 1)]}
        for i, n in enumerate(["Ana Gomes", "Bruno Lima", "Maria Alves"])
    ]
    notes = portuguese_links._marker_notes(article, 1, authors, {1, 2})
    assert [(q.value, q.people) for q in notes] == [("Universidade de Lisboa", {1})]
    for text in (
        "Doutor em História pela Universidade de Lisboa.",
        "Trabalho realizado no Departamento de Saúde da Universidade de Lisboa.",
        "Autor correspondente. Universidade de Lisboa.",
        "Endereço para correspondência. Universidade de Lisboa.",
        "Bolsista do CNPq.",
    ):
        assert not portuguese_links._work(text)


def test_pt_personal_cards_follow_orcid_but_stop_at_the_next_name():
    article = _native(
        [
            (51, 115, 230, "Ana Gomes"),
            (51, 130, 400, "https://orcid.org/0000-0000-0000-0001"),
            (51, 146, 460, "Universidade Federal de Minas Gerais"),
            (51, 162, 230, "Bruno Lima"),
            (51, 177, 510, "Engenheiro de produção (Universidade Estadual de São Paulo)."),
            (51, 190, 230, "E-mail: bruno@example.org"),
        ]
    )
    authors = [{"name": "Ana Gomes"}, {"name": "Bruno Lima"}]
    notes = portuguese_links._named_cards(article, 1, authors, {0, 1})
    assert [(q.people, q.value) for q in notes] == [({0}, "Universidade Federal de Minas Gerais")]


def test_pt_equal_counts_or_correspondence_do_not_establish_a_link():
    article = _native(
        [
            (51, 115, 480, "Ana Gomes, Bruno Lima"),
            (51, 130, 450, "Endereço para correspondência"),
            (51, 146, 410, "Universidade de Lisboa"),
            (51, 161, 410, "Universidade do Minho"),
        ]
    )
    authors = [{"name": "Ana Gomes"}, {"name": "Bruno Lima"}]
    notes = [affiliations.Note(r.text, [r], "", set(), "contact") for r in article.rows(1) if r.y >= 145]
    assert portuguese_links.supplement(article, authors, notes, 1) == notes


def test_pt_group_credit_needs_a_plural_role_and_contiguous_byline():
    authors = [{"name": "Ana Gomes"}, {"name": "Bruno Lima"}, {"name": "Maria Rosa", "markers": ["1"]}]
    for role, expected in (("Enfermeiros integrantes do grupo", True), ("Médica do grupo", False)):
        article = _native(
            [
                (51, 115, 450, "Ana Gomes, Bruno Lima, Maria Rosa1"),
                (51, 650, 510, "1 " + role + " de Saúde da Universidade do Porto."),
            ]
        )
        note = affiliations.Note("Universidade do Porto", [article.rows(1)[-1]], "1", set(), "note")
        result = portuguese_links._collective(article, 1, authors, [note])
        assert bool(result) is expected
        if result:
            assert result[0].people == {0, 1, 2}


def test_pt_explicit_other_authors_do_not_inherit_the_first_laboratory():
    article = _native(
        [
            (51, 115, 440, "Ana Gomes*, João Pereira, Maria Silva"),
            (
                51,
                640,
                465,
                "* Autor principal, coordenador do Laboratório de Música da Universidade de Lisboa.",
            ),
            (51, 653, 465, "Os demais autores são alunos de graduação da Escola de Música"),
            (51, 666, 465, "da UFRJ e bolsistas de Iniciação Científica do CNPq."),
        ]
    )
    authors = [{"name": "Ana Gomes", "markers": ["*"]}, {"name": "João Pereira"}, {"name": "Maria Silva"}]
    q = affiliations.Note(
        "Laboratório de Música da Universidade de Lisboa", [article.rows(1)[1]], "*", set(), "note"
    )
    result = portuguese_links.supplement(article, authors, [q], 1)
    assert [(item.value, item.people) for item in result] == [
        (q.value, {0}),
        ("Escola de Música da UFRJ", {1, 2}),
    ]
    authors[1]["markers"] = ["*"]
    assert not portuguese_links._other_authors(article, authors, [q])


def test_pt_role_groups_end_at_their_own_units():
    article = _native(
        [
            (
                51,
                115,
                550,
                (
                    "Ana Gomes, Mário Gomes, engenheiros-agrônomos, Seção de Florestas, "
                    "e Bruno Lima, engenheiro-agrônomo (2), Instituto de Botânica"
                ),
            ),
        ]
    )
    authors = [{"name": n} for n in ["Ana Gomes", "Mário Gomes", "Bruno Lima"]]
    result = portuguese_links._role_groups(article, 1, authors)
    assert [(q.people, q.value) for q in result] == [
        ({0, 1}, "Seção de Florestas"),
        ({2}, "Instituto de Botânica"),
    ]
    authors[0]["name"] = "André Gomes"
    assert not portuguese_links._role_groups(article, 1, authors)


def test_pt_star_disambiguation_requires_an_explicit_identity():
    authors = [
        {"name": "Alba Rosa", "markers": ["*"]},
        {"name": "Elisa Braga", "markers": ["**"]},
        {"name": "Mauro Lima", "markers": ["***"]},
    ]
    for address, expected in [("mauro.lima", True), ("meucontato", False), ("elisa.braga", False)]:
        article = _native(
            [
                (51, 115, 510, "Alba Rosa*, Elisa Braga**, Mauro Lima***"),
                (51, 650, 510, "* Professora da Universidade de Lisboa."),
                (51, 665, 510, "** Professora da Universidade de Coimbra."),
                (51, 680, 510, f"** Professor da Universidade do Porto. ({address}@example.org)."),
            ]
        )
        notes = portuguese_links._repeated_star(article, 1, authors, {"*", "**", "***"})
        assert bool(notes) is expected
        if expected:
            assert notes[-1].value == "Universidade do Porto" and notes[-1].people == {2}


def test_pt_bad_font_uses_exact_raw_byline_before_markdown_cleanup():
    article = _native(
        [
            (51, 115, 165, "Ańa PĎres Gomes*"),
            (51, 128, 172, "PĆĚđĔ LĎmĆ PĎres**"),
            (51, 650, 440, "* Universidade de Lisboa"),
            (51, 665, 440, "** Universidade de Coimbra"),
        ]
    )
    authors = [{"name": "Ana Pires Gomes", "markers": ["*"]}, {"name": "Paulo Lima Pires", "markers": []}]
    notes = [
        affiliations.Note(r.text.lstrip("* "), [r], r.text.split()[0], set(), "note")
        for r in article.rows(1)
        if r.y > 640
    ]
    article._ocr = {
        1: {
            "w": 600,
            "h": 800,
            "unified": [
                {"main_text": "Ana Pires Gomes (*)\nPaulo Lima Pires (**)", "box": [51, 115, 310, 136]},
                {
                    "main_text": "Ana Pires Gomes<sup>*</sup>\nPaulo Lima Pires<sup>**</sup>",
                    "box": [51, 115, 310, 136],
                },
            ],
        }
    }
    portuguese_links._printed_stars(article, 1, authors, notes)
    assert authors[1]["markers"] == ["**"]
    authors[1].update(name="Paulo Li Pires", markers=[])
    portuguese_links._printed_stars(article, 1, authors, notes)
    assert authors[1]["markers"] == []


def test_pt_numbered_ocr_clinical_roles_need_all_author_codes():
    article, _ = _case(
        "pt",
        [("Alba Rosa", ["1"]), ("Elisa Braga", ["3"])],
        [
            (115, "Alba Rosa1 e Elisa Braga3", "Text"),
            (610, "Realizado no Hospital Municipal", "Text"),
            (625, "(1) Chefe do Pronto Socorro Oftalmológico", "Footnote"),
            (640, "(2) Chefe da Secção de Córnea (3) Assistente da Secção de Retina", "Footnote"),
        ],
    )
    authors = [{"markers": ["1"]}, {"markers": ["3"]}]
    result = portuguese_links._clinical_posts(article, 1, authors, {"1", "3"})
    assert [(q.code, q.value) for q in result] == [
        ("1", "Pronto Socorro Oftalmológico"),
        ("3", "Secção de Retina"),
    ]
    authors[1]["markers"] = ["4"]
    assert not portuguese_links._clinical_posts(article, 1, authors, {"1", "4"})


def test_pt_shared_sidebar_must_be_an_uninterrupted_author_column():
    authors = [{"name": x} for x in ["Ana Silva", "Mauro Dias", "João Belo"]]
    for between, expected in [([], True), ([(51, 170, 194, "Correspondência")], False)]:
        article = _native(
            [
                (51, 115, 155, "Ana Silva"),
                (51, 130, 155, "Mauro Dias"),
                (51, 145, 155, "João Belo"),
                *between,
                (255, 175, 540, "Resumo"),
                (255, 195, 540, "Compara os resultados dos dois grupos."),
                (51, 245, 221, "Departamento de Saúde, Serviço"),
                (51, 255, 221, "de Cuidados da Santa Casa de Lisboa."),
            ]
        )
        result = portuguese_links._sidebar(article, 1, authors, {1, 2})
        assert bool(result) is expected
        if result:
            assert result[0].people == {1, 2}
            assert result[0].value.endswith("Santa Casa de Lisboa")


def test_pt_two_lecturers_with_distinct_employers_must_not_be_pooled():
    article = _native([(51, 115, 450, "Mauro Dias*, João Belo**")])
    authors = [{"name": "Mauro Dias", "markers": ["*"]}, {"name": "João Belo", "markers": ["**"]}]
    for second, expected in [("UFSC", True), ("UFMG", False)]:
        text = f"Prof. Dept. Ciências Sociais/UFSC e Prof. Depto. de Economia/{second}"
        row = _native([(51, 650, 440, text)]).rows(1)[0]
        note = affiliations.Note("UFSC", [row], "**", set(), "note")
        result = portuguese_links._joint_professors(article, 1, authors, [note])
        assert bool(result) is expected


def test_pt_shared_credit_comes_after_all_numbered_credentials():
    authors = [{"name": "Ana Braga", "markers": ["1"]}, {"name": "Maria Silva", "markers": ["2"]}]
    for sep, expected in [(" – ", True), (" ", False)]:
        article = _native(
            [
                (51, 115, 440, "Ana Braga1, Maria Silva2"),
                (
                    51,
                    650,
                    540,
                    "1. Doutoranda ana@example.org 2. Mestre silva@example.org"
                    + sep
                    + "Universidade de Lisboa.",
                ),
            ]
        )
        q = affiliations.Note("Universidade de Lisboa", [article.rows(1)[1]], "", set(), "note")
        result = portuguese_links._single_credit(article, 1, authors, [q])
        assert bool(result) is expected


def test_pt_current_post_precedes_an_earlier_degree():
    article = _native(
        [
            (51, 115, 340, "Ana Silva*, Elma Pereira**"),
            (51, 645, 510, "* Mestra em História pela UFRJ (2007). Professora da UFMG."),
            (51, 655, 510, "** Médica veterinária autônoma."),
        ]
    )
    q = affiliations.Note("UFRJ", [article.rows(1)[1]], "*", set(), "note")
    authors = [{"name": "Ana Silva", "markers": ["*"]}, {"name": "Elma Pereira", "markers": ["**"]}]
    portuguese_links._current_jobs(article, 1, authors, [q])
    assert q.value == "UFMG" and q.people == {0}


def test_pt_department_must_repeat_the_parent_school_to_be_shared():
    authors = [{"name": "Ana Silva", "markers": ["*"]}, {"name": "Maria Dias", "markers": []}]
    school = "Escola de Engenharia da Universidade de Lisboa"
    for parent, expected in [("Escola de Engenharia", True), ("Escola de Medicina", False)]:
        dept = "Departamento de Materiais da " + parent
        article = _native(
            [
                (51, 115, 440, "Ana Silva*; Maria Dias"),
                (51, 130, 410, school),
                (51, 145, 415, dept),
                (51, 159, 455, "*Autor correspondente: ana@example.org"),
            ]
        )
        q = affiliations.Note(school + " " + dept, article.rows(1)[1:3], "", set(), "byline")
        result = portuguese_links._single_credit(article, 1, authors, [q])
        assert bool(result) is expected
