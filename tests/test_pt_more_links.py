import tempfile
import unittest
from pathlib import Path

from copy import deepcopy
from types import SimpleNamespace


from layoutx.latin import pt_doi_footer, pt_more_links as pt

from layoutx.ru.source import Line


def _row(p, y, text, x=55, size=10):
    return Line(p, x, y, 430, y + size, size, 0, 0, text)


def _paper():
    bypage = {
        1: [
            _row(1, 90, "Da Silva e Santos (2010) relatam a experiência.1 Autoria.2"),
            _row(1, 118, "Outras análises (Pereira; Costa, 2012) confirmam os dados."),
            _row(1, 146, "Duarte e colaboradores (2017) incluem outra visão."),
            _row(1, 170, "A investigação tem dados de 1988 a 2012."),
        ],
        2: [_row(2, 111, "Referências", size=15)],
        3: [],
    }
    refs = []
    for i, name in enumerate(
        ["SILVA, F.; SANTOS, M.", "PEREIRA, J.; COSTA, A.", "DUARTE, C. et al."]
        + [
            name + ", R."
            for name in (
                "ABREU",
                "BRANDÃO",
                "CARNEIRO",
                "DIAS",
                "FONSECA",
                "GOMES",
                "LIMA",
                "MONTEIRO",
                "NEVES",
                "OLIVEIRA",
                "REIS",
                "SOUZA",
                "TAVARES",
            )
        ]
    ):
        p = 2 + i // 8
        y = 140 + i % 8 * 25
        date = [2010, 2012, 2017][i] if i < 3 else 1980 + i
        text = f"{name} Investigação sobre o tema {i}. Jornal de Estudos, v. 8, p. 82-91, {date}."
        bypage[p].append(_row(p, y, text))
        refs.append({"page": p, "uid": f"u{p}_{y}", "raw": text, "num": None, "style": "authoryear"})
    # One work has the beginning of the next one appended by OCR.
    refs[0]["raw"] += " " + refs[1]["raw"]
    refs[0]["year"] = "2012"
    bypage[3].extend(
        [
            _row(3, 420, "Notas", size=14),
            _row(3, 448, "1 Artigo baseado em tese de doutorado e sem financiamento.", size=9),
            _row(3, 480, "2 M. Silva: concepção do projeto. D. Costa: redação do artigo.", size=9),
        ]
    )
    blocks = {}
    for p, lines in bypage.items():
        entries = []
        for l in lines:
            text = l.text
            if p == 1:
                text = text.replace(".1", ".<sup>1</sup>").replace(".2", ".<sup>2</sup>")
            if p == 3 and l.y in (448, 480):
                text = "<sup>" + text[0] + "</sup>" + text[1:]
            entries.append(
                {
                    "uid": f"u{p}_{l.y}",
                    "main_text": text,
                    "type": "Text",
                    "box": [l.x, l.y, l.end, l.bottom],
                }
            )
        blocks[p] = {"unified": entries, "h": 690, "w": 490}

    def locate(ls):
        if not isinstance(ls, list):
            ls = [ls]
        l = ls[0]
        return {"page": l.page, "uid": f"u{l.page}_{l.y}", "box": [l.x, l.y, l.end, ls[-1].bottom]}

    def mention(text):
        return {
            "page": 1,
            "citation_text": text,
            "kind": "narrative",
            "raw": text,
            "offset": [0, len(text)],
            "linked_refs": [],
        }

    previous = mention("Santos (2010)")
    incorrect = mention("Costa, 2012")
    incorrect["linked_refs"] = [{"index": 0, "num": None, "uid": refs[0]["uid"]}]
    proof = {
        "new_count": len(refs),
        "rule": "pt_verified_reference_overlap",
        "unresolved": [{"page": 1, "text": previous["citation_text"], "citation": 0, "old_index": 2}],
    }
    flag = "第 1 页「Santos (2010)」等 1 处引文旧关联与原刊书目不符。已保留引文和旧关联记录，需核对出处。"
    a = SimpleNamespace(
        start=1,
        count=3,
        language="pt",
        flags={pt._CITE: flag},
        evidence={"reference_overlap": proof},
        changes={},
        absences={},
        pages=[blocks[p] for p in (1, 2, 3)],
        rows=bypage.get,
        ocr=blocks.get,
        location=locate,
    )
    m = {
        "authors": [{"name": "Maria Silva"}, {"name": "Daniel Costa"}],
        "references": refs,
        "citation_spans": [previous, incorrect],
        "footnote_refs": [],
    }
    return a, m


_CASES_TEST_UNVERIFIED_OR_PROTECTED_GRAPH_IS_UNCHANGED = ["manual", "linked", "foreign", "protected", "other_flag", "unseen_ref", "unseen_quote", "incomplete"]

_CASES_TEST_EXACT_DOI_IS_NOT_NOTE_TEN = ["footer", "unverified", "manual", "conflict", "body"]


class PtMoreLinksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_rebuild_complete_names_and_pure_endnotes(self):
        a, m = _paper()
        initial = deepcopy(m)
        pt.apply(a, m, "pt")
        r = m["references"]
        s = m["citation_spans"]
        assert [item["citation_text"] for item in s] == [
            "Silva e Santos (2010)",
            "(Pereira; Costa, 2012)",
            "Duarte e colaboradores (2017)",
        ]
        assert [t["linked_refs"][0]["index"] for t in s] == [0, 1, 2]
        assert r[0]["year"] == "2010" and "PEREIRA" not in r[0]["raw"]
        assert r[1]["authors"] == ["PEREIRA, J.", "COSTA, A."]
        assert len(r) == 16 and not a.flags
        proof = a.evidence["pt_more_links"]
        assert proof["reference_map"][0] == [0, 1]
        assert proof["prior_citations"] == initial["citation_spans"]
        assert len(m["footnote_refs"]) == 2
        assert [n["role"] for n in m["footnote_refs"]] == ["origin_and_disclosures", "author_contributions"]
        assert [n["call"]["marker"] for n in proof["end_credits"]["items"]] == ["1", "2"]
        assert all(c["raw"][slice(*c["offset"])] == c["citation_text"] for c in s)
        saved = deepcopy(m)
        pt.apply(a, m, "pt")
        assert m == saved

    def test_year_disagreement_preserves_the_printed_reference(self):
        a, m = _paper()
        a.rows(2)[1] = _row(2, 140, a.rows(2)[1].text.replace("2010", "2009"))
        m["references"][0]["raw"] = m["references"][0]["raw"].replace("2010", "2009")
        pt.apply(a, m, "pt")
        assert "年份不一致" in a.flags[pt._CITE] and "2009" in a.flags[pt._CITE]
        assert m["references"][0]["year"] == "2009"
        assert m["citation_spans"][0]["year"] == "2010" and not m["citation_spans"][0]["linked_refs"]

    def test_similar_author_is_a_candidate_only(self):
        a, m = _paper()
        a.rows(1)[0] = _row(1, 90, "Da Silvva e Santos (2010) relatam a experiência.1 Autoria.2")
        pt.apply(a, m, "pt")
        assert "作者写法不一致" in a.flags[pt._CITE]
        assert not m["citation_spans"][0]["linked_refs"]

    def test_unverified_or_protected_graph_is_unchanged(self):
        for _case_index, case in enumerate(_CASES_TEST_UNVERIFIED_OR_PROTECTED_GRAPH_IS_UNCHANGED):
            with self.subTest(case=case):
                a, m = _paper()
                if case == "manual":
                    m["references"][0]["manual"] = True
                if case == "linked":
                    m["citation_spans"][1]["linked_refs"][0]["uid"] = "wrong"
                if case == "protected":
                    a.protected = {"citation_spans"}
                if case == "other_flag":
                    a.flags[pt._CITE] += "其他原文疑点。"
                if case == "unseen_ref":
                    m["references"][4]["raw"] = "A work without any supporting source words."
                if case == "unseen_quote":
                    m["citation_spans"][1]["citation_text"] = "Sem prova, 1979"
                if case == "incomplete":
                    a.incomplete_source = True
                old = deepcopy(m), deepcopy(a.flags)
                pt.apply(a, m, "fr" if case == "foreign" else "pt")
                assert (m, a.flags) == old and not a.changes

    def test_footnote_is_not_an_inferred_call_or_reference(self):
        a, m = _paper()
        a.ocr(1)["unified"][0]["main_text"] = "No source superscript."
        pt.apply(a, m, "pt")
        assert len(m["footnote_refs"]) == 2
        assert all(n["call"] is None for n in a.evidence["pt_more_links"]["end_credits"]["items"])
        assert len(m["citation_spans"]) == 3

    def test_do_not_touch_manual_notes(self):
        a, m = _paper()
        m["footnote_refs"] = [{"manual": True, "raw": "Tem precedência."}]
        pt.apply(a, m, "pt")
        assert m["footnote_refs"] == [{"manual": True, "raw": "Tem precedência."}]

    def test_hanging_names_and_column_continuation(self):
        def line(y, text, indent=False, col=0):
            return pt._Line([_row(1, y, text, 50 + 210 * col + 16 * indent)], col)

        cols = [
            [line(91, "AMORIM, A.;"), line(104, "CASTRO, M."), line(117, "O título do estudo.", True)],
            [
                line(92, "Estudos, v. 1, p. 1-8, 2018.", True, 1),
                line(116, "Trabalho seguinte. Estudos, 2019.", True, 1),
                line(144, "CARNEIRO, R.;", False, 1),
                line(157, "SILVA, G.", False, 1),
                line(170, "Livro recente, 2020.", True, 1),
            ],
        ]
        works = pt._hanging(cols)
        assert len(works) == 3 and len(works[0].lines) == 2
        assert works[1].repeat == works[0].head and len(works[2].head) == 2

    def test_exact_doi_is_not_note_ten(self):
        for _case_index, case in enumerate(_CASES_TEST_EXACT_DOI_IS_NOT_NOTE_TEN):
            with self.subTest(case=case):
                a, m = _paper()
                tail = "2345/abcdef.100"
                text = "DOI 10." + tail
                a.rows(1).append(_row(1, 660, text))
                a.ocr(1)["unified"].append(
                    {
                        "uid": "u1_660",
                        "readings": [dict(ch="one", text=text), dict(ch="two", text=text)],
                        "main_text": text if case != "unverified" else "",
                        "type": "Page-footer" if case != "body" else "Text",
                        "box": [55, 660, 430, 670],
                    }
                )
                note = {"num": "10", "uid": "u1_660", "raw": tail, "page": 1, "manual": case == "manual"}
                if case == "conflict":
                    m["doi"] = "10.9890/mismatch"
                m["footnote_refs"] = [note]
                a.rows(3).pop()
                pt.apply(a, m, "pt")
                pt_doi_footer.apply(a, m, "pt")
                if case == "footer":
                    assert not m["footnote_refs"]
                    src = a.evidence["doi_footer"]
                    assert src["doi"] == "10." + tail and src["original"] == note
                else:
                    assert m["footnote_refs"] == [note]
