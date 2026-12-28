from copy import deepcopy

from layoutx.latin import page_citations as pc
from layoutx.ru.source import Article


def _case(*pages, lang="fr"):
    data = {"sha256": "c" * 64, "pages": []}
    ocr = {}
    for page, lines in enumerate(pages, 1):
        native = []
        blocks = []
        for j, text in enumerate(lines):
            b = [54, 84 + 12 * j, 512, 94 + 12 * j]
            native.append([*b, 10, 0, j, text])
            blocks.append({"main_text": text, "box": b, "uid": f"u{page}_{j}", "type": "Text"})
        data["pages"].append({"w": 600, "h": 808, "lines": native})
        ocr[page] = {"w": 600, "h": 808, "unified": blocks}
    a = Article(data, ".")
    a.language = a.profile = lang
    a._ocr = ocr
    a.start = 1
    return a, {"references": [], "footnote_refs": [], "citation_spans": []}


def test_prose_reference_and_locator():
    a, m = _case(
        [
            "Santos e Alves (2004, p. 7) mostram...",
            "A transformação está descrita como “um salto” (p. 15).",
        ],
        lang="pt",
    )
    pc.apply(a, m)
    assert [c["citation_text"] for c in m["citation_spans"]] == [
        "Santos e Alves (2004, p. 7)",
        "(p. 15)",
    ]
    for c in m["citation_spans"]:
        assert c["sentence"][slice(*c["offset"])] == c["citation_text"]
        assert c["linked_refs"] == []


def test_scientific_author_year_with_a_unique_reference():
    a, m = _case(
        ["D’autres travaux (de Almeida et al., 2005) ont confirmé ce choix."],
        ["Bibliographie", "De Almeida P, Freitas F (2005) Le prix du choix."],
    )
    m["references"] = [
        {
            "page": 2,
            "uid": "u2_1",
            "raw": "De Almeida P, Freitas F (2005) Le prix du choix.",
        }
    ]
    pc.apply(a, m)
    assert len(m["citation_spans"]) == 1
    assert m["citation_spans"][0]["linked_refs"] == [{"index": 0, "num": None, "uid": "u2_1"}]


def test_no_dates_figure_pointers_or_bibliography():
    a, m = _case(
        [
            "L'accord de Paris (2015) fut adopté ici.",
            "Cette image figure 2 (p. 17).",
            "Voir le document (cf. figure 2, p. 17).",
            "Ce poster (p. 344) illustre la méthode.",
            "Les résultats (1999-2003) sont disponibles.",
        ],
        ["Bibliographie", "Notice (A. MOREL et F. SAINT, 2000)."],
    )
    pc.apply(a, m)
    assert not m["citation_spans"] and not m["footnote_refs"]


def test_explicit_references_and_edition():
    a, m = _case(
        [
            "Travaux cités (A. MARTIN et S. MOREL, 1992).",
            "Le retour de l'auteur (voir Sciences 55 - 2011).",
            "Le texte suivant (éd. Rabe 1909) précise la chose.",
            "Les calculs antérieurs (cf. B.É.C., t. 160, 2002, p. 229-270).",
        ]
    )
    pc.apply(a, m)
    assert len(m["citation_spans"]) == 4


def test_existing_fields_are_untouched():
    for field in ("citation_spans", "footnote_refs"):
        a, m = _case(["Travaux cités (A. MARTIN et S. MOREL, 1992)."])
        m[field] = [{"raw": "already verified"}]
        before = deepcopy(m)
        pc.apply(a, m)
        assert m == before


def test_roman_note_series_needs_body_markers():
    for marks in (False, True):
        body = "As ideias.ii As obras.iii As fontes.iv" if marks else "As ideias, as obras e as fontes."
        a, m = _case(
            [body],
            [n + " FONTES, Ana. Uma história do livro. Lisboa, 1987." for n in ["i", "ii", "iii", "iv", "v"]],
            lang="pt",
        )
        pc.apply(a, m)
        assert len(m["footnote_refs"]) == (5 if marks else 0)
