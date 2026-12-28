"""French publication proofs require a matching article and actual printed evidence."""

from copy import deepcopy

from layoutx.latin import french_folios as ff
from layoutx.ru.source import Article


_TITLE = "Les chemins de la cartographie médiévale"
_NAME = "Claire Dubois"
_JOURNAL = "Revue des plantes"


def _fixture(*sheets, pages="1-5", year=2012, volume=7, issue=2, extra=(), title=_TITLE, journal=_JOURNAL):
    citation = f"{_NAME}. {title}. {journal}, {year}, {volume} ({issue}), pp.{pages}."
    raw = {"sha256": "a" * 64, "pages": []}
    for rows in (["To cite this version:", citation, *extra], *sheets):
        lines = []
        for j, row in enumerate(rows):
            y, label = row if isinstance(row, tuple) else (160 + j * 14, row)
            lines.append([50, y, 530, y + 11, 11, 0, j, label])
        raw["pages"].append({"w": 600, "h": 800, "lines": lines})
    a = Article(raw, ".")
    a._ocr = {p: {} for p in range(1, a.count + 1)}
    a.profile = a.language = "fr"
    a.article_start = 2
    m = {"authors": [{"name": _NAME}]}
    for k, v in dict(
        title=title, journal=journal, pages=pages, year=year, issue=issue, volume=volume
    ).items():
        if v is None:
            a.absent(m, k, "未另列", "fr_no_serial")
        else:
            a.set(m, k, v, a.rows(1)[1], "fr_hal_" + ("pages" if k == "pages" else "serial"))
    a.changes.clear()
    return a, m


def _assumed(a, m):
    a.evidence["pages"]["rule"] = "fr_contiguous_folios"
    a.flags["pages"] = "正文题名页未印起页，推算页段，需核对。"


def _twice(a, m):
    ff.apply(a, m)
    snap = deepcopy((m, a.changes, a.flags, a.evidence, a.absences))
    ff.apply(a, m)
    assert snap == (m, a.changes, a.flags, a.evidence, a.absences)
    assert not (a.flags.keys() & a.absences.keys())


def test_suppressed_first_folio_needs_an_independent_total():
    for denominator, resolved in [("", False), ("/5", True), ("/6", False)]:
        sheets = [[(755, str(i) + denominator)] for i in range(2, 6)]
        a, m = _fixture([_TITLE, _NAME, _JOURNAL, "2012"], *sheets)
        _assumed(a, m)
        _twice(a, m)
        assert ("pages" not in a.flags) == resolved
        if resolved:
            assert a.evidence["pages"]["first_folio_visible"] is False
            assert a.evidence["pages"]["extent"] == 5


def test_denominator_is_not_enough_if_the_signature_is_wrong_or_the_sequence_breaks():
    for author, numerals in [("Paul Bernard", (2, 3, 4, 5)), (_NAME, (2, 3, 5, 5))]:
        sheets = [[(755, f"{i}/5")] for i in numerals]
        a, m = _fixture([_TITLE, author, _JOURNAL, "2012"], *sheets)
        _assumed(a, m)
        _twice(a, m)
        assert a.flags["pages"] and not a.changes


def test_signed_article_and_extent_distinguish_12_pages_from_page_12():
    for labels, resolves in [
        (("5 p.", "5 p."), True),
        (("pp.5", "pp.5"), False),
        (("5 p.", "6 p."), False),
        (("5 p.",), False),
    ]:
        a, m = _fixture(
            [_TITLE, "Introduction"],
            [(755, "2")],
            [(755, "3")],
            [_NAME, (755, "4")],
            [(755, "5")],
            extra=labels,
        )
        _assumed(a, m)
        _twice(a, m)
        assert ("pages" not in a.flags) == resolves
        if resolves:
            assert a.evidence["pages"]["numbered_final_leaf_only"]


def test_named_running_fraction_is_evidence_for_both_bounds():
    sheets = [[(752, f"{_TITLE} - {i}/5")] for i in range(1, 6)]
    sheets[0] += [_NAME, "Revue des plantes, 2012"]
    a, m = _fixture(*sheets, pages="5")
    _twice(a, m)
    assert m["pages"]["value"] == "1-5"
    assert a.evidence["pages"]["prior"]["value"] == "5"
    assert not a.flags


def test_article_number_does_not_replace_visible_pagination():
    a, m = _fixture(
        [_TITLE, _NAME, "Recommended Citation", "Article 7"],
        [_TITLE, (754, "1")],
        [(754, "2")],
        [(754, "3")],
        pages="7",
    )
    _twice(a, m)
    assert m["pages"]["value"] == "1-3"
    assert a.evidence["pages"]["article_id"] == "7"
    assert not a.flags


def test_do_not_replace_print_pages_by_an_electronic_editions_folios():
    for warning, replace in [("", True), ("Édition imprimée", False)]:
        a, m = _fixture(
            [
                _TITLE,
                _NAME,
                "Référence électronique",
                "document 71",
                "https://journals.openedition.org/rev/892",
                warning,
            ],
            [_TITLE, (33, "1")],
            [(33, "2")],
            [(33, "3")],
            pages="71",
        )
        _twice(a, m)
        assert m["pages"]["value"] == ("1-3" if replace else "71")


def test_online_issue_number_in_page_field_stays_in_review():
    a, m = _fixture(
        [_TITLE, _NAME, "Référence électronique", "21 | 2012", "https://journals.openedition.org/rev/892"],
        [_TITLE, (33, "1")],
        [(33, "2")],
        [(33, "3")],
        pages="21",
        issue=21,
    )
    _twice(a, m)
    assert m["pages"]["value"] == "1-3"
    assert "期号" in a.flags["pages"]


def test_manuscript_numbers_are_not_print_pagination():
    a, m = _fixture(
        [_TITLE, _NAME, "Accepted Manuscript"],
        [(750, "Page 1 of 3")],
        [(750, "Page 2 of 3")],
        [(750, "Page 3 of 3")],
        pages="428",
    )
    _twice(a, m)
    assert m["pages"]["value"] == "428"
    assert "录用稿" in a.flags["pages"] and m["pages"]["confidence"]["level"] == "low"
    assert a.evidence["pages"]["prior"]["page"] == 1


def test_existing_conflict_survives_even_if_numbers_form_a_run():
    a, m = _fixture([_TITLE, _NAME, _JOURNAL, "2012"], *[[(755, f"{i}/5")] for i in range(2, 6)])
    a.evidence["pages"]["rule"] = "fr_competing_print_ranges"
    a.flags["pages"] = "印刷页实质冲突"
    _twice(a, m)
    assert a.flags["pages"] == "印刷页实质冲突" and not a.changes


def test_issue_and_month_are_not_a_volume_and_issue():
    header = "Revue des plantes n° 42 [ novembre 2012 ]"
    a, m = _fixture(*[[(42, header)] for _ in range(4)], volume=42, issue="Novembre")
    _twice(a, m)
    assert m["issue"]["value"] == 42 and m["volume"]["value"] is None
    assert a.absences["volume"]["pages"] == [2, 5]


def test_abbreviated_serial_needs_a_matching_journal_extent_and_year():
    for journal, changes in [(_JOURNAL, True), ("Revue de culture", False)]:
        header = "Rev. Plant. (2012) 31:1-5"
        a, m = _fixture(*[[(42, header)] for _ in range(5)], volume=None, journal=journal)
        _twice(a, m)
        assert (m["volume"]["value"] == 31) == changes
        assert ("volume" in a.absences) != changes


def test_correction_of_different_volume_must_keep_the_conflict_visible():
    head = "Vol. 33, n° 2, 1-5."
    a, m = _fixture([_TITLE, _JOURNAL, "2012", (42, head)], [(42, head)])
    _twice(a, m)
    assert m["volume"]["value"] == 33 and "卷 7" in a.flags["volume"]
    assert a.evidence["volume"]["prior"]["value"] == 7


def test_body_mentions_do_not_qualify_as_running_serials():
    head = "Vol. 33, n° 2, 1-5."
    a, m = _fixture([_TITLE, _JOURNAL, "2012", head], [head], [head])
    _twice(a, m)
    assert m["volume"]["value"] == 7 and not a.changes


def test_download_path_needs_a_matching_publisher_and_self_citation():
    for issuer, hit in [("editeur.org", True), ("autre.org", False)]:
        a, m = _fixture(
            [
                _TITLE,
                _NAME,
                "Revue des plantes, Volume 7, 2012, pages 1 à 5",
                "Comment citer cet article ?",
                "Revue des plantes, 7, 1-5",
                "Comment télécharger cet article ?",
                "https://editeur.org/publications/",
                "revue-revue-des-plantes/volume-7-numero-9/",
                "Tous les articles",
                f"https://{issuer}/publications/revue-revue-des-plantes/",
            ],
            issue=None,
        )
        _twice(a, m)
        assert (m["issue"]["value"] == 9) == hit
        assert ("issue" in a.absences) != hit


def test_incomplete_or_other_language_sources_are_ignored():
    for issue in ("language", "incomplete_source"):
        head = "Vol. 33, n° 2, 1-5."
        a, m = _fixture([_TITLE, _JOURNAL, "2012", (42, head)], [(42, head)])
        setattr(a, issue, "pt" if issue == "language" else "缺页")
        _twice(a, m)
        assert m["volume"]["value"] == 7 and not a.changes
