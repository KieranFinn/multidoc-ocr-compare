"""Tests for source agreement and provenance constraints."""

from types import SimpleNamespace

from layoutx.latin import glyphs as g

text = "longue séquence � avec des lettres"
fixed = text.replace("�", "à")


def test_letter_needs_native_and_ocr_agreement():
    assert g._characters(text, {"pdf": fixed, "ocr": fixed})[0] == fixed
    assert not g._characters(text, {"a": fixed, "ocr": fixed})
    assert not g._characters(text, {"pdf": fixed, "ocr": fixed.replace("à", "è")})


def test_different_length_gap():
    before = "Dans le texte, ROBERT�ituait ce séisme en 139 après"
    after = before.replace("�", " s")
    assert g._phrase(before, {"a": after, "b": after})[0] == after
    assert not g._phrase(before, {"a": after})
    assert not g._phrase(before, {"a": after, "b": after.replace("situait", "lituaît")})


def test_shift_only_with_unambiguous_anchor():
    before = "abc�def [63] texte"
    after = before.replace("�", " α")
    item = {
        "raw": before,
        "sentence": before,
        "citation_text": "[63]",
        "offset": [8, 12],
        "linked_refs": [61],
        "page": 4,
        "uid": "id",
    }
    repaired = g._replace(item, "citation_spans", (after, "test", []))
    assert repaired["offset"] == [9, 13] and repaired["linked_refs"] == [61]
    assert item["offset"] == [8, 12]
    assert not g._replace(item, "citation_spans", (after.replace("63", "62"), "test", []))
    assert not g._replace({**item, "offset": [7, 11]}, "citation_spans", (after, "test", []))


def test_unresolved_no_edits():
    a = SimpleNamespace(evidence={}, changes={}, flags={}, ocr=lambda page: {"unified": []})
    meta = {"references": [{"raw": text, "page": 3, "uid": "u"}]}
    report = g.apply(a, meta)
    assert len(report["unresolved"]) == 1 and not report["recovered"]
    assert "第 3 页" in a.flags["references"]
    assert not a.changes and meta["references"][0]["raw"] == text


def test_baseline():
    line = {
        "spans": [
            {"text": "𝑎", "origin": [1, 100], "size": 12},
            {"text": "2", "origin": [8, 95], "size": 7},
            {"text": "x", "origin": [15, 105], "size": 7},
        ]
    }
    assert g._spans(line) == "𝑎<sup>2</sup><sub>x</sub>"
