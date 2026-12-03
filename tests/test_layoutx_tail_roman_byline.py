# -*- coding: utf-8 -*-
"""OD-05: tail-page printed English byline -> authors[].roman (post-processing only)."""

import copy
import os
import sys
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(PIPE, "layoutx"))

import extract  # noqa: E402

TITLE = "A Study of Glocal Culture and Local Bakeries in Korea"


def _unit(uid, text, box, kind="Text"):
    return {"uid": uid, "type": kind, "box": box, "main_text": text}


def _page(number, units, page=1, h=1000.0, w=1000.0):
    return {"page": page, "h": h, "w": w, "unified": units}


def _case(byline_text, abstract=True, title_text=TITLE):
    units = [
        _unit("u0_1", "한국어 제목", [100, 100, 900, 140], "Section-header"),
        _unit("u0_2", "신성환*", [600, 200, 800, 230]),
    ]
    tail = [
        _unit("u9_1", "Abstract", [100, 120, 240, 150], "Section-header"),
        _unit("u9_2", title_text, [200, 200, 900, 260], "Section-header"),
        _unit("u9_3", byline_text, [500, 300, 900, 350]),
    ]
    if abstract:
        tail.append(_unit("u9_4", "This study examines the cultural history of local bakeries "
                                 "and their changing social context in detail.",
                          [100, 380, 900, 600]))
    return [_page(1, units), _page(10, tail, page=10)]


def _author(name="신성환", roman=None, **kw):
    a = {"name": name, "markers": [], "affiliation": None, "role": None, "roman": roman,
         "uid": "u0_2", "box": [600, 200, 800, 230], "page": 1, "source": "layoutx_template",
         "evidence": {"line": "신성환*", "box": [600, 200, 800, 230],
                      "channel_votes": 2, "parser": "layoutx_template"},
         "confidence": 0.7}
    a.update(kw)
    return a


def _bind(ps, authors, title=None):
    return extract.bind_tail_roman_byline("doc", ps,
                                          {"value": title or TITLE, "page": 1}, authors)


class TailRomanBylineTest(unittest.TestCase):
    def test_single_comma_name_with_pipe_org(self):
        authors = [_author()]
        before = copy.deepcopy(authors)
        got = _bind(_case("Shin, Seong-Hwan | Chung-Ang University"), authors)
        self.assertEqual("Shin, Seong-Hwan", got[0]["roman"])
        ev = got[0]["evidence"]["tail_byline"]
        self.assertEqual(("u9_3", 10, [500, 300, 900, 350]),
                         (ev["uid"], ev["page"], ev["box"]))
        self.assertEqual("Shin, Seong-Hwan | Chung-Ang University", ev["line"])
        self.assertEqual("u9_2", ev["title_uid"])
        for key in before[0]:
            if key != "roman":
                self.assertEqual(before[0][key], got[0][key] if key != "evidence" else
                                 {k: v for k, v in got[0][key].items() if k != "tail_byline"})

    def test_single_plain_name_with_org_on_next_line(self):
        authors = [_author("유소함", affiliation="충남대학교")]
        got = _bind(_case("Liu XiaoHan\n(Chungnam National University)"), authors)
        self.assertEqual("Liu XiaoHan", got[0]["roman"])
        self.assertEqual("Liu XiaoHan", got[0]["evidence"]["tail_byline"]["line"].splitlines()[0])

    def test_multiple_dot_names_bind_in_order(self):
        authors = [_author("김지연"), _author("이자영", markers=["*", "*"])]
        got = _bind(_case("Jiyeon Kim·Jayoung Lee (Hanyang Cyber University)"), authors)
        self.assertEqual(["Jiyeon Kim", "Jayoung Lee"], [a["roman"] for a in got])
        self.assertEqual("u9_3", got[1]["evidence"]["tail_byline"]["uid"])

    def test_name_and_org_comma_separated_same_segment(self):
        got = _bind(_case("Jiyeon Kim, Hanyang Cyber University"), [_author()])
        self.assertEqual("Jiyeon Kim", got[0]["roman"])

    def test_existing_roman_is_not_overwritten(self):
        authors = [_author(roman="SHIN SEONGHWAN")]
        got = _bind(_case("Shin, Seong-Hwan | Chung-Ang University"), authors)
        self.assertEqual("SHIN SEONGHWAN", got[0]["roman"])
        self.assertNotIn("tail_byline", got[0]["evidence"])

    def test_count_mismatch_abstains(self):
        authors = [_author("김지연"), _author("이자영")]
        got = _bind(_case("Jiyeon Kim (Hanyang Cyber University)"), authors)
        self.assertEqual([None, None], [a["roman"] for a in got])

    def test_same_surname_abstains(self):
        authors = [_author("김지연"), _author("김자영")]
        got = _bind(_case("Jiyeon Kim·Jayoung Kim (Hanyang Cyber University)"), authors)
        self.assertEqual([None, None], [a["roman"] for a in got])

    def test_identical_names_abstain(self):
        authors = [_author("김지연"), _author("이자영")]
        got = _bind(_case("Jiyeon Kim·Jiyeon Kim (Hanyang Cyber University)"), authors)
        self.assertEqual([None, None], [a["roman"] for a in got])

    def test_english_name_in_title_and_citation_not_bound(self):
        authors = [_author()]
        title = "Jiyeon Kim and Jayoung Lee: A Study of Counseling"
        ps = _case("Kim, J. (2020) A Study of Counseling", title_text=title)
        self.assertEqual(None, _bind(ps, authors, title=title)[0]["roman"])

    def test_byline_after_abstract_not_bound(self):
        ps = _case("Shin, Seong-Hwan | Chung-Ang University", abstract=False)
        ps[1]["unified"].insert(2, _unit("u9_a", "This study examines a long cultural history "
                                                "of bakeries and their local context in depth.",
                                         [100, 280, 900, 500]))
        self.assertEqual(None, _bind(ps, [_author()])[0]["roman"])

    def test_unmatched_english_title_not_bound(self):
        ps = _case("Shin, Seong-Hwan | Chung-Ang University",
                   title_text="A Completely Different English Title")
        self.assertEqual(None, _bind(ps, [_author()])[0]["roman"])

    def test_tail_roman_names_rejects_prose_and_org(self):
        self.assertEqual([], extract.tail_roman_names("University of Seoul"))
        self.assertEqual([], extract.tail_roman_names("This study analyzes the data."))
        self.assertEqual([], extract.tail_roman_names("Shin, Seong-Hwan, 2020, A Study"))
        self.assertEqual(["Liu XiaoHan"], extract.tail_roman_names("Liu XiaoHan (Chungnam National University)"))


if __name__ == "__main__":
    unittest.main()
