"""A reading column and a bibliographical footnote have different anchors."""

from copy import deepcopy

from layoutx.latin import french_work_blocks as blocks
from layoutx.ru.source import Article


def _fixture(rows, records, ref, note=False):
    a = Article({"sha256": "a" * 64, "pages": [dict(w=600, h=840, lines=rows)]}, ".")
    a._ocr = {1: dict(w=600, h=840, unified=records)}
    head = dict(
        page=1,
        uid=records[-1]["uid"],
        box=records[-1]["box"],
        raw=ref,
        style="footnote" if note else "authoryear",
        num="3" if note else None,
    )
    return a, dict(references=[head], footnote_refs=[deepcopy(head)] if note else [], citation_spans=[])


def _block(text, category, y, uid, height=22):
    return dict(
        uid=uid,
        type=category,
        box=[360, y, 574, y + height],
        main_text=text,
        readings=[dict(ch=ch, text=text) for ch in ("one", "two")],
    )


def _books():
    texts = [
        "Bibliographie",
        "Pour en savoir plus :",
        "M. Martin (1 994) - Le livre imprimé - Éditions du Nord, Lille, 126 p.",
        "A. Picard et L. Marchand (1982) - La vie des plantes - P.U.F., Paris, 381 p.",
    ]
    rows = [[360, y, 574, y + 11, 10, 0, i, t] for i, (y, t) in enumerate(zip([75, 119, 140, 168], texts))]
    records = [_block(t, "Text", rows[i][1], str(i)) for i, t in enumerate(texts)]
    return _fixture(rows, records, texts[-1])


def _works():
    left = "DUPONT P. et al. 1985 - Doc L.U.M.E.N. Rennes"
    right = "LEGRAND M.-J. 1991 - Revue des arbres IV-2, p. 14-28"
    rows = [[360, y, 573, y + 11, 10, 0, i, t] for i, (y, t) in enumerate([(701, left), (718, right)])]
    block = _block("3 - " + left + "\n" + right, "Footnote", 698, "note", 36)
    return _fixture(rows, [block], left + " " + right, note=True)


def _check(a, m):
    before = deepcopy(m)
    blocks.apply(a, m, "fr")
    snap = deepcopy((m, a.changes, a.evidence))
    blocks.apply(a, m, "fr")
    assert snap == (m, a.changes, a.evidence)
    assert before["footnote_refs"] == m["footnote_refs"]
    return before


def test_bibliography_sidebar_requires_reading_header_and_book_imprint():
    a, m = _books()
    before = _check(a, m)
    assert [r["year"] for r in m["references"]] == ["1994", "1982"]
    assert m["references"][0]["title"] == "Le livre imprimé"
    assert m["references"][1]["authors"] == ["A. Picard", "L. Marchand"]
    assert m["references"][1]["pages"] is None
    assert a.evidence["french_work_blocks"]["before"] == before["references"][0]


def test_same_page_suggestions_or_a_disputed_reading_are_not_bibliography():
    for source in ("heading", "second reading", "body", "linked"):
        a, m = _books()
        if source == "heading":
            a.pages[0]["lines"][0][-1] = "Sites Internet"
        elif source == "second reading":
            a._ocr[1]["unified"][2]["readings"][1]["text"] = "Le livre imprimé"
        elif source == "body":
            a.pages[0]["lines"][2][-1] = "Le livre numérique"
        else:
            m["citation_spans"] = [dict(linked_refs=[dict(index=0)])]
        assert _check(a, m) == m and not a.changes


def test_one_footnote_stays_intact_when_its_bibliography_mirror_is_split():
    a, m = _works()
    _check(a, m)
    assert len(m["footnote_refs"]) == 1
    assert [r["num"] for r in m["references"]] == ["3", "3"]
    assert [r["year"] for r in m["references"]] == ["1985", "1991"]
    first, second = m["references"]
    assert first["et_al"] and first["authors"] == ["DUPONT P."]
    assert first["title"] is None
    assert (second["volume"], second["issue"], second["pages"]) == ("IV", "2", "14-28")
    assert set(a.changes) == {"references"}


def test_an_unsourced_or_ambiguous_note_is_left_alone():
    for source in ("no note", "no printed mark", "one reading", "prose"):
        a, m = _works()
        if source == "no note":
            m["footnote_refs"] = []
        elif source == "no printed mark":
            a.pages[0]["lines"].pop()
        elif source == "one reading":
            a._ocr[1]["unified"][0]["readings"].pop()
        else:
            a._ocr[1]["unified"][0]["main_text"] = "3 - Voir les travaux de Martin (2002) et Dupont (2004)."
        assert _check(a, m) == m and not a.changes
