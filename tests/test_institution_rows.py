"""Synthetic byline boundaries. No access to any document in the archive."""
from types import SimpleNamespace
import unittest
from tests.test_dual_recovery import line
from copy import deepcopy

from printed import complete_institution_rows as rows
from printed import complete_credit_boundaries as credits


class InstitutionRows(unittest.TestCase):
    def test_append_must_keep_every_existing_unit(self):
        self.assertTrue(rows.simple_append(["A", "B"],["A", "B", "C"]))
        self.assertFalse(rows.simple_append(["A", "B"],["A", "B", "a"]))
        self.assertFalse(rows.simple_append(["A", "B"],["A", "B"]))
        self.assertFalse(rows.simple_append(["A", "B"],["B", "A", "C"]))
        self.assertFalse(rows.simple_append(["A", "B"],["A", "C"]))

    def test_index_set_and_boundaries(self):
        panel="1Valley University, 2Central Hills School"
        self.assertEqual(rows._panel(panel,2),["Valley University","Central Hills School"])
        self.assertIsNone(rows._panel(panel,3))
        self.assertIsNone(rows._panel(panel.replace("2","3"),2))
        self.assertIsNone(rows._panel(panel+" Professor",2))
        self.assertIsNone(rows._panel(panel.replace("Central Hills School","Valley University"),2))

    def test_department_and_native_line(self):
        first="1) Assistant Professor, Dept. of History, North Valley University, e-mail : example@example.test"
        second="1) 산하대학교 역사학과 조교수. e-mail : example@example.test"
        self.assertEqual(rows._SIGNED.fullmatch(first)[2],"Dept. of History, North Valley University")
        self.assertEqual(rows._NATIVE.fullmatch(second)[2],"산하대학교 역사학과")
        self.assertIsNone(rows._SIGNED.fullmatch(first.replace("Dept. of ","")))
        self.assertIsNone(rows._NATIVE.fullmatch(second.replace("역사학과","학생")))
        self.assertIsNone(rows._SIGNED.fullmatch(first+" Introduction"))

    def test_cross_page_requires_matching_credit(self):
        first=[line("A Valley",100),line("Julia Snow1)",125,11),
               line("Abstract",140,10),line("One paragraph.",164,10),
               line("1) Assistant Professor, Dept. of History, North Valley",511,10),
               line("University, e-mail : example@example.test",525,10,x=93)]
        last=[line("국문제요",60),line("한국 역사",79),line("설자",99),
              line("1) 산하대학교 역사학과 조교수. e-mail : example@example.test",500,10)]
        article=SimpleNamespace(count=4,pdf=[SimpleNamespace(rect=SimpleNamespace(height=690))],
                    lines=lambda n:first if n==1 else last,
                    occurrence=lambda n,t:dict(a=["a"],b=["b"]))
        meta=dict(authors=[dict(roman="Julia Snow")],affiliations=["North Valley University"])
        original=deepcopy(meta)
        self.assertEqual(next(rows.proposals(meta,article)).changes["affiliations"],
                         ["Dept. of History, North Valley University"])
        self.assertEqual(meta,original)
        last[-1]=line("2) 산하대학교 역사학과 조교수. e-mail : example@example.test",500,10)
        self.assertFalse(list(rows.proposals(meta,article)))
        last[-1]=line("1) 산하대학교 역사학과 조교수. e-mail : other@example.test",500,10)
        self.assertFalse(list(rows.proposals(meta,article)))

    def test_detached_digit(self):
        name=[dict(roman="John Snow"),dict(roman="Julia Rain")]
        sign=line("John Snow1, Julia Rain",120,10,x=80,w=102)
        def span(value,x):return {"text":value,"origin":(x,115),"size":6,"bbox":(x,110,x+3,116),"font":"F"}
        marks=[span("1",124),span("2",182)]
        pg=SimpleNamespace(get_text=lambda *a,**kw:{"blocks":[dict(lines=[dict(spans=marks)])]})
        readings=[dict(ch="a",text="John Snow¹, Julia Rain²"),dict(ch="b",text="John Snow1 Julia Rain<sup>2</sup>")]
        article=SimpleNamespace(pdf=[pg],units=lambda n:[dict(uid="x",readings=readings)])
        self.assertEqual(rows._signature(sign,name,article)["rule"],rows.RULES[2])
        marks[1]=span("3",182)
        self.assertIsNone(rows._signature(sign,name,article))
        marks[1]=span("2",197)
        self.assertIsNone(rows._signature(sign,name,article))
        marks[1]=span("2",182)
        readings.pop()
        self.assertIsNone(rows._signature(sign,name,article))


class JobBoundaries(unittest.TestCase):
    def test_each_slot_requires_a_full_organization(self):
        text="** 제1저자, 동해대학교 역사학과 박사과정, 자원협회 대리, contact@example.test"
        posts=credits._split_labels([line(text,623,9)])
        self.assertEqual([p["unit"] for p in posts],["동해대학교 역사학과","자원협회"])
        self.assertIsNone(credits._split_labels([line(text.replace("협회","담당"),623,9)]))
        self.assertIsNone(credits._split_labels([line(text.replace("제1저자","제1자"),623,9)]))

    def test_both_appointments_must_be_signed(self):
        text="바람대학교 해양연구원 원장 및 솔숲대학교 산림연구원 객원연구원"
        m=credits._JOBS.fullmatch(text)
        self.assertEqual(m[3],"솔숲대학교 산림연구원")
        self.assertIsNone(credits._JOBS.fullmatch(text.replace(" 원장","")))
        self.assertIsNone(credits._JOBS.fullmatch(text.replace(" 객원연구원","")))
        self.assertIsNone(credits._JOBS.fullmatch(text.replace(" 및 "," 내 ")))

    def test_do_not_suppress_distinct_universities(self):
        people=[dict(name="김가을",page=1,affiliation="바람대학교",evidence=dict(line="김가을 바람대학교"))]
        units=["파람대학교","바람대학교"]
        by=[line("가을 바람의 길",100),line("김가을 파람대학교",125,10),
            line("요약",142),line("* 파람대학교의 지원",546,9)]
        readings=[dict(ch="a",text="김가을 파람대학교"),dict(ch="b",text="김가을 파람대학교"),
                  dict(ch="c",text="김가을 바람대학교")]
        article=SimpleNamespace(units=lambda n:[dict(uid="y",readings=readings)])
        result=next(credits._single(by,people,units,article))
        self.assertEqual(result.changes["authors"][0]["affiliation"],units[0])
        self.assertEqual(people[0]["affiliation"],units[1])
        self.assertFalse(list(credits._single(by,people+people,units,article)))
        self.assertFalse(list(credits._single(by+[line("바람대학교",333)],people,units,article)))
        self.assertFalse(list(credits._single(by[:-1],people,units,article)))
        readings.pop(0)
        self.assertFalse(list(credits._single(by,people,units,article)))


    def test_post_on_repeat_read(self):
        from printed.complete_orgs import _ko_line
        self.assertEqual(_ko_line("산업협회 대리, hello@example.test"),["산업협회"])
        self.assertEqual(_ko_line("산업협회 대리점, hello@example.test"),["산업협회 대리점"])

    def test_funding_and_same_name(self):
        rows0=[line("자료 비교 연구*",90),line("이바람 동해대학교",120,10),line("요약",140,11),
               line("* 이 논문은 동해대학교 해양단의 지원을 받았음.",615,9)]
        person=[dict(name="이바람",affiliation="동해대학교")]
        orgs=["동해대학교","동해대학교 해양단의 지원을 받았음"]
        a=SimpleNamespace(pdf=[SimpleNamespace(rect=SimpleNamespace(height=680))],
                          occurrence=lambda n,s:dict(a=[1],b=[2]))
        self.assertEqual(next(credits._funding(rows0,person,orgs,a)).changes["affiliations"],orgs[:1])
        self.assertFalse(list(credits._funding(rows0[:-1],person,orgs,a)))
        self.assertFalse(list(credits._funding(rows0,person,orgs[:1]+["동해대학교 해양단"],a)))
        self.assertFalse(list(credits._funding([line("자료 비교 연구",90)]+rows0[1:],person,orgs,a)))

    def test_contributor_is_not_a_legal_form(self):
        people=[dict(name="김바람",markers=["*"]),dict(name="이물결",markers=["*","*"])]
        labels=["가람대학교 역사학과","공동저자) 가람대학교 수학과"]
        articles=[line("김바람*, 이물결**",120,11),
                  line("* (제1저자) 가람대학교 역사학과 박사, E-mail: a@example.test",606,9),
                  line("** (공동저자) 가람대학교 수학과 교수, E-mail: b@example.test",620,9)]
        a=SimpleNamespace(pdf=[SimpleNamespace(rect=SimpleNamespace(height=680))],
                          occurrence=lambda n,s:dict(a=[1],b=[2]))
        revised=next(credits._tagged(articles,people,labels,a))
        self.assertEqual(revised.changes["affiliations"],[labels[0],"가람대학교 수학과"])
        self.assertFalse(list(credits._tagged(articles,people,[labels[0],"(사) 문화협회"],a)))
        self.assertFalse(list(credits._tagged(articles,people[::-1],labels,a)))
        self.assertFalse(list(credits._tagged(articles,people,[labels[0],"교신저자) 가람대학교 수학과"],a)))

