"""Recovered lists preserve the earlier evidence and use current page counts."""

from layoutx.ru.list_evidence import synchronize_lists, synchronize_supplements


def test_original_footnote_page_verdict_is_stored_separately():
    meta = {
        "footnote_refs": [{"num": str(n), "page": p} for n, p in enumerate([3, 3, 4], 1)],
        "footnote_ref_validation": {"entry_count": 0, "region_excluded_ref_pages": [3, 4, 5]},
    }
    audit = {"footnote_refs": [], "footnote_dups": []}
    history = {}
    synchronize_lists(meta, audit, {"footnote_refs": "pt_verified_column_notes"}, history)
    assert len(audit["footnote_refs"]) == 3
    assert meta["footnote_ref_validation"]["per_page"] == {"3": 2, "4": 1}
    assert meta["footnote_ref_validation"]["entry_count"] == 3
    assert meta["footnote_ref_validation"]["region_excluded_ref_pages"] == [5]
    assert history["footnote_refs"] == []
    assert history["footnote_ref_validation"] == {"entry_count": 0, "region_excluded_ref_pages": [3, 4, 5]}


def test_reference_note_evidence_is_not_a_numbered_bibliography():
    meta = {"references": [{"style": "footnote", "num": "3", "page": 7, "uid": "page7"}]}
    audit = {"references": [], "footnote_refs": [{"page": 1}], "ref_validation": {"entry_count": 0}}
    synchronize_supplements(meta, audit, {"references": "ru_printed_note_work"})
    assert audit["references"] == [{"page": 7, "uid": "page7", "num": "3", "basis": "ru_printed_note_work"}]
    assert audit["footnote_refs"] == [{"page": 1}]
    assert audit["ref_validation"] == {"entry_count": 1}
    assert audit["pre_ru"]["references"] == []
    assert audit["pre_ru"]["ref_validation"] == {"entry_count": 0}


def test_unaffected_list_is_untouched():
    audit = {"footnote_refs": [{"page": 2}]}
    synchronize_supplements({}, audit, {"title": "ru_printed_title"})
    assert audit == {"footnote_refs": [{"page": 2}]}
