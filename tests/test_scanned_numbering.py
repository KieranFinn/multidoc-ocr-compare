import tempfile
import unittest
from pathlib import Path

from copy import deepcopy
from types import SimpleNamespace


try:
    import scanned_numbering as sn
except ImportError:
    from layoutx.latin import scanned_numbering as sn


def _part(text, y=200):
    return {"text": text, "box": [60, y, 570, y + 14]}


def _block(kind, uid, text, y=200):
    item = _part(text, y)
    return {
        "uid": uid,
        "type": kind,
        "members": {"dots": [item], "paddle": [deepcopy(item)]},
        "main_text": text,
        "box": item["box"],
    }


def _page(rows):
    return {"w": 640, "h": 820, "unified": rows}


def _paper(pages):
    return SimpleNamespace(
        count=len(pages),
        start=1,
        pages=pages,
        ocr=lambda p: pages[p - 1],
        location=lambda rows: {"page": rows[0].page, "uid": "", "box": []},
        language="fr",
        flags={},
        changes={},
        evidence={},
    )


def _example():
    pages = []
    old = []
    for p in range(1, 5):
        nums = range(10 * p - 9, 10 * p + 1)
        body = " ".join(f"sources et commentaires<sup>{n}</sup>." for n in nums)
        rows = [_block("Text", f"paragraph_{p}", body, 40)]
        for n in nums:
            loc = f"z{p}_{n}"
            text = (
                "L. Robert, *La construction*, Paris, 1978."
                if n == 11
                else f"Remarque complémentaire au texte, entrée {n}."
            )
            rows.append(_block("Footnote", loc, f"<sup>{n}</sup> {text}", 170 + 25 * (n % 10 or 10)))
            if n == 24:
                old[-1]["raw"] += f" <sup>2</sup><sup>4</sup> {text}"
                continue
            wrong = n % 10 if n in (11, 12, 15, 17, 23, 25) else n
            old.append({"uid": loc, "page": p, "num": str(wrong), "raw": text})
        pages.append(_page(rows))
    ref = dict(old[-1], style="footnote")
    span = {
        "page": 2,
        "uid": "other",
        "kind": "narrative",
        "linked_refs": [{"index": 0, "uid": ref["uid"], "num": ref["num"]}],
    }
    return _paper(pages), {"footnote_refs": old, "references": [ref], "citation_spans": [span]}


_CASES_TEST_NEVER_RENUMBER_A_PARTIAL_OR_PROTECTED_RUN = ["manual", "protected", "missing", "wrong", "badge", "linked", "broken", "language", "unverified"]

_CASES_TEST_CROSS_PAGE_BODY_NEVER_ATTACHED_TO_A_NOTE = [
        (
            "Les livres de *l'ancienne*",
            "*bibliothèque* (Paris).",
            "Les livres de l'ancienne bibliothèque (Paris).",
        ),
        ("une approche histo-", "rique du sujet.", "une approche historique du sujet."),
    ]


class ScannedNumberingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_physical_note_order_and_both_link_maps(self):
        a, m = _example()
        old = deepcopy(m)
        sn.apply(a, m, "fr")
        notes = m["footnote_refs"]
        assert [r["num"] for r in notes] == list(map(str, range(1, 41)))
        assert "<sup>" not in notes[22]["raw"] and notes[23]["raw"].endswith("24.")
        assert [r["num"] for r in m["references"]] == ["11", "40"]
        assert m["references"][0]["title"] == "La construction"
        assert m["references"][0]["authors"] == ["L. Robert"]
        assert m["citation_spans"][0]["linked_refs"] == [{"index": 1, "num": "40", "uid": "z4_40"}]
        assert a.evidence["scanned_numbering"]["old"] == old
        for i, span in enumerate(m["citation_spans"][1:]):
            n = notes[i]
            assert span["linked_notes"] == [{"index": i, "num": n["num"], "uid": n["uid"]}]
            assert span["raw"][slice(*span["offset"])] == n["num"]
            assert not span["linked_refs"]
        latest = deepcopy(m)
        sn.apply(a, m, "fr")
        assert m == latest and not a.flags

    def test_never_renumber_a_partial_or_protected_run(self):
        for _case_index, case in enumerate(_CASES_TEST_NEVER_RENUMBER_A_PARTIAL_OR_PROTECTED_RUN):
            with self.subTest(case=case):
                a, m = _example()
                if case == "manual":
                    m["references"][0]["manual"] = True
                if case == "protected":
                    a.protected = {"footnote_refs"}
                if case == "missing":
                    a.ocr(2)["unified"].pop(4)
                if case == "wrong":
                    m["footnote_refs"][7]["raw"] = "Texte étranger aux autres pages."
                if case == "badge":
                    a.ocr(1)["unified"][0]["members"]["dots"][0]["text"] += " doublon<sup>3</sup>"
                if case == "linked":
                    m["citation_spans"][0]["linked_notes"] = [{"index": 0, "num": "1", "uid": "z1_1"}]
                if case == "broken":
                    m["citation_spans"][0]["linked_refs"][0]["uid"] = "foreign"
                if case == "unverified":
                    a.ocr(1)["unified"][0]["members"].pop("paddle")
                    a.ocr(1)["unified"][6]["members"].pop("paddle")
                old = deepcopy(m)
                sn.apply(a, m, "pt" if case == "language" else "fr")
                assert old == m and not a.changes and not a.evidence
                assert bool(a.flags) == (case in {"missing", "wrong", "badge", "unverified"})

    def test_cross_page_body_never_attached_to_a_note(self):
        for _case_index, (fragment, continuation, expected) in enumerate(_CASES_TEST_CROSS_PAGE_BODY_NEVER_ATTACHED_TO_A_NOTE):
            with self.subTest(fragment=fragment, continuation=continuation, expected=expected):
                a, m = _example()
                block = a.ocr(1)["unified"][-1]
                block.update(cross_page={"spans": True, "role": "tail"}, main_text=fragment + " A new paragraph.")
                for v in block["members"].values():
                    v[0]["text"] = "<sup>10</sup> " + fragment
                    v.append(_part("A new paragraph."))
                m["footnote_refs"][9]["raw"] = fragment + " A new paragraph."
                a.ocr(2)["unified"].insert(1, _block("Footnote", "u_two", continuation, 153))
                sn.apply(a, m, "fr")
                r = m["footnote_refs"][9]
                assert (r["page"], r["page_end"], r["raw"]) == (1, 2, expected)
                assert a.evidence["scanned_numbering"]["locations"][9]["sources"][-1]["uid"] == "u_two"

    def test_reprinting_needs_an_explicit_edition_notice(self):
        a, m = _example()
        page = a.ocr(2)["unified"]
        page[0]["members"]["dots"][0]["text"] += " autre renvoi<sup>10</sup>."
        duplicate = deepcopy(a.ocr(1)["unified"][-1])
        duplicate["uid"] = "repeat"
        for vs in duplicate["members"].values():
            vs[0]["box"] = [60, 155, 570, 169]
        page.insert(1, duplicate)
        old = deepcopy(m)
        sn.apply(a, m, "fr")
        assert m == old and a.flags
        a = _paper(
            a.pages
            + [
                _page(
                    [
                        _block("Section-header", "title", "## ERRATA CORRIGE"),
                        _block("Text", "notice", "supprimer la phrase qui suit la note 10 (imprimée deux fois)"),
                    ]
                )
            ]
        )
        sn.apply(a, m, "fr")
        assert len(m["footnote_refs"]) == 40
        assert a.evidence["scanned_numbering"]["locations"][9]["sources"][1]["erratum"]["uid"] == "notice"

    def test_corrigendum_must_match_folio_and_following_note(self):
        a, m = _example()
        a.ocr(3)["unified"].pop(1)
        a.ocr(3)["unified"].insert(0, _block("Page-number", "folio", "53", 1))
        s = a.ocr(3)["unified"][1]
        fragment = "pierre polie, Études, 4 (1970)."
        for vs in s["members"].values():
            vs.append(_part(fragment, 160))
        m["footnote_refs"].pop(20)
        m["citation_spans"].append(
            {"uid": s["uid"], "page": 3, "citation_text": "4 (1970)", "sentence": fragment}
        )
        supplied = [
            _block("Section-header", "title", "# ERRATA CORRIGE"),
            _block("Text", "call", "phrase rétablie<sup>21</sup>."),
            _block("Section-header", "head", "## p. 53, nota/note 21:"),
            _block("Text", "reason", "le début de la note manque, on restituera:"),
            _block("Text", "text", '"<sup>21</sup> Une œuvre en"'),
        ]
        good = _paper(a.pages + [_page(supplied)])
        bad = _paper(deepcopy(good.pages))
        bad.ocr(3)["unified"][0]["main_text"] = "63"
        old = deepcopy(m)
        sn.apply(bad, m, "fr")
        assert m == old and bad.flags
        sn.apply(good, m, "fr")
        note = m["footnote_refs"][20]
        assert note["raw"] == "Une œuvre en " + fragment and note["page"] == 3
        assert note["box"] == [60, 160, 570, 174]
        assert m["citation_spans"][21]["page"] == 5
        assert good.evidence["scanned_numbering"]["nonbody_spans"] == old["citation_spans"][1:]

    def test_one_date_or_an_italic_phrase_are_not_sufficient(self):
        assert not sn._work(SimpleNamespace(body="Cette nouvelle *méthode de fouille* apparaît en 1996."))
        assert not sn._imprint("G. Martin, *Ancien titre*, Paris, 1990 ; *Titre plus récent*, Bordeaux, 1997.")
        assert not sn._imprint("E. Dupont, *op. cit.*, Paris, 1987.")
        assert not sn._imprint("L. Henry, *Un volume ancien*, Paris, 1776-1779.")

    def test_unresolved_glyph_keeps_the_note_and_both_review_flags(self):
        a, m = _example()
        a.flags["references"] = "警告。"
        block = a.ocr(4)["unified"][-1]
        for vs in block["members"].values():
            vs[0]["text"] += " š⟦."
        sn.apply(a, m, "fr")
        assert "š⟦" in m["footnote_refs"][-1]["raw"] and "š⟦" in m["references"][-1]["raw"]
        assert "第 40 注" in a.flags["citations_or_footnotes"]
        assert a.flags["references"].startswith("警告。第 4 页第 40 注")
