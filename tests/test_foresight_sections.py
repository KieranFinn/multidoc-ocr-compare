"""Boundary, ordering and reference graph controls for a hanging bibliography."""

import tempfile
import unittest
from pathlib import Path

from copy import deepcopy


from layoutx.ru import foresight_sections as fs
from layoutx.ru.source import Article

BODY = "Полученные результаты подтверждают гипотезу исследования (Wilson, 2020)."
A = "Martin J. (2017) A history of science and its development. Paris: University Press."
B = "van der Linden A. (2019) Research in a different setting. Amsterdam: Academic Press."
C = "Wilson M. (2020) Citation analysis in a journal. London: Green Books."
D = "Zhao T. (2016) Developing new policies for a changing world. Beijing: Press."


def fixture(second=B):
    lines = [
        (BODY, 55, 11),
        ("Библиография", 141, 13),
        (A, 169, 9),
        (second, 181, 9),
        (C, 193, 9),
        (D, 205, 9),
    ]
    data = [[37, y, 275 if j == 0 else 510, y + sz, sz, 0, j, t] for j, (t, y, sz) in enumerate(lines)]
    a = Article(dict(sha256="fixture", pages=[dict(w=581.1, h=821.0, lines=data)]), ".")
    a.profile = "foresight"
    a.language = "ru"
    b = []
    for j, row in enumerate(data):
        txt = row[-1]
        b.append(
            dict(
                uid=f"s{j}",
                box=row[:4],
                main_text=txt,
                type="Text" if j != 1 else "Section-header",
                readings=[dict(ch=c, text=txt) for c in ("a", "b")],
            )
        )
    a._ocr[1] = dict(w=581.1, h=821.0, unified=b)

    def ref(i, raw):
        return dict(
            page=1,
            uid=f"s{i}",
            num=None,
            style="authoryear",
            raw=raw,
            confidence=dict(source="layoutx_region", level="mid"),
        )

    def span(q, i, uid, year):
        return dict(
            page=1,
            uid="text",
            citation_text=q,
            year=year,
            linked_refs=[dict(index=i, uid=uid, num=None)],
            confidence="partial",
        )

    m = dict(
        references=[ref(0, BODY), ref(4, C), ref(2, A + " " + second), ref(5, D)],
        citation_spans=[
            span("(Wilson, 2020)", 0, "s0", "2020"),
            span("[van der Linden, 2019]", 2, "s2", "2019"),
        ],
    )
    return a, m


_CASES_TEST_UNSUPPORTED_EDITS_ARE_REJECTED = [
        "missing_header",
        "manual",
        "incomplete",
        "wrong_language",
        "bad_link",
        "existing_notes",
        "other_layout",
    ]


class ForesightSectionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_hanging_entries_and_non_work_retarget_preserve_all_body_spans(self):
        a, m = fixture()
        old = deepcopy(m)
        fs.apply(a, m, "ru")
        assert [x["raw"] for x in m["references"]] == [A, B, C, D]
        assert [q["linked_refs"][0]["index"] for q in m["citation_spans"]] == [2, 1]
        assert [q["linked_refs"][0]["uid"] for q in m["citation_spans"]] == ["s4", "s3"]
        proof = a.evidence["foresight_sections"]
        assert proof["old_to_new"] == [[], [2], [0, 1], [3]]
        assert proof["archived"]["0"] == old["references"][0]
        assert proof["old_citations"]["1"] == old["citation_spans"][1]
        assert not a.flags
        end = deepcopy(m)
        fs.apply(a, m, "ru")
        assert m == end

    def test_unsupported_edits_are_rejected(self):
        for _case_index, condition in enumerate(_CASES_TEST_UNSUPPORTED_EDITS_ARE_REJECTED):
            with self.subTest(condition=condition):
                a, m = fixture()
                if condition == "missing_header":
                    a._ocr[1]["unified"][1]["main_text"] = "Conclusion"
                if condition == "manual":
                    m["references"][1]["manual"] = True
                if condition == "incomplete":
                    a.incomplete_source = True
                if condition == "bad_link":
                    m["citation_spans"][1]["linked_refs"][0]["uid"] = "unknown"
                if condition == "existing_notes":
                    m["citation_spans"][0]["linked_notes"] = [dict(index=0)]
                if condition == "other_layout":
                    a.profile = "school"
                old = deepcopy(m)
                fs.apply(a, m, "pt" if condition == "wrong_language" else "ru")
                assert m == old and not a.changes and not a.flags

    def test_a_three_digit_year_stays_blank_and_the_raw_value_survives(self):
        a, m = fixture(B.replace("(2019)", "(201)"))
        fs.apply(a, m, "ru")
        ref = m["references"][1]
        assert "(201)" in ref["raw"] and ref["year"] is None
        assert "三位数" in a.flags["references"] and "合并条目" in a.flags[fs._NOTE]
        assert not m["citation_spans"][1]["linked_refs"]

    def test_single_reading_cannot_split_even_if_a_native_indent_is_present(self):
        a, m = fixture()
        a._ocr[1]["unified"][3]["readings"].pop()
        fs.apply(a, m, "ru")
        assert m["references"][1]["raw"] == A + " " + B
        assert not a.evidence["foresight_sections"]["printed_order"]

    def test_an_unmatched_paragraph_is_not_silently_promoted_to_a_work(self):
        a, m = fixture()
        m["references"][2]["raw"] = A
        m["citation_spans"][1]["linked_refs"] = []
        fs.apply(a, m, "ru")
        assert [x["raw"] for x in m["references"]] == [A, B, C, D]
        assert m["citation_spans"][1]["linked_refs"][0]["index"] == 1
        assert a.evidence["foresight_sections"]["changes"][0]["action"] == "restored"
