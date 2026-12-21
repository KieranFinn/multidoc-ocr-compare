"""An institution and a position must each remain independently recognizable."""
import unittest
from types import SimpleNamespace

from tests.test_dual_recovery import line
from printed import complete_appointment_rows as jobs


def article(rows):
    return SimpleNamespace(count=1,pdf=[SimpleNamespace(rect=SimpleNamespace(height=720))],
                           lines=lambda n:rows,occurrence=lambda n,t:{"a":[1],"b":[2]})


class Appointments(unittest.TestCase):
    def test_post_is_a_complete_token(self):
        self.assertEqual(jobs._post("한울대학교 산학협력중점교수"),("한울대학교","산학협력중점교수"))
        self.assertEqual(jobs._post("동해대학교 해양연구소 연구 보조원"),("동해대학교 해양연구소","연구 보조원"))
        for t in ("서울문화연구원","성운대학교 통계학과","교수","부교수","동해대학교 산학협력중점",
                  "동해대 산업연구소교수","바다회사 임원 회장"):
            self.assertIsNone(jobs._post(t))

    def test_interrupted_paired_jobs(self):
        persons=[dict(name="김하늘",markers=["*","*"]),dict(name="이솔",markers=["*","*","*"])]
        base=["강산대학교 언어연구소 HK연구","강산대학교 언어학과 재학생",
              "강산대학교 언어학과 재학생 강산대학교 언어연구소 연구보조원"]
        rows=[line("김하늘**⋅이솔***",123,11),
              line("** 강산대학교 언어연구소 HK연구교수, a@example.test",520,9),
              line("*** 강산대학교 언어학과 재학생, 강산대학교 언어연구소 연구",533,9),
              line("보조원, b@example.test",546,9,x=93)]
        meta=dict(authors=persons,affiliations=base)
        self.assertEqual(next(jobs.proposals(meta,article(rows))).changes["affiliations"],
                         ["강산대학교 언어연구소","강산대학교 언어학과"])
        self.assertFalse(list(jobs.proposals(meta,article(rows[:-1]))))
        self.assertFalse(list(jobs.proposals(dict(meta,authors=persons[::-1]),article(rows))))
        rows[-1]=line("보조원, b@example.test",596,9,x=90)
        self.assertFalse(list(jobs.proposals(meta,article(rows))))

    def test_repeated_chair_roles_require_both_labels(self):
        people=[dict(name="김하늘",markers=["*"]),dict(name="이솔",markers=["*","*"])]
        old=["한울대학교 산학협력중점","한울대학교 박사후연구원"]
        meta=dict(authors=people,affiliations=old)
        rows=[line("김하늘*",160,11),line("이솔**",177,11),
              line("* 주저자: 김하늘 한울대학교 산학협력중점 교수 | a@example.test",570,9),
              line("** 교신저자: 이솔, 한울대학교 박사후연구원 | b@example.test",582,9)]
        offer=next(jobs.proposals(meta,article(rows)))
        self.assertEqual(offer.changes["affiliations"],["한울대학교"])
        self.assertEqual(len(offer.proof["positions"]),2)
        self.assertFalse(list(jobs.proposals(meta,article(rows[:-1]))))
        rows[-1]=line("** 교신저자: 이솔, 다른대학교 박사후연구원 | b@example.test",582,9)
        self.assertFalse(list(jobs.proposals(meta,article(rows))))

    def test_grid_must_be_three_aligned_sets(self):
        people=[dict(name=n)for n in ("이하늘","김해","박산")]
        raw=["산하대학교 해안대학교 산하대학교","과제의 지원을 받았다"]
        meta=dict(authors=people,affiliations=raw)
        rows=[line("바다와 하늘의 색",75,17)]
        cols=[("이하늘","김해","박산"),("산하대학교","해안대학교","산하대학교"),
              ("문학과","해양학과","문학과"),("석사과정","부교수","교수")]
        for k,g in enumerate(cols):
            rows.extend(line(s,115+k*17,11 if k==0 else 9,x=80+i*90,w=40)for i,s in enumerate(g))
        rows.append(line("* 과제의 지원을 받았다.",550,8))
        win=next(jobs.proposals(meta,article(rows)))
        self.assertEqual(win.changes["affiliations"],["산하대학교 문학과","해안대학교 해양학과"])
        self.assertFalse(list(jobs.proposals(meta,article(rows[:-1]))))
        rows[9]=line("문학과",149,9,x=140,w=40)
        self.assertFalse(list(jobs.proposals(meta,article(rows))))

