"""First-page signature boundaries and negative cases on synthetic bylines."""
import unittest
from copy import deepcopy
from types import SimpleNamespace

from tests.test_dual_recovery import line
from printed import complete_honorifics as ho
from printed import print_choice as pc


class Honorifics(unittest.TestCase):
    def sample(self):
        title="해안 지역 기후와 지도 연구"
        name="김하늘"
        label=name+" 교수"
        a={"title":dict(value=title),"authors":[dict(name=label,roman="Kim, Haneul",markers=["*"],page=1)]}
        pages={1:[line(name+" / "+title+" 7",44,7),line(title+" *1)",120),
                  line(label+" *2)",150,10),line("목차",174,11)],
               3:[line(name+" / "+title+" 9",44,7)]}
        article=SimpleNamespace(count=3,lines=lambda n:pages.get(n,[]),
                                occurrence=lambda n,t:dict(x=[n],y=[n]),reread=lambda n,r:r.text)
        return a,article,pages

    def test_lossless_credit(self):
        a,article,pages=self.sample()
        prior=deepcopy(a)
        winner=pc.decide(a,article,[ho])[1]
        self.assertEqual(winner["authors"][0]["name"],"김하늘")
        self.assertEqual(winner["authors"][0]["honorific"],"교수")
        self.assertEqual(winner["authors"][0]["honorific_source"]["printed"],a["authors"][0]["name"])
        self.assertEqual(winner["authors"][0]["markers"],["*"])
        self.assertEqual(pc.decide(winner,article,[ho])[1],winner)
        self.assertEqual(pc.decide(a,article,[ho],disabled=set(ho.RULES))[1],a)
        self.assertEqual(pc.decide(a,article,[ho],locked={"authors"})[1],a)
        self.assertEqual(a,prior)

    def test_different_title_or_nonconsecutive_folio(self):
        for text in ("김하늘 / 해안 지역 기후와 지도 연구 10","김하늘 / 해안 지역과 지도 연구 9",
                     "김나라 / 해안 지역 기후와 지도 연구 9","김하늘 교수 / 해안 지역 기후와 지도 연구 9"):
            a,article,pages=self.sample()
            pages[3]=[line(text,44,7)]
            self.assertFalse(list(ho.proposals(a,article)))
        a,article,pages=self.sample()
        article.occurrence=lambda n,t:{"x":["id"]}
        self.assertFalse(list(ho.proposals(a,article)))
        a,article,pages=self.sample()
        a["authors"].append(dict(name="박구름"))
        self.assertFalse(list(ho.proposals(a,article)))

    def test_composition_requires_identical_existing_credits(self):
        name="Dr. Dawn Rain"
        old=dict(name="던 레인",roman=name,native_source={"roman":name},markers=["*"])
        new=dict(old,roman="Dawn Rain",honorific="Dr.",honorific_source=dict(
            source=ho.VERSION,page=1,field="roman",printed=name))
        self.assertTrue(ho.separated([old],[new]))
        for change in (dict(roman="Dawn"),dict(name="던"),dict(markers=[]),dict(honorific="Prof.")):
            self.assertFalse(ho.separated([old],[dict(new,**change)]))
        self.assertFalse(ho.separated([old],[old]))
        self.assertFalse(ho.separated([old],[]))
        self.assertFalse(ho.separated([dict(old,honorific="Dr.")],[new]))
        self.assertFalse(ho.separated([dict(old,roman="Dre. Dawn Rain")],[new]))
        candidate=pc.Offer(ho.RULES[0],{"authors":[new]},[(1,[line(name,104)])],
                           [(1,name)],"separate",dict(prerequisite=dict(
                               field="authors",rule="closing_profile_lines",value=[old])))
        testprovider=SimpleNamespace(VERSION="test",RULES=ho.RULES,proposals=lambda x,y:[candidate])
        self.assertEqual(pc.decide({"authors":[old]},None,[testprovider])[1],{"authors":[old]})

