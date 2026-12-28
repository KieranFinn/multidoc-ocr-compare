"""No sample identifiers or external data are required."""

from copy import deepcopy

from layoutx.ru.source import Article

from layoutx.latin import pt_review as review


def page(*records):
    source = {"w": 600, "h": 800, "lines": [], "superscripts": {}}
    for i, (x, y, size, group, text, *extra) in enumerate(records):
        source["lines"].append([x, y, x + 180, y + size, size, 0, group, text])
        if extra:
            source["superscripts"][str(i)] = extra
    return source


def article(*pages):
    a = Article({"pages": list(pages), "sha256": "b" * 64}, ".")
    a.profile = a.language = "pt"
    a.start = 1
    a._ocr = {i + 1: {"w": 600, "h": 800, "unified": []} for i in range(len(pages))}
    m = {"authors": [], "affiliations": [], "references": [], "citation_spans": [], "footnote_refs": []}
    a.absent(m, "citations_or_footnotes", "原文未见标记", "pt_no_citations_or_notes", [1])
    return a, m


def test_signed_lab_roles_require_complete_occupations():
    a, m = article(
        page(
            (26, 100, 10, 1, "Ana Maia1"),
            (26, 114, 10, 2, "Rui Gomes2"),
            (26, 138, 8, 3, "Laboratório de Análise Clínica – Hospital de Coimbra."),
            (26, 161, 8, 4, "1Farmacêutica-bioquímica"),
            (26, 171, 8, 4, "2Técnico em Patologia Clínica"),
        )
    )
    unit = "Laboratório de Análise Clínica – Hospital de Coimbra"
    m["affiliations"] = [unit]
    m["authors"] = [
        {"page": 1, "name": "Ana Maia", "markers": ["1"], "affiliation": None},
        {"page": 1, "name": "Rui Gomes", "markers": ["2"], "affiliation": unit},
    ]
    a.flags["author_affiliation"] = "需核对"
    a.pages[0]["lines"][-1][-1] = "2Hospital de Medicina"
    review.apply(a, m)
    assert m["authors"][0]["affiliation"] is None and "author_affiliation" in a.flags
    a.pages[0]["lines"][-1][-1] = "2Técnico em Patologia Clínica"
    review.apply(a, m)
    assert m["authors"][0]["affiliation"] == unit and "author_affiliation" not in a.flags
    assert a.evidence["affiliations"]["roles"][0]["marker"] == "1"


def test_site_and_support_cannot_become_author_links():
    a, m = article(page((35, 670, 8, 3, "1Bolsista Jovem Pesquisador/ Fundação.")))
    a.flags["author_affiliation"] = a.flags["affiliations"] = "待核"
    a.evidence["study_site"] = {
        "page": 1,
        "quote": "Trabalho realizado no Hospital Clínico.",
        "rule": "pt_study_site",
    }
    m["authors"] = [{"name": "Ana Sousa", "page": 1, "markers": ["1"], "affiliation": None}]
    review.apply(a, m)
    assert not m["affiliations"] and not m["authors"][0]["affiliation"]
    assert "资助" in a.evidence["link_review"]["reason"]
    assert "Hospital Clínico" in a.flags["affiliations"]


def test_quoted_work_needs_a_named_creator_and_a_title():
    a, m = article(
        page(
            (35, 140, 10, 2, 'O artigo de Dias, "Tecnologia e educação", marcou um período.'),
            (35, 151, 10, 2, 'O artigo de Dias em 2000 e o livro "Obra coletiva" são distintos.'),
        )
    )
    review.apply(a, m)
    assert len(m["citation_spans"]) == 1
    c = m["citation_spans"][0]
    assert c["authors"] == ["Dias"] and not m["references"]
    assert c["raw"][slice(*c["offset"])] == 'O artigo de Dias, "Tecnologia e educação"'
    assert "citations_or_footnotes" not in a.absences
    before = deepcopy(m)
    review.apply(a, m)
    assert m == before


def test_linked_statute_requires_matching_act_not_text_of_amendment():
    act = "Lei n. 1.111, de 3 de março de 2011"
    a, m = article(
        page(
            (35, 110, 9, 1, "O tema é disciplinado nos termos da " + act + "."),
            (35, 160, 9, 2, "REFERÊNCIAS"),
            (35, 181, 9, 3, "BRASIL. " + act + ". Diário Oficial."),
        )
    )
    m["references"] = [{"page": 1, "raw": "BRASIL. Lei n. 2.222, de 2014. Altera a " + act}]
    review.apply(a, m)
    assert not m["citation_spans"]
    m["references"].append({"page": 1, "raw": "BRASIL. " + act})
    review.apply(a, m)
    assert len(m["citation_spans"]) == 1
    assert m["citation_spans"][0]["linked_refs"][0]["index"] == 1


def test_only_an_exhaustive_raised_series_maps_to_the_bibliography():
    a, m = article(
        page(
            (
                45,
                205,
                10,
                1,
                "O trabalho descreve três resultados principais 1,2.",
                "1,2",
                "O trabalho descreve três resultados principais .",
            ),
            (
                45,
                219,
                10,
                1,
                "Outras pesquisas confirmam resultados anteriores 3.",
                "3",
                "Outras pesquisas confirmam resultados anteriores .",
            ),
        ),
        page((45, 122, 11, 1, "Referências")),
    )
    m["references"] = [{"page": 2, "num": q} for q in (1, 2, 3)]
    raised = a.pages[0]["superscripts"].pop("1")
    review.apply(a, m)
    assert not m["citation_spans"]
    a.pages[0]["superscripts"]["1"] = raised
    review.apply(a, m)
    assert [c["citation_text"] for c in m["citation_spans"]] == ["1,2", "3"]
    assert [r["num"] for c in m["citation_spans"] for r in c["linked_refs"]] == [1, 2, 3]


def test_advisor_is_distinct_from_candidate_and_programme():
    a, m = article(
        page(
            (35, 30, 11, 1, "Resumo de Tese"),
            (35, 75, 10, 2, "Maria Lopes"),
            (35, 94, 10, 3, "Orientador"),
            (310, 101, 10, 4, "Resultados da pesquisa na outra coluna"),
            (35, 105, 10, 3, "Paulo Sousa"),
            (35, 560, 10, 6, "Tese de mestrado apresentada ao Programa de Pós-Graduação em Educação da"),
            (35, 571, 10, 6, "Faculdade de Estudos para obtenção do título de Mestre."),
        )
    )
    m["authors"] = [{"page": 1, "name": n, "affiliation": None} for n in ("Maria Lopes", "Paulo Sousa")]
    a.absent(m, "affiliations", "原文未列", "pt_no_printed_affiliation", [1])
    review.apply(a, m)
    assert [s["name"] for s in m["authors"]] == ["Maria Lopes"]
    assert a.evidence["thesis_advisor"]["name"] == "Paulo Sousa"
    assert not m["affiliations"] and "Faculdade de Estudos" in a.absences["affiliations"]["reason"]


def test_directory_rejects_single_reading_for_active_candidate():
    a, _m = article(page((44, 55, 10, 1, "Pes qui sa so bre o Rá dio")))
    line = a.rows(1)
    assert not review._respaced(line, {"a": ["Pesquisa sobre o Rádio"]})
    assert (
        review._respaced(line, {"a": ["Pesquisa sobre o Rádio"], "b": ["Pesquisa sobre o Rádio"]})
        == "Pesquisa sobre o Rádio"
    )
    assert not review._respaced(line, {"a": ["Pesquisa sobre o Rádio"], "b": ["Pesquisa sobre o Rio"]})


def test_commentary_separates_numbering_without_mutating_references():
    a, m = article(
        page(
            (100, 400, 8, 1, "LUISA LIMA"),
            (40, 410, 9, 2, "Referências"),
            (40, 420, 9, 2, "1. Gomes L. Um estudo de educação"),
            (40, 451, 9, 2, "2. Campos T. Um projeto universitário"),
            (431, 392, 8, 5, "LUIS COSTA"),
            (370, 403, 9, 6, "Referências"),
            (370, 420, 9, 6, "1. Ramos L. Uma escola"),
            (370, 450, 9, 6, "2. Oliveira B. Uma biblioteca"),
        )
    )
    # Clip the synthetic signatures to their own columns.
    for index in (0, 4):
        a.pages[0]["lines"][index][2] -= 75
    entries = [{"authors": [s], "authors_evidence": {"page": 1}} for s in ("LUISA LIMA", "LUIS COSTA")]
    m["references"] = [
        {"page": 1, "num": int(l.text[0]), "raw": l.text} for l in a.rows(1) if l.text[0].isdigit()
    ]
    before = deepcopy(m)
    review._commentary_bibliographies(a, m, entries)
    assert before == m and "references" in a.flags
    assert [len(e["bibliography"]["items"]) for e in entries] == [2, 2]


def test_translated_labels_never_supply_portuguese_keywords_or_abstract():
    a, m = article(
        page(
            (50, 52, 9, 1, "ABSTRACT"),
            (50, 180, 9, 2, "Key words: students; art"),
            (50, 203, 9, 3, "RÉSUMÉ"),
            (50, 350, 9, 4, "Mots-clé: étudiants; art"),
        )
    )
    a.absent(m, "abstract", "未列", "pt_no_printed_abstract", [1])
    a.absent(m, "keywords", "未列", "pt_no_printed_keywords", [1])
    m.update(abstract_en={"value": "Some students make art."}, keywords_en=["students", "art"])
    old = deepcopy(m)
    review.apply(a, m)
    assert (
        old == m and "法文" in a.absences["abstract"]["reason"] and "法文" in a.absences["keywords"]["reason"]
    )


def test_foreign_profile_and_preexisting_citations_are_untouched():
    a, m = article(page((30, 200, 10, 2, 'O artigo de Ramos, "Educação na escola", foi publicado.')))
    a.language = "fr"
    before = deepcopy(m)
    review.apply(a, m)
    assert before == m
    a.language = "pt"
    m["citation_spans"] = [{"page": 1, "citation_text": "(Ramos, 2004)"}]
    before = deepcopy(m)
    review.apply(a, m)
    assert before == m


def test_conference_entry_must_match_title_byline_and_following_column_boundary():
    a, m = article(
        page(
            (80, 80, 14, 1, "Uma pesquisa sobre educação"),
            (80, 100, 10, 2, "Ana Gomes, Lia Campos"),
            (80, 112, 7, 3, "Instituto de Filosofia, Universidade do Norte"),
            (80, 120, 7, 3, "Serviço de Estudos, Universidade do Sul"),
            *((40, 142 + 10 * k, 8, 4, f"Texto do resumo da comunicação, linha {k}.") for k in range(8)),
            (80, 240, 14, 5, "Uma segunda comunicação"),
            (80, 262, 10, 6, "Outros autores"),
        )
    )
    unit = "Instituto de Filosofia, Universidade do Norte Serviço de Estudos, Universidade do Sul"
    m["authors"] = [{"name": s, "affiliation": unit} for s in ("Ana Gomes", "Lia Campos")]
    m["affiliations"] = [unit]
    m["title"] = "Uma pesquisa sobre educação"
    a.flags.update(title="待选", authors="待选")
    a.absent(m, "abstract", "未见摘要", "pt_no_printed_abstract", [1])
    entries = [
        {"title": m["title"], "authors": ["Lia Campos", "Ana Gomes"], "title_evidence": {"page": 1}},
        {"title": "Uma segunda comunicação", "title_evidence": {"page": 1}},
    ]
    a.evidence["collection_entries"] = {"rule": "pt_conference", "entries": entries}
    review.apply(a, m)
    assert not m["abstract"]["value"] and m["affiliations"] == [unit]
    entries[0]["authors"].reverse()
    review.apply(a, m)
    assert "linha 7" in m["abstract"]["value"] and "segunda comunicação" not in m["abstract"]["value"]
    assert len(m["affiliations"]) == 2 and all(not u.get("affiliation") for u in m["authors"])
    assert {"title", "authors", "abstract", "author_affiliation"} <= set(a.flags)


def test_bibliography_only_never_counts_as_a_narrative_citation():
    a, m = article(
        page(
            (35, 143, 9, 1, "REFERÊNCIAS"),
            (35, 157, 9, 2, 'O livro de Carvalho, "Educação para todos", editado em 2000.'),
        )
    )
    review.apply(a, m)
    assert not m["citation_spans"] and "citations_or_footnotes" in a.absences


def test_unmatched_superscript_and_funding_are_separate_from_employment():
    a, m = article(
        page(
            (24, 700, 8, 1, "1Docente no Instituto de Economia"),
            (24, 710, 8, 1, "2Aluno do Curso de Finanças"),
            (24, 730, 8, 2, "Recebido para publicação em 01/01/2000"),
        )
    )
    m["authors"] = [{"name": "Rui Pontes", "markers": ["3"], "page": 1, "affiliation": None}]
    a.flags["author_affiliation"] = "待核"
    review.apply(a, m)
    assert "上标 3" in a.evidence["link_review"]["reason"]
    assert not m["authors"][0]["affiliation"]
