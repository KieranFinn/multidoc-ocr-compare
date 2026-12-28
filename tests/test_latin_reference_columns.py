from types import SimpleNamespace

from layoutx.latin import library as lib
from layoutx.latin import reference_columns as pc


def doc():
    data = {"w": 1000, "h": 1500, "unified": []}

    def block(t, box):
        uid = str(len(data["unified"]))
        data["unified"].append(
            {"uid": uid, "box": box, "members": {c: [{"box": box, "text": t}] for c in ("x", "y")}}
        )
        line = SimpleNamespace(page=1, block=-len(data["unified"]))
        return lib.Block(line, "Text", uid, t, t, 1000)

    head = block("Bibliographie", [412, 201, 592, 230])
    blocks = [
        block("[1] AUTEUR, A., Revue 12 (1999) 201.", [80, 250, 477, 278]),
        block("[2] DURAND, A., Imprimé 16 (1931) 22.", [80, 281, 477, 308]),
        block("[3] BONNET, A., BLANC, B.,", [80, 310, 471, 341]),
        block("NOIR, C., Sciences 15 (1994) 82.", [635, 250, 890, 280]),
        block("[4] LAC, C., Science 20 (1977) 18.", [572, 281, 890, 311]),
        block("[5] GRAS, M., Science 10 (1941) 28.", [572, 315, 890, 353]),
    ]
    a = SimpleNamespace(
        language="fr",
        ocr=lambda p: data,
        location=lambda lines: {"page": 1, "uid": "x", "box": []},
        evidence={},
        changes={},
    )
    refs = [
        {
            "num": pc._num(b.text),
            "raw": b.text,
            "page": 1,
            "box": pc._box(a, b),
            "uid": b.uid,
            "style": "bracketed",
        }
        for b in blocks
        if b is not blocks[2]
    ]
    span = {
        "page": 1,
        "uid": "body",
        "sentence": "Cf [3].",
        "offset": [3, 6],
        "citation_text": "[3]",
        "linked_refs": [],
    }
    meta = {"references": refs, "citation_spans": [span], "footnote_refs": []}
    return a, meta, blocks, head


def test_printed_anchors_and_offsets():
    a, m, blocks, head = doc()
    pc.repair_columns(a, m, blocks, head)
    assert [r["num"] for r in m["references"]] == [1, 2, 3, 4, 5]
    ref = m["references"][2]
    assert ref["raw"] == blocks[2].text + " " + blocks[3].text
    assert ref["authors"] == ["BONNET A", "BLANC B", "NOIR C"]
    assert m["citation_spans"][0]["linked_refs"] == [{"index": 2, "num": 3, "uid": blocks[2].uid}]
    assert m["citation_spans"][0]["offset"] == [3, 6]
    assert a.evidence["printed_column_continuations"]["continuation"]["uid"] == blocks[3].uid
    pc.repair_columns(a, m, blocks, head)
    assert len(m["references"]) == 5


def test_tail_without_second_reading_is_held():
    a, m, blocks, head = doc()
    a.ocr(1)["unified"][3 + 1]["members"].pop("x")
    pc.repair_columns(a, m, blocks, head)
    assert not a.changes


def test_wrong_neighbour_or_layout_is_held():
    a, m, blocks, head = doc()
    a.ocr(1)["unified"][4]["box"][0] = 575
    pc.repair_columns(a, m, blocks, head)
    assert not a.changes


def test_cannot_drop_a_linked_orphan():
    a, m, blocks, head = doc()
    m["citation_spans"][0]["linked_refs"] = [{"index": 2, "num": None, "uid": blocks[3].uid}]
    pc.repair_columns(a, m, blocks, head)
    assert not a.changes


def test_distinct_works_share_one_printed_label():
    e = {"raw": "[5] a) L. Gris, Ed., 1991. b) B. Rosa, Ed., 1994.", "year": "1994", "authors": ["L. Gris"]}
    assert pc._fields(e) == "multiple_works"
    assert not e["authors"] and not e["year"] and "1991" in e["raw"] and "1994" in e["raw"]


def test_cross_page_patent_title_restored_only_if_both_physical_pages_agree():
    from layoutx.ru.source import Article

    lead = "[8] BRUN, J., Dispositif de mesure précise des contraintes extérieures de pression, brevet d'invention français,"
    end = "No. 88 123 23, déposé le 14 mars 1988, extension à l'étranger (Belgique, Canada, DE, NL)."
    rows = [[30, 705, 520, 715, 10, 0, 1, lead], [32, 65, 500, 75, 10, 0, 2, end]]
    a = Article({"sha256": "d" * 64, "pages": [{"w": 550, "h": 800, "lines": [r]} for r in rows]}, ".")
    parts = [{"box": r[:4], "text": r[-1]} for r in rows]
    b = {
        "box": [30, 65, 520, 715],
        "main_text": lead + " " + end,
        "uid": "cross",
        "members": {"x": parts, "y": parts},
    }
    a._ocr = {1: {"w": 550, "h": 800, "unified": [b]}, 2: {"w": 550, "h": 800, "unified": []}}
    first = next(lib.blocks(a, 1))
    record = {
        "uid": None,
        "num": 8,
        "page": 1,
        "style": "bracketed",
        "raw": b["main_text"].replace("des contraintes extérieures ", ""),
    }
    repaired, proof = pc._patent(a, record, first)
    assert repaired["title"] == "Dispositif de mesure précise des contraintes extérieures de pression"
    assert repaired["authors"] == ["BRUN J"] and repaired["page_end"] == 2
    assert proof["sources"] == ["pdf", "x", "y"]
    del b["members"]["x"]
    assert pc._patent(a, record, first) is None
