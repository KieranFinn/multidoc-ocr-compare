"""Synthetic tests for the post-absence citation review."""

from copy import deepcopy

from layoutx.latin import citation_review as review
from layoutx.ru.source import Article


def _case(lang, *pages):
    doc = {"sha256": "a" * 64, "pages": []}
    ocr = {}
    for p, lines in enumerate(pages, 1):
        native = []
        blocks = []
        for i, (x, y, end, text) in enumerate(lines):
            box = [x, y, end, y + 9]
            native.append([*box, 9, 0, i, text])
            blocks.append(
                {
                    "uid": f"u{p}_{i}",
                    "box": box,
                    "main_text": text,
                    "members": {channel: [{"text": text, "box": box}] for channel in ("dots", "paddle")},
                }
            )
        doc["pages"].append({"w": 600, "h": 800, "lines": native})
        ocr[p] = {"w": 600, "h": 800, "unified": blocks}
    a = Article(doc, ".")
    a._ocr = ocr
    a.language = a.profile = lang
    a.start = 1
    a.evidence["citation_spans"] = {"rule": lang + "_printed_page_citation"}
    return a, {
        "authors": [],
        "citation_spans": [],
        "references": [],
        "footnote_refs": [],
    }


def test_descending_ranges_are_retained_with_review():
    a, m = _case("fr", [])
    m["citation_spans"] = [{"citation_text": "(p. 709-702)", "page": 1}]
    before = deepcopy(m)
    review.apply(a, m)
    assert before == m
    assert "709-702" in a.flags["citations_or_footnotes"]


def test_shortened_page_ranges_or_question_titles_are_not_corrupt():
    a, m = _case("pt", [])
    m["citation_spans"] = [
        {"citation_text": raw, "page": 1}
        for raw in (
            "(pp. 132-5)",
            "(p. 60-61)",
            "(V. J. Lenoir, Quel statut ? : Droit, 2013, étude 12)",
        )
    ]
    review.apply(a, m)
    assert not a.flags


def test_unclear_locator_preserved_but_cannot_pass():
    a, m = _case("fr", [])
    raw = "(l; II? p; 73)"
    m["citation_spans"] = [{"citation_text": raw, "page": 1}]
    review.apply(a, m)
    assert raw in a.flags["citations_or_footnotes"]
    assert a.evidence["citation_spans"]["review"][0]["raw"] == raw


def test_prior_citation_source_is_never_changed():
    a, m = _case("fr", [])
    a.evidence["citation_spans"]["rule"] = "curated"
    m["citation_spans"] = [{"citation_text": "(p. 100-090)", "page": 1}]
    before = deepcopy(m)
    review.apply(a, m)
    assert not a.flags and before == m


def test_affiliation_note_is_not_a_scholarly_reference():
    a, m = _case(
        "pt",
        [(51, 130, 241, "Ana Dias*"), (51, 678, 241, "* Da Universidade de Lisboa")],
    )
    m["authors"] = [{"name": "Ana Dias", "markers": ["*"], "affiliation": "Universidade de Lisboa"}]
    a.absent(m, review._FIELD, "old", "pt_no_citations_or_notes", [1])
    review.apply(a, m)
    assert "Universidade de Lisboa" in a.absences[review._FIELD]["reason"]
    assert not m["references"] and not m["footnote_refs"] and not m["citation_spans"]


def test_translation_note_requires_agreement_and_preserves_existing_flags():
    text = "O texto original em inglês foi publicado na revista de História. Tradução para o português de Ana Gomes do Departamento de Letras."
    a, m = _case("pt", [(40, 654, 514, text)])
    a.absent(m, review._FIELD, "old", "pt_no_citations_or_notes", [1])
    review.apply(a, m)
    note = a.absences[review._FIELD]
    assert "Ana Gomes" in note["reason"] and "Departamento" not in note["reason"]
    assert not m["references"] and not m["footnote_refs"]
    a.absent(m, review._FIELD, "old", "pt_no_citations_or_notes", [1])
    a.flags[review._FIELD] = "ambiguous"
    review.apply(a, m)
    assert a.flags[review._FIELD] == "ambiguous" and a.absences[review._FIELD]["reason"] == "old"


def test_numbered_notes_continue_only_in_the_next_left_column():
    for marked in (True, False):
        body = "A ideia.1 O argumento.2" if marked else "A ideia. O argumento."
        a, m = _case(
            "pt",
            [
                (40, 110, 250, body),
                (305, 560, 404, "Notas"),
                (305, 593, 313, "1"),
                (
                    323,
                    593,
                    531,
                    "O primeiro comentário apresenta os resultados das análises realizadas antes do estudo.",
                ),
                (305, 697, 313, "2"),
                (
                    323,
                    697,
                    538,
                    "O autor desenvolve a sua proposta a partir de uma questão ainda",
                ),
            ],
            [
                (30, 40, 143, "RESENHAS"),
                (
                    59,
                    80,
                    280,
                    "não resolvida pelos demais pesquisadores, como indicado na publicação original.",
                ),
                (325, 80, 530, "Uma obra diferente, novo texto."),
                (42, 166, 242, "João Silva é professor."),
            ],
        )
        m["citation_spans"] = [{"citation_text": "(p. 60)", "page": 1}]
        review.apply(a, m)
        assert len(m["footnote_refs"]) == (2 if marked else 0)
        if marked:
            second = m["footnote_refs"][1]
            assert second["page"] == 1 and second["page_end"] == 2
            assert second["raw"].endswith("publicação original.")
            assert "professor" not in second["raw"] and "diferente" not in second["raw"]
        assert not m["references"]
