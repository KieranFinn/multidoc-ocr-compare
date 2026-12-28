"""Bylines must identify a unique full spelling independently of an abbreviated citation."""

from layoutx.latin import given_names
from layoutx.ru.source import Article


def _read(names, rows, recognized=None, language="fr"):
    def page(lines):
        return {
            "w": 600,
            "h": 800,
            "lines": [[40, y, 500, y + 11, 11, 4, i, s] for i, (y, s) in enumerate(lines)],
        }

    a = Article({"sha256": "test", "pages": [page([(75, "To cite this version:")]), page(rows)]}, ".")
    a.language = language
    a._ocr = {
        1: {},
        2: {
            "w": 600,
            "h": 800,
            "unified": [
                {"uid": f"body_{i}", "box": [40, y, 500, y + 12], "main_text": text}
                for i, (y, text) in enumerate(rows if recognized is None else recognized)
            ],
        },
    }
    meta = {
        "authors": [
            {"name": n, "page": 1, "markers": ["1"], "affiliation": "Campus", "evidence": {"line": n}}
            for n in names
        ]
    }
    given_names.apply(a, meta)
    return a, meta["authors"]


def test_byline_expands_all_initials_with_separate_source_and_preserves_affiliation():
    a, people = _read(["J.L. Durand", "A. Le Roy"], [(205, "par Jean-Luc DURAND1 et André LE ROY2")])
    assert [p["name"] for p in people] == ["Jean-Luc Durand", "André Le Roy"]
    assert people[0]["page"] == 2
    assert people[0]["markers"] == ["1"] and people[0]["affiliation"] == "Campus"
    proof = a.evidence["authors"]["expanded"][0]
    assert proof["previous_location"]["page"] == 1 and proof["ocr"]["uid"] == "body_0"
    assert proof["abbreviation"] == "J.L. Durand" and proof["page"] == 2


def test_cannot_use_a_citation_partial_name_ocr_disagreement_or_ambiguous_identity():
    for rows, recognized in (
        ([(140, "selon Pierre MARTIN (2012)")], None),
        ([(98, "par Paul MARTIN"), (125, "par Pierre MARTIN")], None),
        ([(98, "par Pierre MARTIN")], [(98, "par Pauline MARTIN")]),
        ([(90, "par Pierre-Louis MARTIN")], None),
        ([(120, "Photo Pierre MARTIN")], None),
        ([(610, "Pierre MARTIN")], None),
        ([(98, "Pierre MARTIN")], []),
    ):
        a, people = _read(["P. Martin"], rows, recognized)
        assert people[0]["name"] == "P. Martin"
        assert not a.evidence
    a, _ = _read(["P. Martin", "P. Martin"], [(98, "Pierre MARTIN")])
    assert not a.evidence


def test_wrapped_author_and_reversed_signature():
    a, names = _read(
        ["A. Gomez", "L. Durand"],
        [(170, "par Jean MOREL, Ana"), (185, "GÓMEZ, Pierre JACQUES"), (212, "Durand Louis")],
    )
    assert [p["name"] for p in names] == ["Ana Gómez", "Louis Durand"]
    assert len(a.evidence["authors"]["expanded"]) == 2


def test_correspondence_footer_corroborates_multiple_initials_without_copying_email():
    a, people = _read(
        ["A. S. SOUZA"],
        [(720, "*Corresponding author: Ana Silva Souza – E-mail: sample@example.org")],
        language="pt",
    )
    assert people[0]["name"] == "Ana Silva Souza"
    assert "@" not in a.evidence["authors"]["expanded"][0]["quote"]


def test_repeated_name_needs_two_pages_and_preserves_surname_first_lists():
    head = "Jean MARTIN - Alice PERRIN - Claire Albert et Joël Étienne"
    for tail, expected in ((head, "Alice Perrin"), ("Jean MARTIN", "Alice Perin")):

        def page(t):
            return {"w": 600, "h": 800, "lines": [[40, 55, 500, 68, 12, 4, 1, t]]}

        a = Article({"sha256": "test", "pages": [page(head), page(tail)]}, ".")
        a.language = "fr"
        a._ocr = {1: {"w": 600, "h": 800, "unified": [{"box": [40, 55, 500, 68], "main_text": head}]}, 2: {}}
        m = {
            "authors": [
                {"name": name} for name in ["Jean Martin", "Alice Perin", "Claire Albert", "Étienne Joël"]
            ]
        }
        given_names.apply(a, m)
        assert m["authors"][1]["name"] == expected
        assert m["authors"][3]["name"] == ("Joël Étienne" if tail == head else "Étienne Joël")
