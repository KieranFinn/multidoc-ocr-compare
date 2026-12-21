"""Synthetic page fixtures for credit ranges after a byline or a footnote."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase

from printed import complete_hierarchies as addr
from printed import complete_roster_rows as foot
from tests.test_dual_recovery import line


def article(rows, last=None, votes=2):
    page=SimpleNamespace(rect=SimpleNamespace(width=480,height=680))
    return SimpleNamespace(pdf=[page]*int(1+(last is not None)),count=1+(last is not None),
        lines=lambda n:rows if n==1 else last,
        occurrence=lambda n,s:{str(i):["block"] for i in range(votes)},
        reread=lambda n,x:x.text)


def person(name,mark="",roman=None,unit=None):
    return dict(name=name,markers=[mark] if mark else [],roman=roman,affiliation=unit)


def data(old,people):
    return dict(title="바다와 강과 구름",title_en="Coastal Rivers",authors=people,affiliations=old)


def pick(provider,meta,rows,last=None,votes=2):
    source=deepcopy(meta)
    offers=list(provider.proposals(meta,article(rows,last,votes)))
    assert source==meta and len(offers)<=1
    return offers[0] if offers else None


class AddressTest(TestCase):
    def test_comma_between_department_and_parent(self):
        old=["Department of Humanities","Hill University"]
        names=[person("Robin Shore")]
        meta=data(old,names)
        block=[line("Coastal Rivers",55),line("Robin Shore",85,12),
               line(", ".join(old),102,9),line("Abstract",144,10)]
        self.assertEqual(pick(addr,meta,block).changes["affiliations"],[", ".join(old)])
        self.assertIsNone(pick(addr,meta,block,votes=1))
        self.assertIsNone(pick(addr,meta,[*block[:-1],line("Postal address",144,10)]))
        self.assertIsNone(pick(addr,meta,[*block[:2],line("Department of Humanities, Old Hill University",102,9),block[-1]]))
        names[0]["affiliation"]="Department of Humanities, Old Hill University"
        b=[*block[:2],line(names[0]["affiliation"],102,9),block[-1]]
        self.assertEqual(pick(addr,meta,b).rule,addr.RULES[1])
        names[0]["affiliation"]="Department of Philosophy"
        self.assertIsNone(pick(addr,meta,b))

    def test_hospital_is_neither_postal_header_nor_correspondent(self):
        m=data(["Department of Surgery","Hill University"],[person("Robin Shore")])
        unit="Department of Surgery, Green Hospital, Hill University, Berlin, Germany"
        block=[line("Coastal Rivers",55),line("Robin Shore",85,12),line(unit,102,9),
               line("Received 4 July",144,9),line("Abstract",171,10)]
        self.assertEqual(pick(addr,m,block).changes["affiliations"],[unit])
        self.assertIsNone(pick(addr,m,block[:-1]))
        block[3]=line("Correspondence",144,9)
        self.assertIsNone(pick(addr,m,block))

    def test_common_parent_by_following_number(self):
        old=["Department of Maps","River College","Department of Science"]
        meta=data(old,[person("Will North","1"),person("Jin East","2")])
        rows=[line("Coastal Rivers",55),line("Will North1, Jin East2",85,12),
              line("Department of Maps, River College1",102,9),
              line("Department of Science, River College2",116,9),line("Abstract",142,11)]
        self.assertEqual(pick(addr,meta,rows).rule,addr.RULES[3])
        self.assertIsNone(pick(addr,meta,[*rows[:2],rows[3],rows[2],rows[4]]))
        rows[3]=line("Department of Science, River College2",126,9)
        self.assertIsNone(pick(addr,meta,rows))

    def test_semicolon_and_separate_current_unit(self):
        meta=data(["Department of Maps","River College","Hill College"],
                [person("Will North"),person("Jin East","1")])
        x=["Department of Maps, River College","Department of Earth, Hill College",
           "Department of Statistics, Earth University"]
        block=[line("Coastal Rivers",55),line("Will North*, Jin East1",85,12),
               line(x[0]+"; 1"+x[1]+";",102,9),line("*Current affiliation: "+x[2],116,9),
               line("Abstract",142,11)]
        self.assertEqual(pick(addr,meta,block).changes["affiliations"],x)
        block[1]=line("Will North, Jin East1",85,12)
        self.assertIsNone(pick(addr,meta,block))

    def test_post_does_not_extend_into_prose(self):
        meta=data(["Green University North"],[person("Jin East")])
        block=[line("Coastal Rivers",55),line("Jin East",85,12),
               line("Professor, Green University North Campus",102,9),
               line("The study of water pollution is a global issue.",141,10)]
        self.assertEqual(pick(addr,meta,block).rule,addr.RULES[5])
        block[2]=line("Professor, Green University North Campus Study",102,9)
        self.assertIsNone(pick(addr,meta,block))

    def test_parallel_indices_corroborate_appointments(self):
        meta=data(["Green College","Maps Laboratory","River Institute (RI"],
                  [person("김바다","1"),person("박하늘","2"),person("강가람","3")])
        b=[line("바다와 강과 구름",55),line("김바다1, 박하늘2, 강가람3",85,12),
           line("1초록대학교 교수, 2파랑연구소 책임연구원, 3별빛대학 교수",101,9),
           line("Coastal Rivers",140),line("Bada Kim1, Haneul Park2, Garam Kang3",164,12),
           line("1Professor, Maps Laboratory, Green College",185,9),
           line("2Researcher, Blue River Institute (RI)",200,9),
           line("3Professor, Starlight College",215,9),line("Abstract",260,11)]
        offer=pick(addr,meta,b)
        self.assertEqual(offer.rule,addr.RULES[6])
        self.assertEqual([p["roman"]for p in offer.changes["authors"]],["Bada Kim","Haneul Park","Garam Kang"])
        self.assertIsNone(pick(addr,meta,[*b[:5],b[6],b[5],*b[7:]]))
        b[2]=line("1초록대학교 교수, 2파랑연구소 책임연구원, 3초록대학교 교수",101,9)
        self.assertIsNone(pick(addr,meta,b))

    def test_multiple_posts_for_one_mark(self):
        meta=data(["솔빛대학","나루대학교","of Science, Pine College"],
                  [person("김바다","1"),person("박하늘","2")])
        b=[line("바다와 강과 구름",55),line("김바다1, 박하늘2",85,12),
           line("1솔빛대학 교수, 2나루대학교 교수, 2바다연구소 소장",101,9),
           line("Coastal Rivers",140),line("Bada Kim1, Haneul Park2",164,12),
           line("1Professor, School of Science, Pine College",185,9),
           line("2Professor, Ferry University",200,9),
           line("2Director, Ocean Institute",215,9),line("Abstract",260,11)]
        self.assertEqual(len(pick(addr,meta,b).changes["affiliations"]),6)
        self.assertIsNone(pick(addr,meta,[*b[:7],b[-1]]))

    def test_superscripts_need_matching_indexes(self):
        meta=data(["¹솔빛대학교","²ABC"],[person("김바다","1"),person("박하늘","2")])
        block=[line("바다와 강과 구름",55),line("김바다1, 박하늘2",85,12),
               line("¹솔빛대학교, ²ABC",102,9),line("Abstract",142,11)]
        self.assertEqual(pick(addr,meta,block).changes["affiliations"],["솔빛대학교","ABC"])
        block[1]=line("김바다2, 박하늘1",85,12)
        self.assertIsNone(pick(addr,meta,block))


class FootnoteTest(TestCase):
    def test_notes_with_intervening_citations(self):
        meta=data(["가람대학교 지리학과"],[person("김바다","*"),person("박하늘","**")])
        block=[line("바다와 강과 구름",55),line("김바다* 박하늘**",85,12),line("요약",114),
               line("* 제1저자. 가람대학교 지리학과 교수. E-mail: x@example.test",481,9),
               line("대표논저: 합성 자료",500,9),
               line("** 교신저자. 가람대학교 영어학과 강사. E-mail: y@example.test",520,9)]
        self.assertEqual(pick(foot,meta,block).changes["affiliations"][1],"가람대학교 영어학과")
        block[4]=line("*** 대표논저",500,9)
        self.assertIsNone(pick(foot,meta,block))

    def test_signatures_and_footnotes_need_matching_last_page(self):
        names=[person("김바다","*","Kim, Bada"),person("박하늘","**","Park, Haneul")]
        meta=data(["가람대학교 지리학과"],names)
        rows=[line("바다와 강과 구름",55),line("김바다 (Kim, Bada)*",82,12),line("박하늘 (Park, Haneul)**",103,12),
              line("국문초록",131),line("* 가람대학교 지리학과 교수",520,9),line("** 구름대학 영어학과 강사",533,9)]
        last=[line("Abstract",40),line("Coastal Rivers",68),line("Kim, Bada (Garam)",90,12),line("Park, Haneul (Cloud)",105,12)]
        self.assertEqual(pick(foot,meta,rows,last).rule,foot.RULES[2])
        names.pop()
        self.assertEqual(pick(foot,meta,rows,last).changes["authors"][1]["name"],"박하늘")
        self.assertIsNone(pick(foot,meta,rows,last[:-1]))
        self.assertIsNone(pick(foot,meta,rows))
        self.assertIsNone(pick(foot,meta,rows[:-1],last))

    def test_parallel_program_below_the_schools(self):
        meta=data(["가람대학교"],[person("김바다"),person("박하늘")])
        rows=[line("바다와 강과 구름",55),line("김바다",85,12),line("박하늘",85,12),
              line("가람대학교",102,9),line("가람대학교",102,9),line("대기학전공 대기학전공",116,9),
              line("교수",131,9),line("강사",131,9)]
        self.assertEqual(pick(foot,meta,rows).changes["affiliations"],["가람대학교 대기학전공"])
        rows[5]=line("대기학전공 영어학전공",116,9)
        self.assertIsNone(pick(foot,meta,rows))

    def test_publisher_does_not_count_as_credit(self):
        meta=data(["~900구름학회"],[person("김바다")])
        rows=[line("구름학회",24,9),line("바다와 강과 구름",55),line("김바다1)",85,12),
              line("초록",104),*[line("text",130+15*i,9) for i in range(10)],
              line("1) 가람대학교 지리학과 교수, 이메일: x@example.test",515,9)]
        self.assertEqual(pick(foot,meta,rows).changes["affiliations"],["가람대학교 지리학과"])
        rows[2]=line("김바다2)",85,12)
        self.assertIsNone(pick(foot,meta,rows))

    def test_correspondence_tag_must_be_distinct_from_organizations(self):
        meta=data(["교신저자 : 김바다"],[person("김바다","1"),person("박하늘","2")])
        rows=[line("바다와 강과 구름",55),line("김바다1, 박하늘2",85,12),
              line("1가람대학교 지리학과 교수, 2구름대학 영어학과 강사",104,9),line("초록",126)]
        self.assertEqual(pick(foot,meta,rows).changes["affiliations"],["가람대학교 지리학과","구름대학 영어학과"])
        rows[1]=line("김바다2, 박하늘1",85,12)
        self.assertIsNone(pick(foot,meta,rows))

    def test_full_name_reread(self):
        meta=data(["가롯대학교"],[person("김바다",unit="가롯대학교")])
        rows=[line("바다와 강과 구름",55),line("김바다 가람대학교",85,12,x=242,w=176),line("논문요약",130)]
        self.assertEqual(pick(foot,meta,rows).changes["authors"][0]["affiliation"],"가람대학교")
        rows[1]=line("박하늘 가람대학교",85,12,x=242,w=176)
        self.assertIsNone(pick(foot,meta,rows))

    def test_extra_character_in_ocr(self):
        meta=data(["구름대학교 영어영문화학과"],[person("김바다","*")])
        rows=[line("바다와 강과 구름",55),line("김바다*",85,12),line("초록",130),
              line("* 구름대학교 영어문화학과 교수, x@example.test",510,9)]
        self.assertEqual(pick(foot,meta,rows).rule,foot.RULES[7])
        self.assertIsNone(pick(foot,meta,rows,votes=1))

