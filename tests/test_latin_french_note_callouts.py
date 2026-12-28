"""Paired note markers must be backed by printed, located note text."""

from types import SimpleNamespace

from layoutx.latin import french_note_callouts as callouts
from layoutx.ru.source import Article, Line


def line(text, x=60, end=540, y=80, size=10):
    return Line(1, x, y, end, y + size, size, 0, 1, text)


def source(rows, ocr=""):
    a = SimpleNamespace(language="fr", count=1, pages=[{"w": 600, "h": 800}])
    a.ocr = lambda p: {"unified": [{"main_text": ocr}]}
    a.lines = a.rows = lambda p: rows
    a.flags, a.absences, a.evidence, a.changes = {}, {}, {}, {}
    a.location = lambda lines: Article.location(a, lines)
    a.set = lambda *args: Article.set(a, *args)
    return a


def test_inline_notes_need_the_full_series_of_callouts():
    calls = [line("règleNote 1 et référencesNote"), line("2 .")]
    notes = [line("Note 1 Une explication précise."), line("Note 2 Une autre note.")]
    assert not callouts._body_notes(notes)
    assert not callouts._body_notes(calls[:1] + notes)
    assert not callouts._body_notes(calls + notes[::-1])
    a = source(calls + notes)
    m = {"references": [{"raw": "existing"}]}
    callouts.apply(a, m, 1)
    assert m["references"] == [{"raw": "existing"}]
    assert [n["num"] for n in m["footnote_refs"]] == ["1", "2"]
    assert m["footnote_refs"][1]["raw"] == "Une autre note."
    assert m["footnote_refs"][1]["anchor"]["page"] == 1


def test_existing_notes_and_citations_are_untouched():
    for key in ("footnote_refs", "citation_spans"):
        data = {key: [{"num": "1"}]}
        callouts.apply(SimpleNamespace(language="fr"), data, 1)
        assert data == {key: [{"num": "1"}]}


def test_marginal_note_requires_an_anchor_or_review():
    side = [
        line("1 - Plateforme européenne", end=180, size=8),
        line("pour la certification.", end=180, y=90, size=8),
    ]
    a = source(side + [line("puis le label P.E. 1, sera adopté.", x=210)])
    m = {}
    callouts.apply(a, m, 1)
    assert m["footnote_refs"][0]["raw"] == "Plateforme européenne pour la certification."
    a = source(side)
    a.absences["citations_or_footnotes"] = {}
    m = {}
    callouts.apply(a, m, 1)
    assert not m and "citations_or_footnotes" in a.flags and not a.absences


def test_thesis_matches_signed_author_and_separates_address():
    head = line("Paul MARTIN *")
    note = line("• P. Martin, Sols.", y=705, size=7)
    text = "* P. Martin, Sols. Mémoire de gestion, juin 2001, 32 pages. (Centre de recherches, BP 5)"
    a = source([head, note], text)
    m = {}
    callouts.apply(a, m, 1)
    assert m["footnote_refs"][0]["raw"].endswith("BP 5)")
    assert m["references"][0]["raw"].endswith("32 pages.")
    assert m["references"][0]["year"] == "2001"
    assert m["references"][0]["title"] == "Sols"
    a = source([line("Paul DUPONT *"), note], text)
    assert not callouts._signed_thesis(a, 1)


def test_marginal_acronym_requires_one_body_match_and_complete_ocr_evidence():
    side = [
        line("1 - Institut français", end=158, size=8),
        line("des études expérimentales", end=158, y=90, size=8),
    ]
    body = line("Une enquête de l’I.F.E.E., présentée ici.", x=205)
    visible = "I.F.E.E., 1 - Institut français des études expérimentales"
    for times, ocr in [(1, visible), (2, visible), (1, visible.replace("expérimentales", "avancées"))]:
        extra = [line("Critères 1, 2, 4", x=205)] * 2
        a = source(side + [body] * times + extra, ocr)
        m = {}
        callouts.apply(a, m, 1)
        if times == 1 and ocr == visible:
            note = m["footnote_refs"][0]
            assert note["raw"] == "Institut français des études expérimentales"
            assert note["anchor"]["basis"] == "printed_acronym"
        else:
            assert not m and "citations_or_footnotes" in a.flags


def test_marginal_stars_match_case_and_count():
    group = [
        line("** Décret relatif aux travaux", x=30, end=130, size=8),
        line("de la commission chargée", x=30, end=130, y=90, size=8),
        line("de la réglementation.", x=30, end=130, y=100, size=8),
    ]
    anchor = line("élaboration du projet**.", x=270, y=106)
    a = source(group + [anchor])
    m = {}
    callouts.apply(a, m, 1)
    assert m["footnote_refs"][0]["num"] == "**"
    assert m["footnote_refs"][0]["raw"].endswith("réglementation.")
    for unmatched in ("élaboration du projet*.", "Pierre MARTIN**"):
        a = source(group + [line(unmatched, x=270, y=106)])
        m = {}
        callouts.apply(a, m, 1)
        assert not m and "citations_or_footnotes" in a.flags
