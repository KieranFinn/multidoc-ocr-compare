"""Boundary, OCR and false-positive checks for summaries outside regular bands."""

from layoutx.latin import section_summaries, summaries
from layoutx.ru.source import Article

FR = [
    "Ce rapport présente la situation des personnes dans les différentes régions de la France.",
    "Nous étudions la formation et le travail des diplômés dans les grandes entreprises.",
    "Les résultats de cette étude permettent de comparer les parcours et les salaires.",
    "La part des emplois dans le domaine de la santé augmente dans toutes les régions.",
]
PT = [
    "Este artigo analisa o papel das universidades públicas e a sua relação com o ensino",
    "e a formação dos jovens no Brasil, com base em uma pesquisa de campo realizada",
    "com os estudantes das escolas da região e os profissionais da educação.",
]


def line(y, s, size=10, x=60, end=530):
    return [x, y, end, y + size, size, 4, y, s]


def paper(lang, *pages):
    pdf = {
        "sha256": "a" * 64,
        "pages": [{"w": 600, "h": 800, "lines": lines} for lines in pages],
    }
    a = Article(pdf, ".")
    a.profile = a.language = lang
    a.absences = {"abstract": {}, "keywords": {}}
    a._ocr = {
        p: {
            "w": 600,
            "h": 800,
            "unified": [{"box": row[:4], "main_text": row[-1]} for row in rows],
        }
        for p, rows in enumerate(pages, 1)
    }
    return a


def test_combined_portuguese_requires_bilingual_evidence():
    page = [line(95, "Resumo e conclusões", 14)] + [line(140 + n * 12, s) for n, s in enumerate(PT)]
    a = paper("pt", page, [line(90, "Summary and conclusions")])
    meta = {}
    section_summaries.apply(a, meta)
    assert meta["abstract"]["value"] == " ".join(PT)
    assert "abstract" not in a.absences
    for other in ["Results", "Summary and conclusions"]:
        a = paper("pt", page, [line(90, other)])
        if other.startswith("Summary"):
            a._ocr[1] = {}
        meta = {}
        section_summaries.apply(a, meta)
        assert "abstract" not in meta and "abstract" in a.flags
        assert "abstract" not in a.absences


def test_report_summary_must_be_between_toc_and_intro():
    page = [line(80, "Synthèse – Résultats", 16)] + [line(140 + 13 * n, s) for n, s in enumerate(FR)]
    for before, after in [
        ("Sommaire", "Introduction"),
        ("Méthodes", "Introduction"),
        ("Sommaire", "Annexe"),
    ]:
        a = paper("fr", [line(60, before)], page, [line(60, after)])
        meta = {}
        section_summaries.apply(a, meta)
        if before == "Sommaire" and after == "Introduction":
            assert meta["abstract"]["value"] == " ".join(FR)
            assert a.evidence["abstract"]["page"] == 2
        elif before == "Sommaire":
            assert "abstract" not in meta and "abstract" in a.flags
        else:
            assert "abstract" not in meta and "abstract" in a.absences


def test_bracketed_review_needs_two_delimiters_and_matching_ocr():
    for closed, matching in [(True, True), (True, False), (False, True)]:
        page = [line(50, "SYNTHÈSE")]
        for n, s in enumerate(FR):
            raw = ("> " if n == 0 else "") + s + (" <" if n == 3 and closed else "")
            page.append(line(110 + 13 * n, raw, end=280))
        a = paper("fr", page, [line(80, "Summary")])
        if not matching:
            a._ocr[1] = {}
        meta = {"journal": {"value": "médecine/sciences"}}
        section_summaries.apply(a, meta)
        if closed and matching:
            assert meta["abstract"]["value"] == " ".join(FR)
        elif closed:
            assert "abstract" not in meta and "abstract" in a.flags
        else:
            assert "abstract" not in meta


def test_unlabelled_standfirst_and_sidebar_require_review():
    title = "La formation des diplômés"
    rows = [line(60, title, 20)]
    rows += [line(115 + n * 15, s, size=12, end=350) for n, s in enumerate(FR)]
    rows += [line(320, "L", size=36)]
    rows += [line(340 + n * 12, term, x=410) for n, term in enumerate(["ÉCOLE", "SALAIRE", "TRAVAIL"])]
    a = paper("fr", rows)
    meta = {"journal": {"value": "Céreq Bref"}, "title": {"value": title}}
    section_summaries.apply(a, meta)
    assert meta["abstract"]["value"] == " ".join(FR)
    assert meta["keywords"] == ["ÉCOLE", "SALAIRE", "TRAVAIL"]
    assert set(a.flags) == {"abstract", "keywords"} and not a.absences


def test_parenthesized_keyword_label():
    page = [line(145, "Mot(s)-clef(s) : école, formation, travail, salaire, emploi")]
    a = paper("fr", page)
    meta = {}
    summaries.apply(a, meta)
    assert meta["keywords"] == ["école", "formation", "travail", "salaire", "emploi"]
