"""Explicit source mentions where the first pass found no callouts or notes."""

from copy import deepcopy

import pytest

from layoutx.ru import printed_sources as ps
from layoutx.ru.review import catalog_warnings
from layoutx.ru.source import Article
from layoutx.ru.status import CITATIONS


def paper(tmp_path, text, ref=None):
    data = {
        "sha256": "hash",
        "pages": [{"w": 600, "h": 810, "lines": [[40, 100, 550, 115, 12, 0, 1, text]]}],
    }
    a = Article(data, tmp_path)
    a._ocr[1] = {
        "w": 600,
        "h": 810,
        "unified": [{"type": "Text", "box": [40, 99, 550, 117], "main_text": text, "uid": "b1"}],
    }
    a.absences[CITATIONS] = {"reason": "no callout", "pages": [1]}
    m = {"citation_spans": [], "references": [], "footnote_refs": []}
    if ref:
        m["references"] = [dict(page=2, uid="b2", num="1", raw=ref)]
    return a, m


@pytest.mark.parametrize(
    ("language", "text", "expected", "year"),
    [
        (
            "ru",
            "Принят Федеральный закон № 702-ФЗ «О научном обмене» от 8 июня 2018 года.",
            "Федеральный закон № 702-ФЗ «О научном обмене» от 8 июня 2018 года",
            "2018",
        ),
        ("ru", "В книге «Этика науки сегодня» вы пишете об этом.", "«Этика науки сегодня»", None),
        (
            "ru",
            "Автор дал рецензию на книгу: Иванова О. Н. 2012. Будущее биологии. М.: Наука.",
            "Иванова О. Н. 2012. Будущее биологии. М.: Наука.",
            "2012",
        ),
        ("pt", "Vejam o Tratado de Lisboa (2007).", "Tratado de Lisboa (2007)", "2007"),
        ("pt", "Destacam a Lei 5555-A, de 1987, por exemplo.", "Lei 5555-A, de 1987", "1987"),
        ("fr", "Voir le décret n°2016-222 du 30 juin 2016.", "décret n°2016-222 du 30 juin 2016", "2016"),
        ("fr", "Au sens de l’article 17 du Règl. 1111/2004.", "article 17 du Règl. 1111/2004", None),
        ("fr", "Voir CJUE, 4 juin 2008, C-53/06, § 6.", "CJUE, 4 juin 2008, C-53/06", "2008"),
    ],
)
def test_explicit_sources(tmp_path, language, text, expected, year):
    a, m = paper(tmp_path, text)
    ps.apply(a, m, language)
    (c,) = m["citation_spans"]
    i, j = c["offset"]
    assert c["sentence"][i:j] == c["citation_text"] == expected
    assert c["year"] == year and c["uid"] == "b1" and not c["linked_refs"]
    assert CITATIONS not in a.absences and CITATIONS not in a.flags
    assert a.evidence["citation_spans"]["locations"][0]["quote"] == expected
    initial = deepcopy(m)
    ps.apply(a, m, language)
    assert m == initial


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("fr", "Une mesure prise en 2015. [1] DT = 4.2 [2]"),
        ("fr", "La loi du 45 mars 2014 a été citée."),
        ("ru", "Учитель школы № 5. Федеральный закон № 75."),
        ("ru", "Завтра в 10 часов состоится обзор книги «Научная картина»."),
        ("pt", "De acordo com a Silva (2002), a análise prossegue."),
        ("pt", "De acordo com Souza (1995), trata-se do ano de 1991."),
    ],
)
def test_no_free_dates_credits_or_formulae(tmp_path, language, text):
    a, m = paper(tmp_path, text)
    ps.apply(a, m, language)
    assert not m["citation_spans"] and CITATIONS in a.absences


@pytest.mark.parametrize(
    "guard", ["protected", "manual", "abstract", "title", "existing", "collection", "flag", "incomplete"]
)
def test_guards(tmp_path, guard):
    text = "Le décret du 22 avril 2001 est ici mentionné."
    a, m = paper(tmp_path, text)
    if guard == "manual":
        m["manual"] = True
    if guard in ("abstract", "title"):
        m[guard] = {"value": text}
    if guard == "existing":
        m["footnote_refs"] = [{"raw": "source"}]
    if guard == "collection":
        a.evidence["collection_entries"] = {"count": 2}
    if guard == "flag":
        a.flags[CITATIONS] = "待核"
    if guard == "incomplete":
        a.incomplete_source = True
    ps.apply(a, m, "fr", protected=("citation_spans",) if guard == "protected" else ())
    assert not m["citation_spans"] and CITATIONS in a.absences


def test_repeated_title_only_excluded_within_the_abstract(tmp_path):
    text = "В книге «История двух миров» вы пишете об этом."
    a, m = paper(tmp_path, text)
    m["abstract"] = {"value": "Мы обсудили «История двух миров»."}
    a.pages.insert(0, {"w": 600, "h": 810, "lines": []})
    a._lines.clear()
    a.count = 2
    a._ocr[2] = a._ocr.pop(1)
    a.evidence["abstract"] = {"page": 1, "page_end": 1}
    ps.apply(a, m, "ru")
    assert m["citation_spans"][0]["page"] == 2


def test_overlapping_ocr_member_proves_the_anchor(tmp_path):
    text = "Voir la loi du 9 février 2009."
    a, m = paper(tmp_path, text)
    b = a.ocr(1)["unified"][0]
    b.update(
        box=[50, 10, 553, 37],
        type="Page-header",
        main_text="",
        members={"lane": [{"cat": "Text", "text": text, "box": [39, 98, 551, 115]}]},
    )
    ps.apply(a, m, "fr")
    assert m["citation_spans"][0]["uid"] == "b1"


@pytest.mark.parametrize("fault", ["other_page_area", "missing", "year", "ambiguous"])
def test_pending_if_ocr_cannot_corrobate(tmp_path, fault):
    text = "Voir la loi du 9 février 2009."
    a, m = paper(tmp_path, text)
    b = a.ocr(1)["unified"][0]
    if fault == "other_page_area":
        b["box"] = [40, 250, 555, 290]
    if fault == "missing":
        b["main_text"] = ""
    if fault == "year":
        b["main_text"] = text.replace("2009", "2010")
    if fault == "ambiguous":
        a.ocr(1)["unified"].append({**b, "uid": "b2"})
    ps.apply(a, m, "fr")
    assert not m["citation_spans"] and CITATIONS in a.flags and CITATIONS not in a.absences


@pytest.mark.parametrize("case", ["confirmed", "ambiguous", "foreign", "short_title"])
def test_unique_work_link(tmp_path, case):
    text = "Указана статья 100 ГК РФ."
    a, m = paper(tmp_path, text, "1. Гражданский кодекс РФ.")
    if case == "ambiguous":
        m["references"] *= 2
    if case == "foreign":
        m["references"][0]["raw"] = "1. Гражданский кодекс Франции."
    if case == "short_title":
        a, m = paper(
            tmp_path,
            "Статья 1 Федерального закона «О судах» применяется.",
            "Федеральный закон № 17-ФЗ «О судах в Российской Федерации».",
        )
    ps.apply(a, m, "ru")
    assert bool(m["citation_spans"][0]["linked_refs"]) == (case == "confirmed")


def test_printed_title_is_never_overwritten(tmp_path):
    title = "Entrevista com Ana s=Sobre as eleições"
    m = {"doc": "sample", "title": {"value": title}, "latin_extraction": {"profile": "pt"}}
    (tmp_path / "manifest.csv").write_text(
        "文件名,标题\nsample.pdf,Entrevista com Ana Sobre as eleições\n", encoding="utf-8"
    )
    assert "s=Sobre" in catalog_warnings(m, tmp_path / "out")[0]
    assert m["title"]["value"] == title
    m["title"]["value"] = title.replace("s=Sobre", "Sobre")
    assert not catalog_warnings(m, tmp_path / "out")
