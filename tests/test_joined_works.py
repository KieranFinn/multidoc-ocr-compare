"""Conservative reconstruction of adjacent works and existing citation edges."""

from copy import deepcopy

from layoutx.ru import joined_works
from layoutx.ru.source import Article


_FIRST = "Barros, J. (2007). Teoria da literatura. São Paulo, SP: Editora Atlas."
_NEXT = "Silva, V. (2010). Política econômica. Lisboa, PT: Porto Editora."
_LAST = "Meyer, C. (2016). Le temps des arbres. Paris: Presses du Midi."


def _ref(raw, *, uid="one", page=1, num=None, style="authoryear"):
    return dict(raw=raw, page=page, uid=uid, box=[45, 70, 535, 150], style=style, num=num)


def _cite(name, year, index=0, uid="one"):
    return dict(
        kind="parenthetical",
        citation_text=f"({name}, {year})",
        authors=[name],
        year=year,
        linked_refs=[dict(index=index, uid=uid, num=None)],
    )


def _make(*texts, lang="pt", entries=None, spans=None):
    raw = " ".join(texts)
    rows = [[45, 70 + j * 17, 530, 80 + j * 17, 10, 0, j, text] for j, text in enumerate(texts)]
    a = Article({"pages": [{"lines": rows, "w": 600, "h": 780}], "sha256": "a" * 64}, ".")
    a.language = a.profile = lang
    a._ocr = {
        1: dict(
            w=600,
            h=780,
            unified=[
                dict(uid="one", box=[45, 70, 535, 80 + (len(rows) - 1) * 17], main_text=raw, type="Text")
            ],
        )
    }
    m = dict(
        references=entries or [_ref(raw)],
        citation_spans=spans or [],
        footnote_refs=[{"raw": "1. Même source.", "page": 1}],
    )
    return a, m


def _twice(a, m):
    original = deepcopy(m)
    joined_works.apply(a, m, a.language)
    snapshot = deepcopy((m, a.changes, a.evidence))
    joined_works.apply(a, m, a.language)
    assert snapshot == (m, a.changes, a.evidence)
    assert original["footnote_refs"] == m["footnote_refs"]
    assert len(original["citation_spans"]) == len(m["citation_spans"])
    for before, after in zip(original["citation_spans"], m["citation_spans"]):
        assert len(before["linked_refs"]) == len(after["linked_refs"])
    return original


def test_split_only_on_printed_rows_and_move_one_link_to_each_child():
    a, m = _make(_FIRST, _NEXT, spans=[_cite("Barros", "2007"), _cite("Silva", "2010")])
    before = _twice(a, m)
    assert [r["raw"] for r in m["references"]] == [_FIRST, _NEXT]
    assert m["references"][0]["title"] == "Teoria da literatura"
    assert [s["linked_refs"][0]["index"] for s in m["citation_spans"]] == [0, 1]
    audit = a.evidence["joined_works"]
    assert audit["changes"][0]["before"] == before["references"][0]
    assert audit["links"][0]["before"] == before["citation_spans"][1]["linked_refs"][0]
    assert set(a.changes) == {"references", "citation_spans"}


def test_multiple_dates_in_one_line_or_an_edited_volume_are_not_a_break():
    for lines in (
        [_FIRST + " " + _NEXT],
        [
            "Pierre J. (2001). Les archives de la presse. In:",
            "Dupont M. (2004). Documents et textes. Paris: Lumière.",
        ],
        [
            "Lucien G. (1988). Transformations du territoire en France.",
            "Reprinted from Smith P. (2010). Journal of History, 11, 42-47.",
        ],
    ):
        a, m = _make(*lines)
        before = _twice(a, m)
        assert before == m and not a.changes


def test_skip_conflicting_destinations_instead_of_forcing_an_assignment():
    for name, year, second in (
        ("Barros", "2007", _NEXT.replace("Silva", "Barros").replace("2010", "2007")),
        ("Meyer", "2010", _NEXT),
        ("Silva", "2007", _NEXT),
    ):
        a, m = _make(_FIRST, second, spans=[_cite(name, year)])
        before = _twice(a, m)
        assert before == m and not a.changes


def test_unchanged_later_work_moves_with_its_original_link():
    a, m = _make(
        _FIRST,
        _NEXT,
        entries=[_ref(_FIRST + " " + _NEXT), _ref(_LAST, uid="three")],
        spans=[_cite("Meyer", "2016", 1, "three")],
    )
    _twice(a, m)
    assert m["citation_spans"][0]["linked_refs"] == [dict(index=2, uid="three", num=None)]
    assert m["references"][2]["raw"] == _LAST


def test_reuse_the_unique_nonadjacent_copy_of_a_printed_work():
    a, m = _make(
        _FIRST,
        _NEXT,
        entries=[_ref(_FIRST + " " + _NEXT), _ref(_LAST), _ref(_NEXT)],
        spans=[_cite("Silva", "2010")],
    )
    _twice(a, m)
    assert [r["raw"] for r in m["references"]] == [_FIRST, _LAST, _NEXT]
    assert m["citation_spans"][0]["linked_refs"][0]["index"] == 2
    assert a.evidence["joined_works"]["changes"][0]["pieces"][1]["reused_index"] == 2


def test_an_adjacent_duplicate_or_conflicting_uid_is_out_of_scope():
    a, m = _make(_FIRST, _NEXT, entries=[_ref(_FIRST + " " + _NEXT), _ref(_NEXT)])
    assert _twice(a, m) == m
    a, m = _make(_FIRST, _NEXT, spans=[_cite("Silva", "2010", uid="bad")])
    assert _twice(a, m) == m


def test_preserve_manual_rows_and_footnotes():
    for key in ("footnote", "manual", "protected", "incomplete", "flag"):
        a, m = _make(_FIRST, _NEXT)
        if key == "footnote":
            m["references"][0]["style"] = "footnote"
        elif key == "manual":
            m["references"][0]["manual"] = True
        elif key == "protected":
            a.protected = {"citation_spans"}
        elif key == "incomplete":
            a.incomplete_source = "missing"
        else:
            a.flags["references"] = "待核对"
        assert _twice(a, m) == m and not a.changes


def test_ocr_requires_two_newline_readings_in_one_matching_block():
    for count in (1, 2):
        a, m = _make(_FIRST, _NEXT)
        a.pages[0]["lines"] = []
        block = a._ocr[1]["unified"][0]
        block["main_text"] = _FIRST + "\n" + _NEXT
        block["readings"] = [dict(ch=str(k), text=block["main_text"]) for k in range(count)]
        _twice(a, m)
        assert len(m["references"]) == count
        if count == 2:
            assert a.evidence["joined_works"]["changes"][0]["pieces"][1]["reading"] == "ocr_consensus"


def test_cross_page_split_needs_physical_runs_on_both_leaves_and_updates_uid():
    for spanning in (False, True):
        a, m = _make(_FIRST, _NEXT, spans=[_cite("Silva", "2010")])
        a.pages.append({"lines": [a.pages[0]["lines"].pop()], "w": 600, "h": 780})
        a.count = 2
        a._ocr[1]["unified"][0]["cross_page"] = dict(spans=spanning, pages=[1, 2])
        a._ocr[2] = dict(w=600, h=780, unified=[dict(uid="next", main_text=_NEXT, box=[45, 87, 530, 98])])
        _twice(a, m)
        assert len(m["references"]) == 1 + int(spanning)
        if spanning:
            assert m["references"][1]["page"] == 2
            assert m["citation_spans"][0]["linked_refs"][0] == dict(index=1, uid="next", num=None)


def test_french_dash_imprint_and_author_year_route():
    left = "MORIN (J.). — Les arbres de la région alpine. — Lille : Éditions du Nord, 1984. — 114 p."
    right = "DUPUIS (E.), LECLERC (A.). — Les forêts de Lille entre 1900 et 1940. — Revue des bois, vol. 3, 1999, pp. 15-29."
    a, m = _make(left, right, lang="fr", spans=[_cite("Dupuis et al.", "1999")])
    _twice(a, m)
    entry = m["references"][1]
    assert entry["authors"] == ["DUPUIS (E.)", "LECLERC (A.)"]
    assert entry["year"] == "1999" and entry["source"] == "Revue des bois"
    assert entry["title"] == "Les forêts de Lille entre 1900 et 1940"
    assert m["citation_spans"][0]["linked_refs"][0]["index"] == 1


def test_russian_merged_hanging_continuation_requires_immediately_preceding_byline():
    first = "Смирнов М.А. (2008) Коммерческие банки. М.: Издательство Наука."
    second = "Павлов В. (2012) Технические услуги // Журнал экономики. № 12. С. 14–21."
    a, m = _make(first, second, lang="ru")
    row = "Петров М.М., Иванов А.Б.,"
    a.pages[0]["lines"][0][0] += 9
    a.pages[0]["lines"].insert(0, [45, 59, 490, 69, 10, 0, 0, row])
    _twice(a, m)
    assert m["references"][0]["raw"] == row + " " + first
    assert a.evidence["joined_works"]["changes"][0]["restored_line"] == row
    assert m["references"][1]["issue"] == "12"


def test_ordinal_must_be_consecutive_and_not_already_claimed():
    one = "[7] Hume J, Girard C. A study on coasts in the Atlantic. Coast Rep. 2016;24:124-9."
    for n, claimed, ok in ((8, False, True), (9, False, False), (8, True, False)):
        other = f"[{n}] Evans N, Bell C. Study in the 2012 survey. Journal A [Internet]. 2015 [cited 2020 Aug 22];18(4):e1456."
        entries = [_ref(one + " " + other, num=7, style="bracketed")]
        if claimed:
            entries.append(_ref(_LAST, num=8, style="bracketed"))
        a, m = _make(one, other, entries=entries)
        _twice(a, m)
        if ok:
            assert [r["num"] for r in m["references"]] == [7, 8]
            assert m["references"][1]["year"] == "2015"
            assert m["references"][1]["pages"] == "e1456"
        else:
            assert not a.changes


def test_repeat_author_mark_retained_and_link_disambiguated_by_year():
    second = "______. (2011). História das árvores. Lisboa: Editora Mineira."
    a, m = _make(_FIRST, second, spans=[_cite("Barros", "2011")])
    _twice(a, m)
    assert m["references"][1]["raw"] == second
    assert m["citation_spans"][0]["linked_refs"][0]["index"] == 1
