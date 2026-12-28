"""Regression fixtures for source-bound works, citations and notes."""

from copy import deepcopy

from layoutx.latin import bibliography, evidence, library, printed_lists, quotations
from layoutx.latin.scope import article_pages, includes, locate
from layoutx.ru.source import Article


def _article(*pages, language="fr"):
    source = {"sha256": "2" * 64, "pages": []}
    ocr = {}
    for p, rows in enumerate(pages, 1):
        native, blocks = [], []
        for k, (x, y, w, body, kind) in enumerate(rows):
            box = [x, y, x + w, y + 9]
            native.append([*box, 9, 0, k, body])
            if kind:
                blocks.append({"box": box, "type": kind, "main_text": body, "uid": f"u{p}_{k}"})
        source["pages"].append({"w": 600, "h": 800, "lines": native})
        ocr[p] = {"w": 600, "h": 800, "unified": blocks}
    a = Article(source, ".")
    a._ocr = ocr
    a.profile = a.language = language
    return a


def _meta():
    return {"authors": [], "references": [], "footnote_refs": [], "citation_spans": []}


def _row(y, text, *, kind="Text", x=32, width=510):
    return x, y, width, text, kind


def test_identical_works_with_distinct_printed_numbers_retain_separate_links():
    name = "Ferreira, M. Les études récentes. Paris, 2018."
    rows = [
        _row(100, "1. " + name),
        _row(130, "2. Dupont, M. Les autres travaux. Lille, 2015."),
        _row(160, "3. " + name),
    ]
    a = _article(rows)
    found = [(b.text, [b]) for b in library.blocks(a, 1)]
    refs = bibliography._choose(a, _meta(), 1, None, found)
    assert [v["num"] for v in refs] == [1, 2, 3]
    cited = {"citation_text": "[3]"}
    quotations.Links(refs).relink(cited)
    assert cited["linked_refs"][0]["uid"] == "u1_2"


def test_decimal_unit_is_not_a_citation_but_following_superscript_is():
    from layoutx.latin import measurements

    printed = (
        "A quantidade de oxigênio no plasma é de cerca de 2,3 mL L-1,34 quantidade muito baixa para o tecido."
    )
    a = _article([_row(70, printed)], language="pt")
    block = a.ocr(1)["unified"][0]
    block["members"] = {
        "a": [{"text": printed.replace("34", "<sup>34</sup>")}],
        "b": [{"text": printed.replace("34", "$ ^{34} $")}],
    }
    label = "2 , 3"
    raw = printed.replace("2,3", label)
    i = raw.index(label)
    span = {
        "uid": block["uid"],
        "page": 1,
        "kind": "numeric",
        "sentence": raw,
        "raw": raw,
        "offset": [i, i + 5],
        "citation_text": label,
    }
    links = quotations.Links([{"num": 34, "uid": "original"}])
    fixed = measurements.correct(a, [span], links)[0]
    assert fixed["sentence"][slice(*fixed["offset"])] == fixed["citation_text"] == "34"
    assert fixed["linked_refs"] == [{"index": 0, "uid": "original", "num": 34}]
    block["members"].pop("b")
    assert measurements.correct(a, [span], links) == [span]


def test_actual_superscripts_remain_distinct_from_decimal_measurements():
    from layoutx.latin import measurements

    raw = "La publication affirme que le rayon 3 , 5 a une longueur particulière."
    i = raw.index("3")
    candidate = {"sentence": raw, "offset": [i, i + 5], "citation_text": "3 , 5"}
    printed = raw.replace("3 , 5", "3,5")
    real = raw.replace("3 , 5", "<sup>3,5</sup>")
    assert not measurements._measurement(candidate, printed, {"a": real, "b": real})
    assert measurements._measurement(candidate, printed, {"a": printed, "b": printed})


def test_inline_reference_list_splits_only_on_attested_numbers():
    a = _article(
        [
            _row(340, "REFERÊNCIAS", kind="Section-header"),
            _row(368, "1. ALVES, B. História de Goiás. São Paulo, 1992. 2. COSTA, M."),
            _row(380, "Trabalho social. Lisboa, 1993. 3."),
            _row(392, "SANTOS, A. Uma história de farmácias. Recife, 1994."),
            _row(432, "Clínica Neurológica - Rua dos Anjos, 47, Rio de Janeiro."),
        ],
        language="pt",
    )
    m = _meta()
    bibliography.apply(a, m)
    assert [r["num"] for r in m["references"]] == [1, 2, 3]
    assert "Clínica" not in m["references"][2]["raw"]
    assert "Lisboa" in m["references"][1]["raw"]
    assert all(r["page"] == 1 for r in m["references"])


def test_numbered_columns_without_ocr_preserve_page_order():
    a = _article(
        [
            _row(601, "Referências", kind="Section-header", width=120),
            _row(628, "1- Freire A. Estudos. Porto. 1987;8:2-5.", width=215),
            _row(613, "2- Melo D. Economia. Curitiba. 1999;9:1-6.", x=315, width=218),
            _row(644, "3- Silva L. Cartografia. Lisboa. 2001;3:4-9.", kind=None, x=315, width=220),
        ],
        [
            _row(96, "4- Ribeiro J. Indústria. Porto. 2009;3:2-5.", kind=None, width=210),
            _row(96, "5- Pinto C. Estruturas. Porto. 2011;5:2-7.", kind=None, x=315, width=214),
        ],
        language="pt",
    )
    items = list(library.blocks(a, 1))
    _, entries = printed_lists.better(a, items, 1, items[0], [], [])
    assert [library.number(s) for s, _ in entries] == [1, 2, 3, 4, 5]
    assert entries[3][1][0].page == 2


def test_named_reference_keys_and_equations_are_not_confused():
    a = _article(
        [
            _row(100, "Cette méthode [ABC 95a] se distingue des autres méthodes [Renard]."),
            _row(125, "$$ x^{2} = y_{1} + z \\quad [1] $$"),
            _row(540, "Bibliographie", kind="Section-header"),
            _row(560, "[ABC 95a] ABEL R., Une théorie des nombres, Paris, 1995."),
            _row(593, "[Renard] RENARD P., Méthodes, Paris, 2011."),
            _row(624, "[Temple] T. Temple, Nouvelles études, Paris, 2015."),
        ]
    )
    m = _meta()
    bibliography.apply(a, m)
    assert [c["linked_refs"][0]["index"] for c in m["citation_spans"]] == [0, 1]
    for c in m["citation_spans"]:
        lo, hi = c["offset"]
        assert c["sentence"][lo:hi] == c["citation_text"]
    assert not m["footnote_refs"]


def test_equation_marker_and_unresolved_code_do_not_link():
    a = _article([_row(40, "$$ a^{1} = b \\quad [1] $$ Dans la suite [Bibliotheque].")])
    group = quotations.Links([{"num": 1, "raw": "ALVES C. Paris, 2014."}])
    assert not list(quotations._matches(next(library.blocks(a, 1)), group))


def test_repeated_printed_archive_sources_keep_each_number():
    a = _article([_row(710, "1. Source A", kind="Footnote"), _row(766, "2. Source B", kind="Footnote")])
    items = list(library.blocks(a, 1))
    text = "Lettre conservée aux archives de la ville de Lyon, carnet 102, datée du 4 février 1900."
    extra = [(bibliography._entry(a, text, [b], note=str(n)), [b.line]) for n, b in enumerate(items, 1)]
    m = _meta()
    bibliography._notes(a, m, 1, items, [], set(), [extra[1], extra[0], extra[0]])
    assert [v["num"] for v in m["footnote_refs"]] == ["1", "2"]


def test_prior_reference_duplicated_as_a_note_is_not_counted_twice():
    a = _article([_row(730, "1. LIMA, M. Métodos. Porto, 1990.", kind="Footnote")])
    m = _meta()
    m["footnote_refs"] = [{"num": "1", "raw": "LIMA, M. Métodos. Porto, 1990.", "page": 1, "uid": "u1_0"}]
    bibliography._notes(a, m, 1, list(library.blocks(a, 1)), [], {"u1_0"}, [])
    assert m["footnote_refs"] == []


def test_numeric_citations_require_unique_printed_reference():
    spans = {"citation_text": "[1, 3]", "linked_refs": [{"index": 99}]}
    links = quotations.Links([{"num": n, "raw": "Source imprimée"} for n in [1, 3, 3]])
    links.relink(spans)
    assert [x["index"] for x in spans["linked_refs"]] == [0]
    assert spans["confidence"] == "partial"


def test_boundary_keeps_html_wrapped_urls_and_actual_note_after_reference():
    a = _article(
        [
            _row(550, "REFERÊNCIAS", kind="Section-header"),
            _row(590, "1. SANTOS, J. Novo livro, São Paulo, 2002. Acesso em <https://example.org/b>."),
            _row(720, "* Cadastro internacional de pesquisa.", kind="Footnote"),
        ],
        language="pt",
    )
    m = _meta()
    bibliography.apply(a, m)
    assert len(m["references"]) == 1
    assert "https://example.org/b" in m["references"][0]["raw"]
    assert "Cadastro" not in m["references"][0]["raw"]
    assert m["footnote_refs"][0]["raw"].startswith("Cadastro")


def test_audit_list_and_duplicate_count_survive_rebuild():
    a = _article([])
    a.changes = {"references": "pt_printed_bibliography", "citation_spans": "pt_body_citations"}
    old = {"references": [{"uid": "gone", "num": 99}], "cspan": {"entry_count": 38}}
    audit = deepcopy(old)
    meta = _meta()
    meta["references"] = [{"uid": "u1", "page": 1, "num": 1, "raw": "A obra"}]
    evidence.synchronize(meta, audit, a)
    assert audit["pre_latin"] == old
    assert audit["references"][0]["uid"] == "u1"
    assert audit["cspan"]["entry_count"] == 0
    assert audit["ref_validation"]["num_sequence"]["ok"]


def _span(text, label, index, uid, *, page=1):
    start = text.rindex(label)
    return {
        "sentence": text,
        "raw": text,
        "page": page,
        "uid": uid,
        "citation_text": label,
        "offset": [start, start + len(label)],
        "linked_refs": [{"index": index, "uid": "source", "num": 3}],
        "kind": "numeric",
        "confidence": "exact",
    }


def test_hal_notice_and_separate_byline_preserve_second_occurrence():
    a = _article(
        [_row(72, "To cite this version:")],
        [
            _row(
                90,
                "Autorisatioo HAL\nHAL Authorization par Gérald SALAS* et Michel BLANC\n"
                "Selon [3], ces auteurs citent aussi [3].",
            )
        ],
    )
    block = next(library.blocks(a, 2))
    span = _span(block.text, "[3]", 2, block.uid, page=2)
    fixed = quotations._without_notice(span, block, [{"name": "G. Salas"}, {"name": "Michel Blanc"}])
    assert fixed["sentence"] == fixed["raw"] == "Selon [3], ces auteurs citent aussi [3]."
    assert fixed["offset"][0] == fixed["sentence"].rindex("[3]")
    assert fixed["sentence"][slice(*fixed["offset"])] == fixed["citation_text"]
    assert fixed["linked_refs"] == span["linked_refs"]
    assert fixed["uid"] == span["uid"]
    assert quotations._without_notice({**span, "offset": [0, 3]}, block, [])["raw"] == span["raw"]


def test_repository_license_does_not_remove_discussion_of_licenses():
    text = "L'étude [3] porte sur les licences Creative Commons."
    stamp = (
        "cc BY\nDistributed under a Creative Commons CC BY-NC-SA 4.0 - Attribution - "
        "Non-commercial use - ShareAlike - International License "
    )
    a = _article([_row(80, stamp + text)])
    block = next(library.blocks(a, 1))
    span = _span(block.text, "[3]", 2, block.uid)
    result = quotations._without_notice(span, block, [])
    assert result["sentence"] == text
    assert quotations._without_notice(result, block, []) == result


def _reference_items(a):
    blocks = sorted(library.blocks(a, 1), key=lambda b: b.uid)
    m = _meta()
    m["references"] = [bibliography._entry(a, b.original, [b]) for b in blocks]
    return m, blocks


def test_publication_dates_between_columns_shift_only_indexes():
    a = _article(
        [
            _row(480, "OLIVEIRA, F. Um estudo sobre direitos autorais. São Paulo, 2003."),
            _row(724, "Recebido em 31.VIII.2004; aceito em 13.VI.2005."),
            _row(460, "3. DIAS, L. Antropologia e história. Porto Alegre, 2004.", x=314, width=235),
        ],
        language="pt",
    )
    m, blocks = _reference_items(a)
    prior = deepcopy(m["references"])
    span = _span("O estudo [3] foi reproduzido.", "[3]", 2, "body")
    span["linked_refs"][0]["uid"] = prior[2]["uid"]
    m["citation_spans"] = [span]
    bibliography._reference_boundaries(a, m, blocks)
    assert m["references"] == [prior[0], prior[2]]
    now = m["citation_spans"][0]
    assert now["linked_refs"] == [{"num": 3, "index": 1, "uid": prior[2]["uid"]}]
    assert now["offset"] == span["offset"] and now["sentence"] == span["sentence"]


def test_ambiguous_target_or_secondary_index_prevents_removal():
    a = _article(
        [
            _row(625, "Recebido em 1.1.2004 e aceito em 2.2.2004."),
            _row(662, "SILVA, B. Uma história. Rio, 1995."),
        ],
        language="pt",
    )
    for index in [0, 1]:
        m, blocks = _reference_items(a)
        span = _span("Este estudo [3] é recente.", "[3]", index, "body")
        if index:
            span["candidate_refs"] = [{"index": 1}]
        m["citation_spans"] = [span]
        old = deepcopy(m)
        bibliography._reference_boundaries(a, m, blocks)
        assert m == old


def test_distinguish_how_to_cite_panel_from_a_work_on_citation():
    title = "Lições e projetos de cooperação acadêmica"
    a = _article(
        [
            _row(430, "How to cite: A guide to the literature of physics. London, 1985."),
            _row(
                590,
                f"Como citar: NUNES, V. {title}. Revista de estudos, 2018. "
                "Artigo licenciado sob Licença Creative Commons CC BY-NC 4.0.",
            ),
        ],
        language="pt",
    )
    m, blocks = _reference_items(a)
    m["title"] = {"value": title}
    bibliography._reference_boundaries(a, m, blocks)
    assert [r["raw"] for r in m["references"]] == [blocks[0].original]


def test_reparse_only_the_reference_before_a_license_statement():
    cited = "Ministère de la culture, 2017. Analyse. http://example.org"
    a = _article([_row(680, cited + "\nCet article est publié sous la licence Creative Commons (CC BY).")])
    m, blocks = _reference_items(a)
    before = m["references"][0]
    bibliography._reference_boundaries(a, m, blocks)
    ref = m["references"][0]
    assert ref["raw"] == cited and "Creative Commons" not in str(ref)
    assert (ref["uid"], ref["box"], ref["page"]) == (before["uid"], before["box"], before["page"])
    assert ref["year"] == "2017"


def test_corresponding_author_note_stops_before_doi_and_copyright():
    lead = "Autor para correspondência. E-mail: contato@example.org (V. Souza)."
    text = (
        "* "
        + lead
        + "\nhttp://dx.doi.org/10.1234/j.2014.03.022\n0482-5004/© 2014 Editora. Todos os direitos reservados."
    )
    a = _article([_row(716, text, kind="Footnote")], language="pt")
    m = _meta()
    bibliography._notes(a, m, 1, list(library.blocks(a, 1)), [], set(), [])
    assert len(m["footnote_refs"]) == 1
    note = m["footnote_refs"][0]
    assert (note["num"], note["uid"], note["raw"]) == ("*", "u1_0", lead)
    assert not note["doi"] and not note["year"]


def test_bad_range_glyph_requires_two_matching_channels():
    text = "DUPONT, P., 1999. Un article. Revue de littérature, p 45�52."
    a = _article([_row(410, text)])
    row = a.ocr(1)["unified"][0]
    ref = {"uid": row["uid"], "page": 1, "raw": text}
    row["members"] = {"a": [{"text": text}], "b": [{"text": text.replace("�", "")}]}
    assert bibliography._printed_range(a, ref) == ref
    row["members"]["b"][0]["text"] = text.replace("�", "–")
    assert bibliography._printed_range(a, ref) == ref
    row["members"]["c"] = [{"text": text.replace("�", "-")}]
    assert bibliography._printed_range(a, ref) == ref
    row["members"]["c"] = [{"text": text.replace("�", "–")}]
    fixed = bibliography._printed_range(a, ref)
    assert fixed["pages"] == "45–52" and fixed["raw"] == row["members"]["b"][0]["text"]


def test_repeated_number_with_a_footer_preserves_the_other_record():
    first = "1. Durand A. Les pratiques sociales de la lecture en milieu urbain. Paris, 1984."
    footer = "Revue de littérature 2024; 72(4): 340-354"
    a = _article(
        [
            _row(400, first + "\n" + footer),
            _row(440, first),
            _row(510, "2. Legrand P. Histoire de la vie. Paris, 1985."),
            _row(640, "3. Collet M. Des livres et des mots. Paris, 1986."),
            _row(770, footer, kind=None),
        ]
    )
    m, blocks = _reference_items(a)
    old = deepcopy(m["references"])
    bibliography._reference_boundaries(a, m, blocks)
    assert m["references"] == old[1:]


def test_page_range_ending_is_not_an_additional_numbered_reference():
    part = "1. Aubert, L. Une lecture nouvelle. Revue. 2007;16(3):103-"
    tail = "3. doi: https://doi.org/10.1234/s1212-"
    a = _article(
        [
            _row(410, part + " " + tail + " 2"),
            _row(457, "2. Dupont. Les villes françaises. Paris, 1992."),
            _row(523, "3. Dupré. La sociologie en milieu urbain. Paris, 1993."),
        ]
    )
    m, blocks = _reference_items(a)
    m["references"][0]["raw"] = part
    m["references"].insert(2, bibliography._entry(a, tail, [blocks[0]]))
    bibliography._reference_boundaries(a, m, blocks)
    assert [r["num"] for r in m["references"]] == [1, 2, 3]
    assert m["references"][0]["raw"] == part + tail + "2"
    assert m["references"][0]["doi"] == "10.1234/s1212-2"


def test_detached_doi_and_continuation_precede_the_citation_panel():
    last = "3. DUPRÉ E. 2012. Les études sur la production"
    footer = "Revue sociale, Volume 5, Numéro 2, ISSN : 1234-5678"
    continuation = "de livres en France. Bulletin, 17(2):21-25."
    doi = "https://doi.org/10.1234/bull.17.02"
    panel = "Comment citer cet article : DUPONT, A. Évolutions, 2020."
    a = _article(
        [
            _row(540, "1. Mercier, L. Analyse des ventes. Paris, 1986."),
            _row(640, "2. Girard, P. Le marché des livres. Paris, 2005."),
            _row(723, last),
            _row(766, footer, kind=None),
        ],
        [
            _row(61, continuation + " " + doi + " " + panel),
            _row(74, doi, kind=None),
            _row(88, panel, kind=None),
        ],
    )
    a.pages[1]["lines"][0][-1] = continuation
    m, blocks = _reference_items(a)
    first, second, third, fragment = m["references"]
    second["raw"] += "\n" + footer + " " + continuation
    fragment.update(num=2, style="numbered", raw="<u>" + doi + "</u>\n**" + panel + "**")
    m["references"] = [first, second, fragment, third]
    span = _span("Selon ces auteurs [3], les livres évoluent.", "[3]", 3, "body")
    span["linked_refs"][0]["uid"] = third["uid"]
    m["citation_spans"] = [span]
    bibliography._reference_boundaries(a, m, blocks)
    assert [r["num"] for r in m["references"]] == [1, 2, 3]
    assert m["references"][-1]["raw"] == f"{last} {continuation} {doi}"
    assert m["references"][-1]["uid"] == third["uid"]
    assert m["citation_spans"][0]["linked_refs"] == [{"index": 2, "num": 3, "uid": third["uid"]}]


def test_two_sides_of_an_issue_are_not_one_article():
    title = "La ville comme expression des relations économiques"
    a = _article(
        [_row(44, "To cite this version:")],
        [],
        [
            _row(28, "20 - Revues", width=115),
            _row(28, "Opinions - 21", x=420, width=108),
            _row(91, "Notes sur le texte précédent.", width=220),
            _row(120, title + " Simone Robert " + "Le texte de cet article. " * 8, x=325, width=227),
        ],
        [
            _row(28, "22 - Revues", width=115),
            _row(28, "Opinions - 23", x=420, width=108),
            _row(90, "Page suivante.", width=222),
        ],
        [
            _row(28, "24 - Revues", width=115),
            _row(28, "Opinions - 25", x=420, width=108),
            _row(67, "Dernière page.", width=222),
            _row(84, "Titre suivant.", x=310, width=220),
        ],
    )
    m = {"title": {"value": title}, "authors": [{"name": "Simone Robert"}], "pages": {"value": "21-24"}}
    locate(a, m)
    assert a.article_start == 3
    assert a.article_sides == {3: "right", 5: "left"}
    with article_pages(a):
        assert not includes(a, {"uid": "u3_2", "page": 3})
        assert not includes(a, {"uid": "u5_3", "page": 5})
        assert includes(a, {"uid": "u3_3", "page": 3})
        assert all(l.x > 300 for l in a.ocr_lines(3))
        assert all(l.x < 300 for l in a.lines(5))
    assert len(a.ocr_lines(3)) == 4
    assert len(a.lines(5)) == 4


def test_keyword_and_body_in_one_block_keep_individual_literature_links():
    heading = "Keywords: press, political organisations, propaganda"
    sentence = (
        "La matrice de l'organisation est la presse (Brun 2009 ; Rose 2015). Cette observation est utile."
    )
    raw = heading + "\n" + sentence
    a = _article([_row(44, raw)])
    a.evidence["keywords_en"] = {"uid": "u1_0", "page": 1}
    span = {
        "page": 1,
        "uid": "u1_0",
        "sentence": raw,
        "raw": raw,
        "citation_text": "Brun 2009",
        "offset": [raw.index("Brun"), raw.index("Brun") + 9],
        "linked_refs": [{"index": 0, "uid": "orig"}],
    }
    meta = {
        "keywords_en": ["press", "political organisations", "propaganda"],
        "references": [{"uid": "orig", "raw": "Brun, R. 2009."}],
        "citation_spans": [span],
    }
    quotations.citations(a, meta, list(library.blocks(a, 1)), False, 1, set())
    kept = next(v for v in meta["citation_spans"] if v["citation_text"] == "Brun 2009")
    assert kept["sentence"] == sentence
    assert kept["sentence"][slice(*kept["offset"])] == "Brun 2009"
    assert kept["linked_refs"] == span["linked_refs"]


def test_correspondence_and_repeated_byline_marks_never_count_as_literature():
    text = "Correspondência: Ana Silva. Email: mail@example.org. DOI: 10.1234/abc. Ana Silva,<sup>1</sup> Paulo Costa <sup>1</sup>"
    a = _article([_row(125, text)], language="pt")
    meta = {
        "authors": [{"name": "Ana Silva"}, {"name": "Paulo Costa"}],
        "references": [{"num": 1, "raw": "1. Outra pesquisa."}],
        "citation_spans": [],
    }
    quotations.citations(a, meta, list(library.blocks(a, 1)), False, 1, set())
    assert meta["citation_spans"] == []


def test_recovered_bracketed_work_fills_range_only_on_the_actual_printed_page():
    from layoutx.latin import numbered_links

    sentence = "Cette méthode est utilisée dans plusieurs travaux sur la production agricole [1-3] en France."
    copied = "[2] Petit R. Recherches en sciences agronomiques, 2015."
    a = _article([_row(70, sentence)], [_row(120, copied)], [_row(130, copied)])
    works = [
        {"num": n, "style": "bracketed", "page": 3, "uid": f"n{n}", "raw": copied if n == 2 else str(n)}
        for n in (1, 2, 3)
    ]
    meta = {
        "references": works,
        "citation_spans": [{"page": 2, "sentence": copied, "citation_text": "[2]", "offset": [0, 3]}],
    }
    a.evidence["printed_sequence"] = {"entries": [{"num": 2}]}
    numbered_links.reconcile(a, meta, list(library.blocks(a, 1)), 1)
    (kept,) = meta["citation_spans"]
    assert kept["citation_text"] == "[1-3]" and kept["page"] == 1
    assert [r["num"] for r in kept["linked_refs"]] == [1, 2, 3]
    assert len(a.evidence["printed_bracket_links"]["removed_list_markers"]) == 1
    numbered_links.reconcile(a, meta, list(library.blocks(a, 1)), 1)
    assert len(meta["citation_spans"]) == 1


def test_bracketed_list_copy_requires_a_matching_work_not_a_number_alone():
    from layoutx.latin import numbered_links

    row = {
        "page": 2,
        "sentence": "La concentration observée [7] ne dépend pas de la saison.",
        "citation_text": "[7]",
        "offset": [26, 29],
    }
    assert not numbered_links._duplicate(row, {7: {"page": 3, "raw": "[7] Lebrun, A. Paris, 2014, 85 p."}})


def test_an_institution_name_needs_corroboration_at_the_same_printed_location():
    from layoutx.latin import unit_spelling

    name = "Station de recherches forestières"
    noisy = name.replace("recherches", "recherehes")
    a = _article([_row(120, noisy)])
    group = a.ocr(1)["unified"][0]
    group["members"] = {k: [{"text": name, "box": group["box"]}] for k in ("a", "b", "c")}
    note = {"page": 1, "box": group["box"], "text": name, "marker": "2"}
    other = {**note, "text": noisy}
    a.evidence["affiliations"] = {"notes": [note, other]}
    m = {"affiliations": [noisy, name], "authors": [{"name": "Pierre", "affiliation": noisy}]}
    assert unit_spelling._choose(a, note, {**other, "marker": "1"}) is None
    assert unit_spelling._choose(a, note, {**other, "box": [60, 320, 560, 350]}) is None
    unit_spelling.apply(a, m)
    assert m["affiliations"] == [name] and m["authors"][0]["affiliation"] == name
    assert other["before"] == noisy
    assert m["authors"][0]["name"] == "Pierre"


def test_missing_range_requires_the_printed_context_and_agreeing_scans():
    from layoutx.latin import numbered_links

    thesis = "Un nombre impressionnant d'études [1-3]."
    a = _article([_row(360, thesis.replace("[1-3]", "[l-31"))])
    block = a.ocr(1)["unified"][0]
    block["main_text"] = thesis
    block["members"] = {k: [{"text": thesis}] for k in ("a", "b")}
    b = next(library.blocks(a, 1))
    i = thesis.index("[")
    assert numbered_links._printed_label(a, b, i, i + 5, {})
    block["members"]["b"] = [{"text": thesis.replace("1-3", "1-5")}]
    assert not numbered_links._printed_label(a, b, i, i + 5, {})
    block["members"]["b"] = [{"text": thesis}]
    assert not numbered_links._printed_label(a, b, i, i + 5, {1: "otherpage"})


def test_split_keyword_fragment_cannot_replace_complete_paragraph():
    short = "marginalisées dans les processus décisionnels locaux (Petit, 2010)."
    full = "Plusieurs personnes étaient " + short
    a = _article([_row(60, short), _row(190, full)])
    label = "(Petit, 2010)"
    spans = [
        {
            "uid": f"u1_{i}",
            "page": 1,
            "sentence": t,
            "citation_text": label,
            "offset": [t.index(label), t.index(label) + len(label)],
        }
        for i, t in enumerate((short, full))
    ]
    blocks = list(library.blocks(a, 1))
    assert quotations._clean_spans(a, spans, blocks, {"u1_0"}) == [spans[1]]
    assert quotations._clean_spans(a, spans, blocks) == [spans[0]]
