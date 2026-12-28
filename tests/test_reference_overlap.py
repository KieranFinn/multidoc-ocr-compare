"""Physical positions, reversible aliases and guarded numbering."""

from copy import deepcopy

from layoutx.ru.source import Article

from layoutx.ru import reference_overlap as repair


def _page(*text):
    return {
        "w": 600,
        "h": 800,
        "lines": [[50, 90 + i * 16, 400, 103 + i * 16, 11, 0, i, line] for i, line in enumerate(text)],
    }


def _row(raw, uid="x", num=None):
    return {
        "page": 1,
        "uid": uid,
        "style": "numbered" if num else "authoryear",
        "num": num,
        "raw": raw,
        "box": [50, 90, 400, 106],
    }


def _case(pages, blocks, refs):
    a = Article({"sha256": "b" * 64, "pages": pages}, ".")
    a.language = a.profile = "pt"
    a._ocr = {
        p: {
            "w": 600,
            "h": 800,
            "unified": [
                {"uid": uid, "box": [50, 90 + j * 16, 400, 103 + j * 16], "main_text": text}
                for j, (uid, text) in enumerate(items.items())
            ],
        }
        for p, items in enumerate(blocks, 1)
    }
    m = {"footnote_refs": [], "references": deepcopy(refs), "citation_spans": []}
    return a, m


def _cite(ix, r):
    return {
        "page": 1,
        "citation_text": "(Martin 2001)",
        "kind": "narrative",
        "confidence": "partial",
        "authors": ["Martin"],
        "year": "2001",
        "n_candidates": 1,
        "linked_refs": [{"index": ix, "uid": r["uid"], "num": r.get("num")}],
    }


def test_single_initial_replaced_by_full_author_with_reversible_link_map():
    short = "J. 2001, Une analyse de l’environnement, Paris, 170 p."
    full = "Martin A." + short
    other = "Autre auteur, 2015, Les arbres de Paris, Paris, 110 p."
    a, m = _case([_page(full, other)], [{"x": full, "z": other}], [_row(short), _row(full), _row(other, "z")])
    m["citation_spans"] = [_cite(0, m["references"][0]), _cite(2, m["references"][2])]
    old = deepcopy(m)
    repair.apply(a, m, "fr")
    assert [r["raw"] for r in m["references"]] == [full, other]
    assert [c["linked_refs"][0]["index"] for c in m["citation_spans"]] == [0, 1]
    evidence = a.evidence["reference_overlap"]
    assert evidence["old_to_new"] == [0, 0, 1]
    assert evidence["original_rows"]["0"] == old["references"][0]
    assert evidence["old_citations"]["1"] == old["citation_spans"][1]
    assert {"citation_spans", "references"} <= set(a.changes)
    before = deepcopy(m)
    repair.apply(a, m, "fr")
    assert before == m


def test_complete_printed_repetitions_remain_distinct_even_if_ocr_merged_them():
    full = "Jorge L. 2020, Um livro sobre a biblioteca, Coimbra, 20 p."
    a, m = _case([_page(full, full)], [{"x": full + " " + full}], [_row(full), _row(full)])
    repair.apply(a, m, "pt")
    assert len(m["references"]) == 2 and not a.changes


def test_overlapping_blocks_at_different_uids_rebind_to_direct_reading():
    full = "Martin A.J. 2001, Les maisons parisiennes, Paris, 34 p."
    other = "Borel J. 1967, Des maisons, Paris, 62 p."
    a, m = _case([_page(other, full)], [{"x": other + " " + full, "y": full}], [_row(full), _row(full, "y")])
    m["references"][1]["box"] = [50, 106, 400, 119]
    m["citation_spans"] = [_cite(0, m["references"][0])]
    repair.apply(a, m, "fr")
    assert [r["uid"] for r in m["references"]] == ["y"]
    assert m["citation_spans"][0]["linked_refs"] == [{"index": 0, "num": None, "uid": "y"}]


def test_manual_note_footnote_and_bad_index_do_not_trigger_automatic_changes():
    quote = "Santos R. 2017. Fontes para a história económica, Lisboa."
    for mode in ("manual", "footnote", "bad", "protected", "collection"):
        a, m = _case([_page(quote)], [{"x": quote}], [_row(quote), _row(quote)])
        if mode == "manual":
            m["references"][1]["manual"] = True
        if mode == "footnote":
            for r in m["references"]:
                r["style"] = "footnote"
        if mode == "bad":
            m["citation_spans"] = [_cite(8, m["references"][1])]
        if mode == "protected":
            a.protected = {"citation_spans"}
        if mode == "collection":
            a.evidence["collection_entries"] = {"entries": [{}, {}]}
        old = deepcopy(m)
        repair.apply(a, m, "pt")
        assert old == m and not a.changes


def test_merged_entry_is_never_split_and_unique_content_is_preserved():
    first = "Lima R. (2018). Estudos ambientais, Porto Novo, 37 p."
    second = "Santos J. (2019). Uma outra região de pesquisa, Recife, 77 p."
    a, m = _case(
        [_page(first, second)], [{"x": first, "y": second}], [_row(first + " " + second), _row(first)]
    )
    repair.apply(a, m, "pt")
    assert not a.changes
    m["references"].append(_row(second, "y"))
    repair.apply(a, m, "pt")
    assert [r["raw"] for r in m["references"]] == [first, second]


def test_fractured_quotation_restores_only_a_matching_native_character_and_remains_flagged():
    start = "3 C’est nous qui traduisons. A.-M. ꜥAbd al-Bārī (janvier 1958), « Le monde et"
    end = "la presse », Revue du monde, 55, 194-195."
    raw = start.replace("ꜥ", "□")
    p = _page(start, end, "4 Note suivante")
    p["lines"][1][6] = 0
    a, m = _case([p], [{"x": raw + " " + end}], [_row(raw), _row(raw + " " + end)])
    repair.apply(a, m, "fr")
    assert len(m["references"]) == 1 and "ꜥ" in m["references"][0]["raw"] and "references" in a.flags
    assert len(a.evidence["reference_overlap"]["original_rows"]) == 2


def test_numbered_questionnaire_requires_boundary_bibliography_gap_and_corroborated_page_break():
    tail = "during treatment. J Rehabil Med. 2008;40:105-113."
    source = "4. Silva MF, Rocha GS. Home treatment and patient adherence"
    title = "1. Sim; Quantos? ____"
    wrong = "2. Não, nunca."
    raw = source + " " + tail
    p1 = _page("REFERÊNCIAS", "1. Aa", "2. Bb", "3. Cc", source)
    p1["lines"][-1][:4] = [320, 720, 560, 730]
    p2 = _page(tail, "5. Ee", "6. Ff")
    p3 = _page("ANEXOS", "QUESTIONÁRIO DE SAÚDE", title, wrong)
    items = [_row(str(n) + ". A bibliographic entry published in 2018.", str(n), n) for n in [1, 2, 3, 5, 6]]
    for item in items[3:]:
        item["page"] = 2
    extras = [_row(title, "op1", 1), _row(wrong, "op2", 2)]
    for extra in extras:
        extra["page"] = 3
    a, m = _case([p1, p2, p3], [{"row": raw}, {}, {"op1": "☐ " + title, "op2": "☐ " + wrong}], items + extras)
    a.pages[2]["lines"][0][-1] = "Bibliografia"
    repair.apply(a, m, "pt")
    assert not a.changes
    a.pages[2]["lines"][0][-1] = "ANEXOS"
    repair.apply(a, m, "pt")
    assert [r["num"] for r in m["references"]] == list(range(1, 7))
    assert m["references"][3]["raw"] == raw and m["references"][3]["page_end"] == 2
    assert a.evidence["reference_overlap"]["old_to_new"] == [0, 1, 2, 4, 5, None, None]
