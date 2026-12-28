"""Integration safeguards for signed notes vs. body citations."""

from copy import deepcopy

from layoutx.ru.source import Article

try:
    from layoutx.ru import note_credits as n
except ImportError:
    import note_credits as n


def page(*rows):
    return {
        "w": 600,
        "h": 805,
        "lines": [[x, y, x + 210, y + 9, size, 0, i, text] for i, (x, y, size, text) in enumerate(rows)],
    }


def note(raw, num="*", p=1):
    return {"raw": raw, "num": num, "page": p, "page_end": p, "uid": None}


def fixture(tmp_path, pages, notes=None, names=None):
    a = Article({"sha256": "hash", "pages": pages}, tmp_path)
    m = {
        "authors": [
            {"name": u, "markers": [mark] if mark else []} for u, mark in names or [("Ana Santos", "*")]
        ],
        "affiliations": [],
        "footnote_refs": notes or [note("Prof. Adjunto do Departamento de História.")],
        "citation_spans": [],
        "references": [],
    }
    return a, m


def test_signed_notes_are_pending_and_immutable(tmp_path):
    a, m = fixture(
        tmp_path,
        [
            page(
                (30, 82, 12, "O estudo considera os anos (1999) e (2008)."),
                (30, 750, 8, "* Prof. Adjunto do Departamento de História."),
            )
        ],
    )
    old = deepcopy(m)
    n.apply(a, m, "pt")
    assert old == m
    x = a.evidence["note_credits"]["notes"][0]
    assert x["role"] == "author_bio" and x["page"] == 1 and x["reading"] == "pdf"
    assert n._CITE in a.flags and not a.absences
    frozen = deepcopy((m, a.flags, a.changes, a.evidence))
    n.apply(a, m, "pt")
    assert frozen == (m, a.flags, a.changes, a.evidence)


def test_signed_note_and_real_explanatory_note_not_flagged(tmp_path):
    a, m = fixture(
        tmp_path,
        [page((22, 40, 10, "Régions (1950-1960)."))],
        [note("Université de Paris, France"), note("Le jour-visiteur correspond à douze heures.", "1")],
    )
    n.apply(a, m, "fr")
    assert not (a.flags or a.evidence or a.changes)


def test_biography_of_interviewee_is_not_an_author(tmp_path):
    raw = "Maria Pereira é Major de Infantaria do Exército."
    a, m = fixture(tmp_path, [page((24, 677, 9, "1 " + raw))], [note(raw, "1")])
    m["authors"] = []
    n.apply(a, m, "pt")
    assert a.evidence["note_credits"]["notes"][0]["role"] == "interviewee"
    assert not m["authors"] and "被访者" in a.flags[n._CITE]


def test_romanized_credit_and_quoted_locator(tmp_path):
    a, m = fixture(tmp_path, [page((20, 105, 10, "No tratado o conceito é “agir com cautela” (p. 78)."))])
    n.apply(a, m, "pt")
    (c,) = m["citation_spans"]
    assert c["citation_text"] == "(p. 78)" and c["raw"][slice(*c["offset"])] == "(p. 78)"
    assert not c["linked_refs"] and not a.flags and len(m["footnote_refs"]) == 1


def test_multiple_italic_titles_followed_by_real_dates(tmp_path):
    import fitz

    path = tmp_path / "sample.pdf"
    with fitz.open() as f:
        p = f.new_page(width=600, height=805)
        for i, (title, year) in enumerate([("Histoire des nations", 1905), ("O legado das cidades", 1931)]):
            p.insert_text((35, 110 + 24 * i), title, fontname="tiit", fontsize=11)
            p.insert_text((170, 110 + 24 * i), f"({year})", fontname="tiro", fontsize=11)
        f.save(path)
    a, m = fixture(
        tmp_path,
        [
            page(
                (22, 100, 11, "Na obra Histoire des nations (1905)"),
                (22, 124, 11, "ou em O legado das cidades (1931),"),
                (22, 168, 11, "a conferência da cidade (1970)."),
            )
        ],
    )
    a.source_pdf = path
    n.apply(a, m, "pt")
    assert [c["year"] for c in m["citation_spans"]] == ["1905", "1931"]
    assert not m["references"] and not a.flags


def test_signature_marks_require_matching_source_sequence(tmp_path):
    s1 = "Cirurgião vascular. Hospital Público do Norte."
    s2 = "Radiologista assistente. Hospital Público do Sul."
    source = page(
        (40, 691, 7, "1 " + s1), (40, 701, 7, "2 " + s2), (350, 691, 7, "Correspondência: Outro nome.")
    )
    a, m = fixture(tmp_path, [source], [note(s1 + " 2 " + s2, "1")], [("Marco Sá", "1"), ("José Costa", "2")])
    old = deepcopy(m)
    n.apply(a, m, "pt")
    assert [r["raw"] for r in m["footnote_refs"]] == [s1, s2]
    assert a.evidence["note_credits"]["previous_notes"] == old["footnote_refs"]
    assert n._CITE in a.flags
    a, m = fixture(
        tmp_path, [source], [note(s1 + " 2 " + s2, "1")], [("Manoel Sá", "1"), ("José Costa", "3")]
    )
    n.apply(a, m, "pt")
    assert len(m["footnote_refs"]) == 1


def test_stable_footnote_order_and_protect_manual_citations(tmp_path):
    a, m = fixture(tmp_path, [page((21, 60, 12, "Citação “direta a esta edição” (p. 11)."))])
    n.apply(a, m, "pt", protected={"citation_spans"})
    assert not a.changes and not a.flags
    m["citation_spans"] = [{"raw": "Manual"}]
    n.apply(a, m, "pt")
    assert not a.changes and not a.flags


def test_russian_signed_bios_and_institution_year(tmp_path):
    first = "Петров Петр Олегович — профессор кафедры финансов и экономики."
    second = "Орлова Анна Сергеевна — студентка 2 курса университета."
    a, m = fixture(
        tmp_path,
        [
            page(
                (40, 130, 12, "По данным Министерства (2021), экспорт вырос."),
                (40, 705, 9, "10 " + first),
                (40, 719, 9, "11 " + second),
            )
        ],
        [note(first + " <sup>11</sup> " + second, "10"), note(second, "11")],
        [("Петров П.О.", "10"), ("Орлова А.С.", "11")],
    )
    n.apply(a, m, "ru")
    assert m["footnote_refs"][0]["raw"] == first
    assert m["citation_spans"][0]["year"] == "2021"
    assert not a.flags
    notes = [note(first + " <sup>11</sup> " + second + " Дополнение.", "10"), note(second, "11")]
    assert notes == n._trim_repeated(notes)


def test_reference_title_and_year_must_match_uniquely(tmp_path):
    text = "Dans la dernière version (2012) du document « Étude des plantes agricoles », figure cet exemple."
    a, m = fixture(tmp_path, [page((18, 220, 12, text)), page()], [note("Université de Lyon, Lyon, France.")])
    ref = {
        "page": 2,
        "raw": "Dossier « Étude des plantes agricoles », mise à jour de 2012.",
        "num": 7,
        "uid": "unit",
    }
    m["references"] = [ref]
    n.apply(a, m, "fr")
    assert m["citation_spans"][0]["linked_refs"] == [{"num": 7, "index": 0, "uid": "unit"}]
    a, m = fixture(tmp_path, [page((18, 220, 12, text)), page()], [note("Université de Lyon, Lyon, France.")])
    m["references"] = [ref, deepcopy(ref)]
    n.apply(a, m, "fr")
    assert not m["citation_spans"] and n._CITE in a.flags


def test_chapter_without_author_is_not_a_citation(tmp_path):
    a, m = fixture(tmp_path, [page((30, 52, 12, "A discussão no capítulo 5 da Obra Geral, prossegue."))])
    n.apply(a, m, "pt")
    assert n._CITE in a.flags and not m["citation_spans"]


def test_law_header_is_not_enough(tmp_path):
    a, m = fixture(tmp_path, [page((25, 76, 11, "O texto da Lei nº 1.200, de 10 de março de 1952."))])
    n.apply(a, m, "pt")
    assert not m["citation_spans"] and n._CITE in a.flags
    a, m = fixture(
        tmp_path,
        [page((25, 118, 11, "Conforme determina o artigo 12 da Lei nº 1.200, de 10 de março de 1952."))],
    )
    n.apply(a, m, "pt")
    assert m["citation_spans"][0]["year"] == "1952" and not m["references"]


def test_numbered_quote_requires_true_elevated_glyphs(tmp_path):
    q = "“Uma referência direta suficientemente longa e destacada”1."
    p = page((21, 231, 11, q), (21, 451, 11, q))
    a, m = fixture(tmp_path, [p, page()])
    m["references"] = [{"num": 1, "style": "numbered", "page": 2, "uid": "r1"}]
    n.apply(a, m, "pt")
    assert not m["citation_spans"]
    p["superscripts"] = {str(i): ["1", q.replace("1", "")] for i in (0, 1)}
    a, m = fixture(tmp_path, [p, page()])
    m["references"] = [{"num": 1, "style": "numbered", "page": 2, "uid": "r1"}]
    n.apply(a, m, "pt")
    assert [r["linked_refs"][0]["uid"] for r in m["citation_spans"]] == ["r1", "r1"]


def test_russian_citation_cannot_link_to_wrong_date(tmp_path):
    words = "Постановлением Правительства РФ от 12.04.2018 № 332 предусмотрена льгота."
    bio = "Иванов Петр Андреевич — заведующий кафедрой."
    a, m = fixture(
        tmp_path,
        [page((51, 134, 10, words), (52, 726, 8, "7 " + bio)), page()],
        [note(bio, "7")],
        [("Иванов П.А.", "7")],
    )
    m["references"] = [
        {"raw": "Постановление Правительства РФ от 12.04.2020 № 332.", "page": 2, "uid": "r3", "num": 3}
    ]
    n.apply(a, m, "ru")
    assert m["citation_spans"][0]["year"] == "2018"
    assert not m["citation_spans"][0]["linked_refs"]


def test_author_unit_never_taken_from_funder_or_unmarked_peer(tmp_path):
    phrase = "C.O.R.A., 43, boulevard des Fleurs."
    sponsor = "Ministère de la recherche"
    rows = page(
        (52, 320, 10, "Grâce au concours financier du " + sponsor),
        (31, 569, 10, "J. Pitois et M. Lacoste*"),
        (32, 673, 8, "* " + phrase),
        (32, 727, 8, "Rev. Sciences, Suppl. 7, 1984."),
    )
    for lock in (set(), {"affiliations"}):
        a, m = fixture(
            tmp_path,
            [rows],
            [note(phrase), note("Rev. Sciences, Suppl. 7, 1984.")],
            [("J. Pitois", ""), ("M. Lacoste", "")],
        )
        m["affiliations"] = [sponsor]
        for u in m["authors"]:
            u["affiliation"] = sponsor
        n.apply(a, m, "fr", protected=lock)
        assert len(m["footnote_refs"]) == 1 and n._CITE in a.flags
        if lock:
            assert m["affiliations"] == [sponsor]
        else:
            assert [u["affiliation"] for u in m["authors"]] == [None, "C.O.R.A."]
            assert "author_affiliation" in a.flags


def test_manual_anchor_and_marked_note_are_excluded(tmp_path):
    a, m = fixture(tmp_path, [page((30, 220, 11, "Autora citada com frase marcada” (p. 22)."))])
    m["manual"] = True
    n.apply(a, m, "pt")
    assert not a.evidence
    m.pop("manual")
    m["footnote_refs"][0]["manual"] = True
    n.apply(a, m, "pt")
    assert not a.evidence


def test_two_pages_two_different_signatories(tmp_path):
    x = "Accompagnateur en montagne"
    y = "Coordinateur du Centre de montagne"
    pages = [
        page((42, 100, 11, "par François MARTIN *"), (40, 740, 8, "* " + x)),
        page((42, 120, 11, "par Luc DURAND*"), (40, 740, 8, "* " + y)),
    ]
    a, m = fixture(tmp_path, pages, [note(x), note(y, p=2)], [("François Martin", "*")])
    m["affiliations"] = ["Centre de montagne"]
    m["authors"][0]["affiliation"] = "Centre de montagne"
    n.apply(a, m, "fr")
    assert len(m["footnote_refs"]) == 2
    assert not m["affiliations"] and not m["authors"][0]["affiliation"]
    assert "affiliations" in a.flags and n._CITE in a.flags
    assert len(a.evidence["note_credits"]["separate_signatures"]) == 2


def test_edition_year_cannot_be_inferred_from_reviewed_chapter_period(tmp_path):
    a, m = fixture(
        tmp_path,
        [
            page(
                (
                    20,
                    145,
                    11,
                    "No capítulo 2 desta mesma obra, intitulado “A república (1820-1830)”, Ferreira comenta.",
                )
            )
        ],
    )
    n.apply(a, m, "pt")
    (q,) = m["citation_spans"]
    assert q["authors"] == ["Ferreira"] and q["year"] is None


def test_decree_identifier_variants_require_review(tmp_path):
    signed = "Иванов Антон Петрович — профессор университета."
    a, m = fixture(
        tmp_path,
        [
            page(
                (30, 57, 10, "Указа № 930, указанного выше."),
                (30, 81, 10, "Указом Президента РФ от 7 июня 2020 г. № 9301 определена цель."),
                (41, 725, 8, "1 " + signed),
            )
        ],
        [note(signed, "1")],
        [("Иванов А.П.", "1")],
    )
    n.apply(a, m, "ru")
    (q,) = m["citation_spans"]
    assert "№ 9301" in q["citation_text"] and "№ 930" in a.flags[n._CITE]


def test_russian_legal_title_can_continue_in_a_second_column(tmp_path):
    signed = "Кузнецов Петр Сергеевич — сотрудник института."
    a, m = fixture(
        tmp_path,
        [
            page(
                (20, 674, 10, "Постановлением Правительства РФ от"),
                (315, 45, 10, "11.08.2015 № 205, установлено правило."),
                (40, 760, 9, "4 " + signed),
            ),
            page(),
        ],
        [note(signed, "4")],
        [("Кузнецов П.С.", "4")],
    )
    m["references"] = [
        {
            "raw": "Постановление Правительства Российской Федерации от 11 августа 2015 г. № 205.",
            "page": 2,
            "num": 1,
            "uid": "r1",
        }
    ]
    n.apply(a, m, "ru")
    (q,) = m["citation_spans"]
    assert q["linked_refs"][0]["uid"] == "r1"
    sites = a.evidence["citation_spans"]["locations"][0]
    assert len(sites["segments"]) == 2
    assert sites["box"] == q["box"] and q["box"][1] > 600


def test_target_year_in_title_is_not_issue_year(tmp_path):
    signed = "Кузнецов Петр Сергеевич — сотрудник института."
    a, m = fixture(
        tmp_path,
        [
            page(
                (20, 664, 10, "Согласно указу Президента России № 157 «О задачах развития"),
                (315, 44, 10, "регионов до 2030 года», подготовлены меры."),
                (40, 751, 9, "4 " + signed),
            )
        ],
        [note(signed, "4")],
        [("Кузнецов П.С.", "4")],
    )
    n.apply(a, m, "ru")
    (q,) = m["citation_spans"]
    assert not q["year"] and "2030" in q["citation_text"]
