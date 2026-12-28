"""Local French appointment evidence, references and column repair."""

from layoutx.latin import affiliations, french_units
from layoutx.latin.affiliations import Note
from layoutx.ru.source import Article


def _fixture(*pages, names=("Anne Roy",), journal="Revue des plantes"):
    body = {"sha256": "1" * 64, "pages": []}
    ocr = {}
    for p, rows in enumerate(pages, 1):
        native, blocks = [], []
        for j, item in enumerate(rows):
            x, y, text = item
            width = min(490, 5 * len(text))
            native.append([x, y, x + width, y + 10, 10, 0, j, text])
            blocks.append(
                {"uid": f"q{p}_{j}", "type": "Text", "main_text": text, "box": [x, y, x + width, y + 10]}
            )
        body["pages"].append({"w": 600, "h": 800, "lines": native})
        ocr[p] = {"w": 600, "h": 800, "unified": blocks}
    a = Article(body, ".")
    a._ocr = ocr
    a.profile = a.language = "fr"
    a.byline_rows = a.rows(1)[:1]
    meta = {
        "title": {"value": "Le climat en forêt"},
        "journal": {"value": journal},
        "authors": [{"name": n, "markers": [], "affiliation": None} for n in names],
    }
    return a, meta


def _review(a, m, *pairs):
    notes = [Note(value, [a.rows(page)[i]], "", {0}, "signature") for page, i, value in pairs]
    return french_units.refine(a, m, notes, [])


def test_spaced_foreign_address_is_shared_when_the_star_only_marks_correspondence():
    a, m = _fixture(
        [
            (80, 135, "Anne Roy"),
            (175, 136, "Marc Dupont"),
            (75, 192, "North-West University, Department of Botany, 14100 Dover, UK"),
            (130, 220, "(Received 2 January 1992, accepted 5 March 1992)"),
            (40, 735, "* Correspondance et tirés à part"),
        ],
        names=("Anne Roy", "Marc Dupont"),
    )
    m["authors"][0]["markers"] = ["*"]
    affiliations.apply(a, m)
    assert m["affiliations"] == ["North-West University, Department of Botany"]
    assert all(u["affiliation"] == m["affiliations"][0] for u in m["authors"])
    assert m["authors"][0]["markers"] == ["*"]


def test_dated_scientific_address_does_not_steal_another_byline():
    a, m = _fixture(
        [
            (60, 80, "Anne Roy"),
            (60, 138, "Marc Dupont"),
            (60, 178, "ABCD, Station de génétique, BP32 72200 Le Mans, France"),
            (60, 203, "(Reçu le 2 février 2003)"),
        ]
    )
    assert not _review(a, m)
    b, m = _fixture(
        [
            (60, 138, "Anne Roy"),
            (60, 178, "ABCD, Station de génétique, BP32 72200 Le Mans, France"),
            (60, 203, "(Reçu le 2 février 2003)"),
        ]
    )
    assert [q.value for q in _review(b, m)] == ["ABCD, Station de génétique"]


def test_adjacent_company_and_university_are_not_assigned_by_name_order():
    a, m = _fixture(
        [
            (45, 105, "Anne Roy & Marc Dupont"),
            (45, 125, "Université de Nice, EFG Éditions ¢ Nantes"),
        ],
        names=("Anne Roy", "Marc Dupont"),
    )
    a._ocr[1]["unified"] = [
        {
            "uid": "paired",
            "box": [45, 105, 280, 140],
            "main_text": "Anne Roy & Marc Dupont Université de Nice, EFG Éditions – Nantes",
        }
    ]
    affiliations.apply(a, m)
    assert m["affiliations"] == ["Université de Nice", "EFG Éditions – Nantes"]
    assert all(not u["affiliation"] for u in m["authors"])
    assert "author_affiliation" in a.flags


def test_short_affiliation_blocks_must_follow_the_correct_signature():
    for text, expected in (
        ("Présidente de l’association botanique du Nord", "association botanique du Nord"),
        ("mairie de Chambéry", "mairie de Chambéry"),
        ("MNE / DPL / DPR", "MNE / DPL / DPR"),
        (", Docteure en droit, chercheure associée au A-Doc Paris2", "A-Doc Paris2"),
    ):
        a, m = _fixture([(65, 150, "Anne Roy " + text)])
        assert [q.value for q in _review(a, m)] == [expected]
        b, data = _fixture([(65, 150, "Anne Roy et Luc Merle " + text)])
        assert not _review(b, data)


def test_proceedings_rejoin_only_the_authors_column():
    a, m = _fixture(
        [
            (54, 310, "Anne Roy, Marc Dupont (Unité"),
            (54, 322, "associée de recherches DEF-"),
            (54, 334, "ABC, BP 10, 18200 Orval, France)"),
            (310, 310, "Alain Robert (Unité"),
            (310, 322, "associée de recherches XYZ, 17800 Pons)"),
        ],
        names=("Anne Roy", "Marc Dupont"),
    )
    (q,) = _review(a, m)
    assert q.value == "Unité associée de recherches DEF-ABC"
    assert q.people == {0, 1}
    assert all(r.x == 54 for r in q.rows)


def test_cross_page_unit_requires_matching_article_and_contributors():
    for title, names, expected in (
        ("Le climat en forêt", "Anne Roy, Marc Dupont", True),
        ("Un autre article", "Anne Roy, Marc Dupont", False),
        ("Le climat en forêt", "Daniel Robert, Marc Dupont", False),
    ):
        a, m = _fixture(
            [(310, 750, f"{title}. {names} (Unité asso-")],
            [(50, 65, "ciée de recherches DEF-ABC, BP 10, 18200 Orval, France)")],
            names=("Anne Roy", "Marc Dupont"),
        )
        notes = _review(a, m)
        assert bool(notes) is expected
        if expected:
            assert notes[0].value == "Unité associée de recherches DEF-ABC"
            assert [l.page for l in notes[0].rows] == [1, 2]


def test_mid_article_bio_separates_two_current_appointments_from_the_thesis():
    a, m = _fixture(
        [(45, 100, "Anne Roy")],
        [
            (
                45,
                240,
                ("Anne Roy est postdoctorante au Centre de recherche de Nice et chercheuse associée "
                "au Centre des plantes de Bordeaux. Elle a soutenu une thèse à Liège."),
            )
        ],
        [],
        [],
        [],
    )
    assert [q.value for q in _review(a, m)] == [
        "Centre de recherche de Nice",
        "Centre des plantes de Bordeaux",
    ]


def test_a_signed_current_employer_is_distinct_from_the_degree():
    a, m = _fixture(
        [(45, 100, "Anne Roy")],
        [
            (280, 300, "Anne ROY"),
            (280, 316, "Docteure en économie, Université de Paris."),
            (280, 330, "Depuis mai 2020, Consultante au sein du cabinet Cornu Conseil."),
        ],
    )
    assert [q.value for q in _review(a, m)] == ["cabinet Cornu Conseil"]


def test_current_director_must_be_the_author():
    for current in ("l’auteure", "Marie Louis"):
        a, m = _fixture(
            [(45, 100, "Anne Roy")],
            [
                (
                    45,
                    200,
                    (f"Paul Dubois, ancien directeur du Musée des fleurs, et {current}, "
                    "nouvelle directrice de ce musée."),
                )
            ],
        )
        assert [q.value for q in _review(a, m)] == (["Musée des fleurs"] if current == "l’auteure" else [])


def test_previous_office_and_ambiguous_address_require_review_with_evidence():
    for phrase in (
        "est ancienne directrice du Centre des arts, auditrice de la 7e session du CRE.",
        "1 1 - Laurière, 87240 Ambazac, France - E-mail : a@example.test",
    ):
        a, m = _fixture(
            [(40, 75, "Anne Roy"), (40, 210, "Les plantes sont décrites dans le texte. " * 5)],
            [(35, 360, "Anne Roy " + phrase)],
        )
        affiliations.apply(a, m)
        assert not m["affiliations"]
        assert "affiliations" in a.flags and "affiliations" not in a.absences
        assert phrase in a.evidence["affiliation_candidates"][0]["quote"]


def test_bibliographic_degree_on_previous_line_does_not_give_author_an_affiliation():
    a, m = _fixture(
        [(40, 90, "Anne Roy")],
        [
            (40, 330, "Roy, Anne (2007). La flore et le climat. Thèse de"),
            (40, 343, "doctorat, Université des Alpes, 255 p."),
        ],
    )
    assert not _review(a, m, (2, 1, "Université des Alpes, 255 p"))


def test_photograph_and_publisher_are_not_appointments():
    a, m = _fixture(
        [
            (40, 90, "Anne Roy"),
            (40, 255, "Éditeur"),
            (40, 268, "Département des sciences de la vie"),
            (40, 550, "Photo Anne Roy - CNRS"),
            (40, 570, "Musée des Beaux-Arts. Huile sur toile, 72 × 32 cm."),
        ]
    )
    assert not _review(
        a, m, (1, 2, "Département des sciences de la vie"), (1, 3, "CNRS"), (1, 4, "Musée des Beaux-Arts")
    )


def test_footnote_matches_pin_number_and_retains_evidence():
    a, m = _fixture(
        [(40, 90, "Anne Roy")],
        [
            (350, 375, "Anne Roy7"),
            (40, 670, "7. Sociologue, chercheuse associée au CEM (Centre des mondes – UMR 101)."),
        ],
    )
    (q,) = _review(a, m)
    assert q.value == "CEM (Centre des mondes – UMR 101)"
    assert q.people == {0} and q.code == "7" and q.rows[0].page == 2


def test_another_person_number_leaves_a_footnote_unassigned():
    a, m = _fixture(
        [(40, 90, "Anne Roy")],
        [
            (350, 375, "Luc Morel7"),
            (40, 670, "7. Sociologue, chercheur associé au CEM (Centre des mondes – UMR 101)."),
        ],
    )
    assert not _review(a, m)


def test_saved_markers_take_precedence_over_native_column_order():
    a, m = _fixture(
        [
            (30, 110, "Anne Roy1, Marc Dupont2"),
            (30, 132, "1 Laboratoire de physique, Université du Midi"),
            (30, 146, "2 Laboratoire de chimie, Université des Alpes"),
        ],
        names=("Anne Roy", "Marc Dupont"),
    )
    for i, u in enumerate(m["authors"]):
        u["markers"] = [str(i + 1)]
    affiliations.apply(a, m)
    one, two = m["authors"]
    assert "physique" in one["affiliation"] and "chimie" in two["affiliation"]


def test_narrow_signed_column_unwraps_and_stops_at_an_address():
    a, m = _fixture(
        [(43, 90, "Anne Roy")],
        [
            (375, 220, "Anne ROY"),
            (375, 232, "Conservatoire bota-"),
            (375, 244, "nique de montagne"),
            (375, 256, "18 rue du Moulin"),
            (30, 234, "Le reste de la page présente les différents résultats."),
        ],
    )
    (q,) = _review(a, m, (2, 1, "Conservatoire bota"))
    assert q.value == "Conservatoire botanique de montagne"
    assert [r.x for r in q.rows] == [375, 375]


def test_separate_authors_keep_their_own_labs_and_codes():
    a, m = _fixture(
        [(40, 100, "Anne Roy, Luc Morel")],
        [
            (70, 305, "Anne Roy"),
            (70, 320, "Institut des études marines"),
            (70, 360, "Luc Morel"),
            (70, 375, "Section de géologie"),
        ],
        names=("Anne Roy", "Luc Morel"),
    )
    qs = _review(a, m, (2, 1, "Institut des études marines"))
    assert {q.value: q.people for q in qs} == {
        "Institut des études marines": {0},
        "Section de géologie": {1},
    }


def test_journal_name_can_be_an_organization_only_at_a_real_signature():
    a, m = _fixture([(40, 90, "Anne Roy"), (40, 690, "Revue des plantes, t. IV, n° 2, 1995")])
    assert not _review(a, m, (1, 1, "Revue des plantes"))
    b, m = _fixture([(40, 90, "Anne Roy"), (40, 105, "Présidente de Revue des plantes")])
    assert [q.value for q in _review(b, m)] == ["Revue des plantes"]


def test_only_current_position_survives_in_graduation_bio():
    a, m = _fixture(
        [(40, 90, "Anne Roy")],
        [
            (
                40,
                490,
                (
                    "Anne Roy est diplômée de l’Université de Marseille. "
                    "Elle est chercheuse associée au laboratoire de chimie (UMR 711)."
                ),
            ),
        ],
    )
    qs = _review(a, m, (2, 0, "Université de Marseille"))
    assert [q.value for q in qs] == ["laboratoire de chimie (UMR 711)"]


def test_personal_credentials_and_street_do_not_leak_into_the_unit():
    a, m = _fixture(
        [(40, 90, "Anne Roy")],
        [
            (40, 390, "Anne Roy est directrice du laboratoire des plantes, titulaire d’un DEA."),
            (40, 420, "Université des Alpes, 8 bis, impasse de la Tour"),
        ],
    )
    qs = _review(
        a,
        m,
        (2, 0, "laboratoire des plantes, titulaire d’un DEA"),
        (2, 1, "Université des Alpes, 8 bis, impasse de la Tour"),
    )
    assert [q.value for q in qs] == ["laboratoire des plantes", "Université des Alpes"]


def test_author_is_distinct_from_a_member_of_the_scientific_committee():
    a, m = _fixture(
        [(40, 90, "Anne Roy")],
        [
            (40, 360, "Comité scientifique"),
            (40, 375, "Robert Martin (Université du Midi)"),
            (40, 390, "Pour toute information complémentaire, s’adresser à :"),
            (40, 405, "Université des Alpes, 2 rue du Parc"),
        ],
    )
    assert not _review(a, m, (2, 1, "Université du Midi"), (2, 3, "Université des Alpes"))


def test_former_and_current_degree_offices_are_not_inferred_from_domains():
    a, m = _fixture([(40, 110, "Anne Roy"), (40, 122, "anne.roy@univ-exemple.fr")])
    assert not _review(a, m)


def test_new_article_boundaries_exclude_unrelated_papers():
    a, m = _fixture(
        [(40, 90, "Anne Roy"), (40, 105, "Université des Arts")],
        [(40, 90, "Anne Roy"), (40, 105, "Université des Sciences")],
        [(40, 90, "Anne Roy"), (40, 105, "Université des Alpes")],
    )
    a.article_start = 2
    a.count = 2
    qs = _review(a, m)
    assert [q.value for q in qs] == ["Université des Sciences"]
    assert all(q.rows[0].page == 2 for q in qs)


def test_evidence_for_each_excluded_footnote_and_unresolved_candidate_is_retained():
    a, m = _fixture([(40, 92, "Anne Roy")])
    checked = french_units.review_possible(
        m,
        [
            (1, "12. Paul Michel, professeur à l’Université de Bordeaux."),
            (1, "13. Anne Roy, professeure à l’Université de Nantes."),
            (1, "14. Chercheuse associée au laboratoire ADEF."),
        ],
        a,
    )
    assert checked.excluded == [(1, "脚注明确介绍了其他人")]
    assert len(checked) == 2
    assert "Anne Roy" in checked[0][1]


def test_self_citation_rejected_even_when_the_title_is_truncated():
    a, m = _fixture(
        [(40, 90, "Anne Roy")], journal="Annuaire de l'École des hautes études, section régionale"
    )
    pending = french_units.review_possible(
        m,
        [
            (1, "Anne Roy, « Une étude », Annuaire de l’École des hautes études"),
            (1, "Roy Anne. Conférence du soir. In: École des hautes études, section"),
            (1, "Anne Roy, Institut des arts, professeure à l’École des hautes études"),
        ],
        a,
    )
    assert list(pending) == [(1, "Anne Roy, Institut des arts, professeure à l’École des hautes études")]
    assert pending.excluded == [(1, "本文引用格式内的刊名")]


def test_shared_unit_explicitly_repeated_after_each_name():
    a, m = _fixture(
        [
            (
                40,
                108,
                (
                    "Anne Roy, doctorante en droit public, CEJP (EA 7001), Université de Nantes "
                    "et Luc Morel, doctorant en droit public, CEJP (EA 7001), Université de Nantes"
                ),
            ),
        ],
        names=("Anne Roy", "Luc Morel"),
    )
    qs = _review(a, m, (1, 0, "EA 7001), Université de Nantes et"))
    assert [(q.value, q.people) for q in qs] == [("CEJP (EA 7001), Université de Nantes", {0, 1})]


def test_dingbat_footnote_and_personal_degree_do_not_displace_an_appointment():
    a, m = _fixture(
        [
            (40, 108, "Anne ROY\uf02a"),
            (40, 122, "Luc MOREL\uf02a\uf02a"),
            (
                40,
                685,
                (
                    "\uf02a Docteure en droit de l’Université du Nord, Professeure à la "
                    "Faculté de droit de l’Université du Sud."
                ),
            ),
            (40, 701, "\uf02a\uf02a Assistant en master de l’École des arts."),
        ],
        names=("Anne Roy", "Luc Morel"),
    )
    notes = [Note("Université du Nord", [a.rows(1)[2]], "*", set(), "note")]
    qs = french_units.refine(a, m, notes, [])
    assert [q.value for q in qs] == ["Faculté de droit de l’Université du Sud", "École des arts"]
    assert [u["markers"] for u in m["authors"]] == [["*"], ["**"]]


def test_acronym_preceding_research_number_is_retained():
    a, m = _fixture(
        [(40, 90, "Anne Roy")],
        [
            (40, 90, "Anne Roy"),
            (40, 105, "Docteure en sciences du vivant, enseignante, BioLAB (UMR 6688)"),
        ],
    )
    (q,) = _review(a, m, (2, 1, "UMR 6688"))
    assert q.value == "BioLAB (UMR 6688)"


def test_obituary_does_not_assign_the_deceased_persons_school_to_the_author():
    a, m = _fixture(
        [(40, 84, "Anne Roy")],
        [
            (40, 90, "IN MEMORIAM"),
            (40, 120, "Luc MOREL (1900–1970)"),
            (40, 211, "lycée des Alpes à Lyon. Après le concours de l’École des arts,"),
        ],
    )
    a.article_start = 2
    q = Note("lycée des Alpes à Lyon", [a.rows(2)[2]], "", set(), "byline")
    assert not french_units.refine(a, m, [q], [])


def test_a_postal_code_does_not_terminate_a_research_unit_number():
    a, m = _fixture([(40, 101, "Anne Roy, ADEF, UMR 7643, Aix-Marseille Université, F-13000 Marseille.")])
    (q,) = _review(a, m, (1, 0, "UMR"))
    assert q.value == "ADEF, UMR 7643, Aix-Marseille Université"


def test_same_row_unmarked_and_marked_people_use_distinct_contact_rows():
    a, m = _fixture(
        [
            (40, 101, "Anne Roy"),
            (102, 101, "Luc Morel"),
            (40, 117, "COBIO, Service agronomique, B.P. 110, F 92202 Paris Cedex"),
            (40, 128, "(*) DB/LAB, CEN Montpellier, F 34980 Montpellier Cedex"),
        ],
        names=("Anne Roy", "Luc Morel"),
    )
    m["authors"][1]["markers"] = ["*"]
    qs = _review(a, m)
    assert [(q.value, q.people) for q in qs] == [
        ("COBIO, Service agronomique", {0}),
        ("DB/LAB, CEN Montpellier", {1}),
    ]


def _resolve_links(texts, initial, names=("Anne Roy", "Luc Morel"), markers=None, spacing=17):
    from layoutx.latin import french_links
    from layoutx.latin.links import connect

    a, meta = _fixture([(50, 100 + i * spacing, t) for i, t in enumerate(texts)], names=names)
    people = meta["authors"]
    for i, codes in (markers or {}).items():
        people[i]["markers"] = codes
    notes = [Note(unit, [a.rows(1)[row]], code, set(), reason) for row, unit, code, reason in initial]
    notes = affiliations._distinct(french_links.reconcile(a, meta, notes, 1))
    affiliations._link(people, notes)
    connect(a, people, notes)
    return [u.get("affiliation") for u in people], people, a.evidence.get("fr_author_links", [])


def test_superscripts_match_printed_unit_codes_in_non_numeric_order():
    result, authors, proof = _resolve_links(
        [
            "Anne Roy<sup>b</sup>, Luc Morel<sup>a</sup>",
            "<sup>a</sup>Université des Landes",
            "<sup>b</sup>Institut des sols",
        ],
        [(1, "Université des Landes", "a", "note")],
    )
    assert result == ["Institut des sols", "Université des Landes"]
    assert [u["markers"] for u in authors] == [["b"], ["a"]]
    assert proof and all(q["page"] == 1 and q["quote"] for q in proof)


def test_inverted_signature_initials_link_to_marked_company_not_street():
    result, _, proofs = _resolve_links(
        [
            "Roy A.<sup>1</sup>, Morel L.<sup>2</sup>",
            "<sup>1</sup> Sol Vert SAS, 48 boulevard de la Gare, 73000 Chambéry",
            "<sup>2</sup> Université des Landes, Lyon",
        ],
        [(2, "Université des Landes", "2", "note")],
    )
    assert result == ["Sol Vert SAS", "Université des Landes"]
    assert any(note["rule"] == "fr_numbered_unit" for note in proofs)


def test_repeated_stars_are_distinct_when_ocr_markdown_would_strip_them():
    result, _, _ = _resolve_links(
        [
            "Anne Roy<sup>∗</sup>, Luc Morel<sup>∗∗</sup>",
            "<sup>∗</sup>Solvert",
            "<sup>∗∗</sup>CNRS",
        ],
        [(2, "CNRS", "**", "note")],
    )
    assert result == ["Solvert", "CNRS"]


def test_technical_contributor_without_a_marker_stays_unresolved():
    result, _, _ = _resolve_links(
        [
            "Anne Roy (1), Luc Morel (2)",
            "avec la collaboration technique de M. Perron",
            "(1) Institut de physique",
            "(2) Université des Landes",
        ],
        [(2, "Institut de physique", "1", "note"), (3, "Université des Landes", "2", "note")],
        names=("Anne Roy", "Luc Morel", "Marc Perron"),
    )
    assert result == ["Institut de physique", "Université des Landes", None]


def test_postal_address_and_street_alone_are_not_a_numbered_employer():
    result, _, _ = _resolve_links(
        [
            "Anne Roy (1), Luc Morel (2)",
            "(1) Le Val Fleuri. F-31300 Toulouse, France",
            "(2) Université des Landes",
        ],
        [(2, "Université des Landes", "2", "note")],
        markers={0: ["1"], 1: ["2"]},
    )
    assert result == [None, "Université des Landes"]


def test_unknown_star_is_not_interpreted_as_author_correspondence():
    result, _, _ = _resolve_links(
        [
            "Anne Roy *, Luc Morel",
            "Institut de physique, 06000 Nice, France",
            "* Une autre étude portera sur les plantes.",
        ],
        [(1, "Institut de physique", "", "byline")],
        markers={0: ["*"]},
        spacing=62,
    )
    assert result == [None, "Institut de physique"]


def test_star_with_explicit_reprint_note_preserves_the_common_employer():
    result, authors, proof = _resolve_links(
        [
            "Anne Roy *, Luc Morel",
            "Institut de physique, 06000 Nice, France",
            "* Correspondance et tirés à part",
        ],
        [(1, "Institut de physique", "", "byline")],
        markers={0: ["*"]},
        spacing=62,
    )
    assert result == ["Institut de physique"] * 2
    assert authors[0]["markers"] == ["*"]
    assert any(q["rule"] == "fr_shared_byline" for q in proof)


def test_two_adjacent_email_signatures_with_one_joint_department():
    result, _, _ = _resolve_links(
        [
            "Anne Roy anne@roya.fr",
            "Luc Morel luc@morel.fr",
            "*Institut de physique, Université de Brest",
        ],
        [(2, "Institut de physique, Université de Brest", "*", "note")],
    )
    assert result == ["Institut de physique, Université de Brest"] * 2


def test_calendar_or_issue_after_an_email_is_not_an_institution():
    result, _, _ = _resolve_links(
        [
            "Anne Roy (1), Luc Morel (2)",
            "(1) Université de Lille",
            "luc.morel@exemple.fr",
            "SOCIOLOGIE, 2020, vol. 11, 367-384",
        ],
        [(1, "Université de Lille", "1", "note")],
        markers={0: ["1"], 1: ["2"]},
    )
    assert result == ["Université de Lille", None]


def test_split_signature_card_keeps_teacher_and_author_apart():
    result, _, _ = _resolve_links(
        [
            "Anne Roy (1), Luc Morel",
            "(1) Université de Lille",
            "Luc Morel",
            "IREM de la Réunion",
        ],
        [(1, "Université de Lille", "1", "note")],
        markers={0: ["1"]},
    )
    assert result == ["Université de Lille", "IREM de la Réunion"]


def test_repeated_person_name_is_not_an_acronym_on_their_contact_card():
    result, _, _ = _resolve_links(
        [
            "Anne Roy (1), Luc Morel",
            "(1) Université de Lille",
            "Luc Morel",
            "MOREL LUC",
        ],
        [(1, "Université de Lille", "1", "note")],
        markers={0: ["1"]},
    )
    assert result == ["Université de Lille", None]


def test_author_directory_on_two_pages_excludes_the_journal_publisher():
    from layoutx.latin import french_links

    a, m = _fixture(
        [
            (45, 85, "Anne Roy et Luc Morel"),
            (45, 385, "Éditeur"),
            (45, 400, "Université de Bordeaux"),
        ],
        [(50, 630, "AUTEURS"), (50, 660, "ANNE ROY"), (50, 680, "Université de Brest")],
        [(50, 70, "LUC MOREL"), (50, 90, "UMR POLAR, Université de Brest")],
        names=("Anne Roy", "Luc Morel"),
    )
    notes = [
        Note("Université de Bordeaux", [a.rows(1)[2]], "", set(), "byline"),
        Note("Université de Brest", [a.rows(2)[2]], "", {0}, "signature"),
    ]
    actual = french_links.reconcile(a, m, notes, 1)
    affiliations._link(m["authors"], actual)
    assert [q.value for q in actual] == ["Université de Brest", "UMR POLAR, Université de Brest"]
    assert [u["affiliation"] for u in m["authors"]] == [q.value for q in actual]


def test_shared_team_in_one_column_stops_before_postcode_and_other_author():
    from layoutx.latin import french_links

    a, m = _fixture(
        [(50, 112, "Anne Roy, Luc Morel et Joël Perez")],
        [
            (35, 300, "Anne ROY – Luc MOREL"),
            (55, 310, "UMR Écologie des sols"),
            (58, 320, "CNRS INRA"),
            (55, 330, "Campus central"),
            (52, 340, "F-35000 Rennes"),
            (335, 300, "Joël PEREZ"),
            (335, 310, "Université de Brest"),
        ],
        names=("Anne Roy", "Luc Morel", "Joël Perez"),
    )
    notes = [
        Note("CNRS INRA Campus central", [a.rows(2)[2]], "", {1}, "signature"),
        Note("Université de Brest", [a.rows(2)[6]], "", {2}, "signature"),
    ]
    french_links._joint_signature(a, m["authors"], notes, [1, 2])
    affiliations._link(m["authors"], notes)
    unit = "UMR Écologie des sols, CNRS INRA"
    assert [u["affiliation"] for u in m["authors"]] == [unit, unit, "Université de Brest"]
    assert a.evidence["fr_author_links"][0]["quote"].count("Anne ROY") == 1


def test_name_consonant_discrepancy_needs_independent_body_byline():
    from layoutx.latin import french_links

    authors = [{"name": "Éloïse Morrel"}]
    assert french_links._name_index("ÉLOÏSE MOREL", authors) is None
    assert french_links._name_index("ÉLOÏSE MOREL", authors, "eloisemorel") == 0
    authors.append({"name": "Éloïse Morell"})
    assert french_links._name_index("ÉLOÏSE MOREL", authors, "eloisemorel") is None


def test_a_cohort_needs_a_printed_university_not_just_the_programme():
    from layoutx.latin import french_links

    for campus in ("Université", "Centre-ville"):
        a, m = _fixture(
            [
                (40, 250, "Anne ROY"),
                (40, 261, "Luc MOREL"),
                (40, 272, "Étudiants Master 2"),
                (40, 283, "Écologie"),
                (40, 294, "Promotion 2020-2021"),
                (40, 305, "Aix-Marseille"),
                (40, 316, campus),
            ],
            names=("Anne Roy", "Luc Morel"),
        )
        notes = []
        french_links._joint_signature(a, m["authors"], notes, [1])
        if campus == "Université":
            assert notes[0].value == "Aix-Marseille Université"
            assert notes[0].people == {0, 1}
        else:
            assert notes == []
