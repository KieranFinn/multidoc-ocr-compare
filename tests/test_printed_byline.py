"""Offline regression tests for independent byline verification and prompt selection."""
import json
from copy import deepcopy
from unittest import TestCase

from localblocks.fieldgate import byline, printed, review
from localblocks.fieldgate.publish import publish, restore_base
from tests.test_fieldgate import answer, fixture, proof


def make_page(*readings, scan=False):
    page = dict(page=1, width=100, height=100, rows=[], blocks=[])
    for i, text in enumerate(readings):
        rect = [20, 26 + i * 2.4, 80, 28 + i * 2.4]
        readings = text if isinstance(text, list) else [text] * 3
        if not scan:
            page["rows"].append(dict(id=f"line-{i}", text=readings[0], core=rect, box=rect, pt=11))
        page["blocks"].append(dict(text=readings[0], uid=f"u0_{i}", kind="Text", box=rect,
                                   votes=list(zip(("mineru", "dots", "paddle"), readings))))
    return {"pages": {"1": page}}


def paper(*names):
    return dict(title={"value": "실험 논문", "box": [10, 16, 90, 23], "page": 1},
                authors=[dict(name=s, roman=None, affiliation=None) for s in names])


def rendered(meta):
    return [a["name"] for a in meta["authors"]]


class PrintedListTests(TestCase):
    def test_second_name_alone_is_not_complete(self):
        m = paper("이승조")
        d = make_page("악바로브 아자맛**⋅이승조***")
        for tasks in ({}, {"AUTHOR": [1]}):
            z = fixture(m, tasks, [["악바로브 아자맛**⋅이승조***"]])
            z.printed = d
            if tasks:
                self.assertNotIn("line-0", z.payload())
            def send(payload):
                return json.dumps(dict(ticket=z.digest, answers=dict(AUTHOR=answer(action="keep")))), dict(status="received")
            new, log = publish(m, z, z.decide(True, send))
            self.assertEqual(log["changed"], [])
            self.assertEqual(log["log"]["AUTHOR"]["status"], "keep" if tasks else "not_triggered")
            self.assertEqual(log["printed_byline"]["changed"], ["AUTHOR"])
            self.assertEqual(rendered(new), ["악바로브 아자맛", "이승조"])
            self.assertEqual(restore_base(new, log), m)
            self.assertEqual(byline.reconcile(new, d), (new, None))
            tamper = deepcopy(new)
            tamper["authors"][0]["name"] = "edited"
            with self.assertRaises(ValueError):
                restore_base(tamper, log)

    def test_ocr_support_is_local_to_the_printed_row(self):
        m = paper("이승조")
        d = make_page("악바로브 아자맛**⋅이승조***")
        d["pages"]["1"]["blocks"][0]["box"] = [12, 80, 50, 87]
        self.assertEqual(byline.reconcile(m, d), (m, None))
        d = make_page("홍길동⋅남서윤")
        d["pages"]["1"]["blocks"][0]["votes"] = [("dots", "홍길동")]
        m = paper("홍길동")
        self.assertEqual(byline.reconcile(m, d), (m, None))

    def test_never_drop_unexplained_people_or_add_duplicate_names(self):
        d = make_page("김유미*·김언경**")
        for m in [paper("김유미", "김언경", "조아영"), paper("김유미", "이명훈")]:
            self.assertEqual(byline.reconcile(m, d), (m, None))
        m = paper("김유미")
        self.assertEqual(byline.reconcile(m, make_page("김유미*·김유미**")), (m, None))
        self.assertEqual(byline.reconcile(m, make_page("김유미*·주저자")), (m, None))

    def test_marked_affiliations_match_distinct_people(self):
        d = make_page("홍길동**⋅서지수***", "** 제1저자, 한국대학교 언어학과 박사",
                      "*** 교신저자, 한국대학교 언어학부 교수")
        m = paper("서지수")
        m["authors"][0].update(roman="Jisu Seo", role="교신저자")
        new, rec = byline.reconcile(m, d)
        self.assertEqual([q["affiliation"] for q in new["authors"]], ["한국대학교 언어학과", "한국대학교 언어학부"])
        self.assertEqual([q["roman"] for q in new["authors"]], [None, "Jisu Seo"])
        self.assertEqual(byline.undo(new, rec), m)

    def test_split_rows_mixed_scripts_and_no_first_author_anchor(self):
        examples = [
            (["박 경 주ㆍ김 연 주ㆍ이   슬ㆍ", "이 현 주ㆍ최 영 란ㆍ강 진 경**"], "김연주",
             ["박경주", "김연주", "이슬", "이현주", "최영란", "강진경"]),
            (["김선혜**, Dounia Kourdi***"], "김선혜", ["김선혜", "Dounia Kourdi"]),
            (["김형미 (Kim, Hyung Mee)**", "강예은 (Kang, Ye Eun), 박나윤 (Park, Na Yun),",
              "오지은 (Oh, Ji Eun), 이유진 (Lee, Yu Jin)***"], "김형미",
             ["김형미", "강예은", "박나윤", "오지은", "이유진"]),
            (["장니나", "(부산외국어대학교)"], "장니나", ["장니나"]),
            (["유  재  성        손  영  우†"], "손영우", ["유재성", "손영우"]),
            (["정태일** 충북대학교", "연정례*** 증평군의회"], "정태일", ["정태일", "연정례"]),
            (["김하윤1)·유민태2)·박태원3)"], "박태원3)", ["김하윤", "유민태", "박태원"]),
        ]
        for lines, before, names in examples:
            with self.subTest(lines=lines):
                new, _ = byline.reconcile(paper(before), make_page(*lines))
                self.assertEqual(rendered(new), names)

    def test_scan_needs_independent_support_and_an_observed_reading(self):
        m = paper("김건")
        line = "김건(Geon Kim) | (제1저자) 전북대학교\n김현태(Hyun-Tae Kim) | (교신저자) 전북대학교"
        new, _ = byline.reconcile(m, make_page(line, scan=True))
        self.assertEqual(rendered(new), ["김건", "김현태"])
        self.assertEqual(byline.reconcile(m, make_page([line], scan=True)), (m, None))
        readings = ["김요셉 ^{▪}", "김요셀*", "김요섭"]
        new, _ = byline.reconcile(paper("김요셀"), make_page(readings, scan=True))
        self.assertEqual(rendered(new), ["김요셉"])
        self.assertIsNone(printed._consensus(["김요영", "김요선", "김요민"]))

    def test_translator_credit_is_not_a_new_author(self):
        m = paper("陳亦伶")
        z = fixture(m, {"AUTHOR": [1]}, [["陳 亦 伶** / 김 은 영*** 옮김"]])
        def send(payload):
            msg = answer(["陳亦伶", "김은영"], evidence=[proof()])
            return json.dumps(dict(ticket=z.digest, answers={"AUTHOR": msg})), dict(status="received")
        new, log = publish(m, z, z.decide(True, send))
        self.assertEqual(new, m)
        self.assertEqual(log["log"]["AUTHOR"]["error"], "translator_credit")
        m["authors"].append(dict(name="김은영", role="translator"))
        self.assertEqual(byline.reconcile(m, make_page("陳亦伶** / 김은영*** 옮김")), (m, None))

    def test_instructions_cannot_copy_untrusted_values_or_disable_other_checks(self):
        body = json.dumps({"tasks": {"AUTHOR": {"current": ["UNTRUSTED"]}}, "views": {}})
        text = review.system_prompt(body, packed=True)
        self.assertIn("少一人", text)
        self.assertIn("非空evidence", text)
        self.assertNotIn("UNTRUSTED", text)
        self.assertNotIn("REFERENCE", text)
        self.assertLess(len(text), len(review.PROMPT))
        mixed = json.dumps({"tasks": {"AUTHOR": {}, "REFERENCE": {}}})
        self.assertEqual(review.system_prompt(mixed), review.PROMPT)
        self.assertIn("字符串", review.system_prompt('{"tasks":{"TITLE":{}}}'))
