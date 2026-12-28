"""Require independent typographic and textual evidence for French summaries."""

from dataclasses import replace
from types import SimpleNamespace

from layoutx.latin import french_front_bands as bands
from layoutx.ru.source import Article, Line

TITLE = "Mesures acoustiques et analyse des matériaux de construction"
AUTHOR = "Claude Renault"
FRENCH = (
    "Cet article présente la méthode et les objectifs de la recherche menée avec les équipes locales.",
    "La démarche consiste à étudier la propagation des ondes sur des matériaux de construction.",
    "Cette contribution permet de comparer les résultats obtenus dans les différents bâtiments.",
)


def row(s, y=60, x=65, end=540, style=0, block=1):
    return Line(1, x, y, end, y + 10, 10, style, block, s)


def setup(style=16, french=FRENCH, left=65, right=540):
    content = [row(TITLE, block=0), row(AUTHOR, y=93)]
    content.extend(row(s, 182 + j * 12, left, right, style, 2) for j, s in enumerate(french))
    a = SimpleNamespace(
        language="fr",
        count=1,
        start=1,
        pages=[{"w": 600, "h": 820}],
        absences={"abstract": {}, "keywords": {}},
        flags={},
        evidence={},
        changes={},
    )
    a.ocr = lambda p: {"unified": []}
    a.first = content
    a.rows = a.ocr_lines = lambda p: content
    a.location = lambda lines: Article.location(a, lines)
    a.set = lambda *args: Article.set(a, *args)
    m = {"title": {"value": TITLE}, "authors": [{"name": AUTHOR}]}
    return a, m, content


def test_third_page_requires_deposit_sheet():
    for has_cover in (False, True):
        a, m, content = setup()
        a.count = 3
        a.pages *= 3
        a.first = [row("To cite this version:" if has_cover else "Un autre article")]
        a.rows = a.ocr_lines = lambda p, src=content: [replace(r, page=p) for r in src] if p == 3 else []
        bands.apply(a, m)
        assert ("abstract" in m) == has_cover
        if has_cover:
            assert a.evidence["abstract"]["page"] == 3


def test_review_requires_distinct_heading_and_printed_summary():
    a, m, lines = setup()
    lines.append(row("Le premier chapitre étudie la méthode.", y=290, block=3))
    bands.apply(a, m)
    assert m["abstract"]["value"] == " ".join(FRENCH)
    assert "abstract" not in a.absences and "keywords" in a.absences
    assert a.evidence["abstract"]["page"] == 1


def test_ordinary_opening_unconfirmed_ocr_or_other_title_are_not_summaries():
    for reject in ("prose", "ocr", "title", "byline", "existing", "missing"):
        a, m, lines = setup(0 if reject == "prose" else 16)
        if reject == "ocr":
            a.ocr_lines = lambda p, src=lines: src[:2]
        if reject == "title":
            m["title"]["value"] = "Une autre étude, parue dans le même numéro"
        if reject == "byline":
            m["authors"] = [{"name": "Jean Albert"}]
        if reject == "existing":
            m["abstract"] = {"value": "existing"}
        if reject == "missing":
            a.absences.clear()
        bands.apply(a, m)
        assert not a.changes and not a.flags, reject


def test_bilingual_columns_have_separate_original_locations():
    a, m, lines = setup(0, right=285)
    english = (
        "This paper presents a method of analysis and explains the objectives of the research.",
        "The approach consists in studying the propagation of waves in building materials.",
        "It compares the results of the tests in the different buildings and describes the method.",
    )
    lines.extend(row(s, 182 + j * 12, 313, 541, 2, 3) for j, s in enumerate(english))
    bands.apply(a, m)
    assert m["abstract"]["value"] == " ".join(FRENCH)
    assert m["abstract_en"]["value"] == " ".join(english)
    assert m["abstract"]["box"][2] < m["abstract_en"]["box"][0]


def test_slash_keywords_recover_terms_but_flag_damaged_abstract():
    damaged = (
        "Ce travail concerne les atériaux de construction et la transmission du signal dans les immeubles.",
    ) + FRENCH[1:]
    a, m, lines = setup(0, damaged)
    lines.extend(
        [
            row("acoustiques / analyse / construction", y=245, block=3),
            row("1. Introduction", y=290, block=4),
        ]
    )
    bands.apply(a, m)
    assert m["keywords"] == ["acoustiques", "analyse", "construction"]
    assert "abstract" not in m and "abstract" in a.flags and not a.absences


def test_formula_in_styled_summary_requires_review():
    a, m, _ = setup(16, (FRENCH[0].replace("la méthode", "la transition 3H4 → 3H5"),) + FRENCH[1:])
    bands.apply(a, m)
    assert "abstract" not in m and "abstract" not in a.absences
    assert "公式" in a.flags["abstract"]


def test_raised_levels_need_pdf_positions_and_matching_ocr_subscripts():
    first = FRENCH[0].replace("la méthode", "la transition 2P1 → 3S2")
    formula = r"$ ^{2}P_{1} \rightarrow ^{3}S_{2} $"
    for text, raised in ((formula, "2, 3"), (formula, "2, 4"), (formula.replace("S_{2}", "S_{7}"), "2, 3")):
        a, m, lines = setup(16, (first,) + FRENCH[1:])
        a.pages[0]["superscripts"] = {"2": (raised, first.replace("2P1 → 3S2", "P1 → S2"))}
        a.ocr_lines = lambda p, src=lines, value=text: src + [row("la transition " + value)]
        bands.apply(a, m)
        if text == formula and raised == "2, 3":
            assert "²P₁ → ³S₂" in m["abstract"]["value"]
            assert "abstract" not in a.absences and "abstract" not in a.flags
        else:
            assert "abstract" not in m and "abstract" in a.flags


def test_cover_text_requires_the_two_keyword_lists_and_credits():
    for paired in (True, False):
        a, m, lines = setup(0, left=160, right=440)
        lines[2:] = [row(s, 330 + j * 12, 160, 440, 0, 2) for j, s in enumerate(FRENCH)]
        lines.extend(
            [
                row("Texte : Claude Renault", y=650, block=3),
                row("Mots-clés : matériaux, construction", y=670, block=4),
                row("Keywords: materials, building", y=694, block=5),
            ]
        )
        m["keywords"] = ["matériaux", "construction"]
        m["keywords_en"] = ["materials", "building"] if paired else []
        del a.absences["keywords"]
        bands.apply(a, m)
        assert ("abstract" in m) == paired


def test_separate_editorial_text_never_becomes_a_verified_summary():
    research = (
        "Cet article présente la synthèse des résultats de notre enquête sur le coût des travaux.",
        *FRENCH[1:],
    )
    editorial = ("La publication des résultats de cette enquête a été plusieurs fois reportée.", *FRENCH[1:])
    for separate in (True, False):
        a, m, lines = setup(0, research)
        lines.extend(row(s, 224 + j * 12, block=3) for j, s in enumerate(editorial))
        scanned = [*lines[:2], row(" ".join(research)), row(" ".join(editorial))]
        if not separate:
            scanned = [*lines[:2], row(" ".join(research + editorial))]
        a.ocr_lines = lambda p, src=scanned: src
        bands.apply(a, m)
        assert "abstract" in a.flags and "abstract" not in a.absences
        if separate:
            assert m["abstract"]["value"] == " ".join(research)
            assert m["abstract"]["confidence"]["level"] == "low"
            assert a.evidence["abstract"]["excluded"]["quote"].startswith("La publication")
        else:
            assert "abstract" not in m


def test_source_note_for_another_language_is_conditional_and_idempotent():
    from layoutx.latin.evidence import _other_language

    a, m, _ = setup()
    a.count = 3
    note = {"pages": [1, 3], "reason": "未发现法语摘要。", "rule": "fr_no_printed_abstract"}
    a.absences["abstract"] = note
    a.evidence["abstract_en"] = {"rule": "fr_en_abstract_pdf_marked", "page": 2}
    m["abstract_en"] = {"value": "A study of construction materials."}
    a.flags["abstract_en"] = "待核"
    _other_language(m, a)
    assert "英文" not in note["reason"]
    a.flags.clear()
    for _ in range(2):
        _other_language(m, a)
    assert note["pages"] == [1, 2, 3] and note["reason"].count("英文") == 1
    assert "abstract" not in m and "abstract" in a.absences


def test_multiple_affiliation_markers_follow_the_printed_order(monkeypatch):
    from layoutx.latin import portuguese_links

    monkeypatch.setattr(portuguese_links, "_runs", lambda a, p: [(["3", "2", "3"], "Dept", [])])
    monkeypatch.setattr(portuguese_links, "_work", lambda s: "Dept")
    authors = [{"markers": ["2"]}, {"markers": ["3"]}]
    notes = portuguese_links._marker_notes(None, 1, authors, {0, 1})
    assert [(item.code, item.people) for item in notes] == [("3", {1}), ("2", {0})]
