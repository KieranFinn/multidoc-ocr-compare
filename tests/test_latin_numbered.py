from types import SimpleNamespace

from layoutx.latin import library as lib
from layoutx.latin import numbered as ps


def record(n):
    return {
        "page": 2,
        "uid": str(n),
        "num": n,
        "style": "bracketed",
        "raw": f"[{n}] Aut. Ref. {n} (1901) 735.",
    }


def test_serial_order_required():
    assert ps._serial_gap([record(i) for i in [1, 2, 4, 5]]) == {3}
    assert not ps._serial_gap([record(i) for i in [1, 2, 3, 4]])
    assert not ps._serial_gap([record(i) for i in [2, 1, 4, 5]])
    assert not ps._serial_gap([record(i) for i in [1, 2, 4, 567]])
    assert not ps._serial_gap([{**record(1), "style": "footnote"}, record(2), record(4), record(5)])


def test_two_sources_and_exact_labels():
    t = "[4] AUTEUR L., Annales 23 (1862) 5."
    b = SimpleNamespace(original=t)
    data = {"members": {"x": [{"text": t}], "y": [{"text": t.replace("1862", "1863")}]}}
    assert not list(ps._variants(b, data))
    data["members"]["z"] = [{"text": t.replace("[4]", "[5]")}]
    assert not list(ps._variants(b, data))
    data["members"]["w"] = [{"text": t.replace("Annales", "*Annales*")}]
    assert list(ps._variants(b, data)) == [(4, t, ["w", "x"])]


def test_notes_are_not_automatically_bibliographic():
    assert not ps._listed("[5] Notamment la soirée organisée en 1980.")
    assert ps._listed("[6] Désir, L., Op. cit.")
    assert ps._listed("[7] Voir l'article de 1990 sur http://example.invalid/")


def test_added_link_and_protected_target():
    t = "[3] DURAND R., Journal de Physique 32 (1980) 22."
    b = lib.Block(SimpleNamespace(page=2), "Text", "3", t, t, 100)
    ocr = {"unified": [{"uid": "3", "members": {key: [{"text": t}] for key in ("a", "b")}}]}
    a = SimpleNamespace(
        ocr=lambda p: ocr,
        ocr_lines=lambda p: [],
        location=lambda lines: {"page": 2, "uid": None, "box": [0, 0, 100, 20]},
        evidence={},
        changes={},
        language="fr",
    )
    refs = [record(n) for n in [1, 2, 4, 5]]
    old = {
        "uid": "a",
        "page": 1,
        "citation_text": "[4]",
        "offset": [3, 6],
        "sentence": "cf [4].",
        "linked_refs": [{"index": 2, "num": 4, "uid": "4"}],
    }
    gap = {**old, "sentence": "cf [3].", "citation_text": "[3]", "linked_refs": []}
    marker = {**gap, "page": 2, "uid": "3", "sentence": t, "offset": [0, 3]}
    m = {"references": refs, "citation_spans": [old, gap, marker], "footnote_refs": []}
    ps.repair_series(a, m, [b], True)
    assert [e["num"] for e in m["references"]] == [1, 2, 3, 4, 5]
    assert len(m["citation_spans"]) == 2
    first, second = m["citation_spans"]
    assert first["linked_refs"] == [{"index": 3, "num": 4, "uid": "4"}]
    assert second["linked_refs"] == [{"index": 2, "num": 3, "uid": "3"}]
    assert first["offset"] == second["offset"] == [3, 6]
    ps.repair_series(a, m, [b], True)
    assert len(m["references"]) == 5
