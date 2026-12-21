"""Examples where matching words alone cannot decide a printed boundary."""
import unittest
from types import SimpleNamespace
from copy import deepcopy
from layoutx import printed_geometry as geo
from tests.test_dual_recovery import line
from printed import complete_title_seams as seams
from printed import complete_typelines as ts
from printed import print_choice as pc


def gloss(a,b,after):
    return seams.tb.Band(1,(a,b,after),(),(line("김하늘*",213,11),),480,680,False)


def marked(text,y,size,symbol):
    return geo.line([geo.Span(text,size,"F",(70,y-size,390,y+1),y,0),
                     geo.Span(symbol,7,"F",(390,y-size,410,y-4),y-5,0)])


class TitleSpans(unittest.TestCase):
    def setUp(self):
        self.heading=["하늘을 살피는 새로운","생태학적 접근","2023년 사례를 중심으로"]
        v=dict(value="".join(self.heading),page=1,uid="a",confidence=dict(source="layoutx"))
        self.meta=dict(title=v,authors=[dict(name="김하늘")])
        self.a=line(self.heading[0],95)
        self.b=line(self.heading[1],118)
        self.c=marked(self.heading[2],141,13,"*")
        self.g=gloss(self.a,self.b,self.c)
        self.readings=[dict(ch=x,text=" ".join(self.heading))for x in ("alpha","beta")]
        self.support=[dict(uid="a",readings=self.readings)]
        self.art=SimpleNamespace(pdf=[SimpleNamespace(rect=SimpleNamespace(width=480,height=680))],
                 occurrence=lambda n,s:{"alpha":[0],"beta":[0]},units=lambda n:self.support,
                 lines=lambda n:[self.a,self.b,self.c,line("김하늘*",183,11)])

    def read(self):
        return list(seams.proposals(self.meta,self.art))

    def test_three_line_title_needs_explicit_word_breaks(self):
        saved=deepcopy(self.meta)
        proposal,=self.read()
        self.assertEqual(proposal.changes["title"]["value"]," ".join(self.heading))
        self.assertEqual(saved,self.meta)
        self.readings[-1]["text"]="".join(self.heading)
        self.assertEqual(self.read(),[])

    def test_no_edit_at_different_character(self):
        self.meta["title"]["value"]+="A"
        self.assertEqual(self.read(),[])

    def test_marked_subtitle_not_same_as_byline(self):
        self.c=marked("하늘이대학교 연구원",141,13,"*")
        self.assertEqual(self.read(),[])

    def test_colon_needs_parallel_heading_and_independent_signature(self):
        main=self.heading[:2];sub=": 해안 지역을 중심으로"
        foreign="Studying coastal regions in the north"
        self.meta["title"].update(evidence={"subtitle":{"uid":"b"}},value=" ".join(main)+": "+sub)
        self.meta["title_en"]=dict(value=foreign)
        self.b=marked(main[1]+"*",118,16,"5)")
        self.c=line(sub,141,13)
        self.art.lines=lambda n:[self.a,self.b,self.c,line(foreign,162,13),line("김하늘*",200,11)]
        self.support=[dict(uid="a",readings=[dict(ch=x,text=" ".join(main)+"*")for x in ("alpha","beta")]),
                      dict(uid="b",readings=[dict(ch=x,text=sub+"\n"+foreign)for x in ("alpha","beta")])]
        proposal,=self.read()
        self.assertEqual(proposal.changes["title"]["value"]," ".join(main)+sub)
        self.meta["title_en"]["value"]="Another heading"
        self.assertEqual(self.read(),[])


class TypeLines(unittest.TestCase):
    def test_invisible_or_unmapped_glyph_is_never_proof(self):
        text=line("abcd",120,12)
        chars=[(ord(c),j+1,(100+j*8,120),(100+j*8,108,106+j*8,120))for j,c in enumerate("abcd")]
        trace=[dict(type=0,opacity=1,chars=chars)]
        self.assertEqual(ts._visual(trace,text),"abcd")
        trace[0]["type"]=3
        self.assertIsNone(ts._visual(trace,text))
        trace[0].update(type=0,opacity=0)
        self.assertIsNone(ts._visual(trace,text))
        trace[0].update(opacity=1,chars=chars[:-1])
        self.assertIsNone(ts._visual(trace,text))

    def test_repeated_word_is_dependency_of_earlier_page_repair(self):
        lead="One sentence about water and wind along the coast. "*6
        tail="A single peak appeared near noon."
        a=lead+"clouds near the station. "+tail
        b=a.replace("the station","the the station")
        self.assertIsNone(ts._wordform(a,b,None))
        self.assertEqual(ts._wordform(a,b,True)[1],b)
        self.assertIsNone(ts._wordform(a,b.replace("the the","the tall"),True))

    def test_ordered_prerequisite_can_be_muted(self):
        meta=dict(abstract=dict(value="words\nwww.example.test\nhere"))
        row=line("words words here",101)
        art=SimpleNamespace(count=1,occurrence=lambda n,s:{"alpha":[0]},reread=lambda n,s:s.text)
        def steps(m,art):
            for rule,val,proof in [
                  ("turn","words here",{}),
                  ("letter","words words here",dict(prerequisite=dict(rule="turn",field="abstract",value="words here")))]:
                yield pc.Offer(rule,dict(abstract=dict(value=val)),[(1,[row])],[(1,"words here")],"witness",proof)
        provider=SimpleNamespace(VERSION="test",RULES=("turn","letter"),proposals=steps)
        def get(*off):
            return pc.decide(meta,art,(provider,),disabled=set(off))[1]["abstract"]["value"]
        self.assertEqual(get(),"words words here")
        self.assertEqual(get("turn"),meta["abstract"]["value"])
        self.assertEqual(get("letter"),"words here")

    def test_isolated_character_or_missing_word_end(self):
        lead="One sentence about water and wind along the coast. "*6
        s=lead+"A rainstorm to study near the coast with our group."
        self.assertEqual(ts._wordform(s,s.replace("to study","t to study"),None)[0],ts.RULES[5])
        self.assertEqual(ts._wordform(s,s.replace("study","studys"),None)[0],ts.RULES[7])
        self.assertIsNone(ts._wordform(s,s.replace("to study","b to study"),None))
        self.assertIsNone(ts._wordform(s,s.replace("study","studies"),None))

    def test_no_global_substitution_outside_a_closed_region(self):
        old="가람水中에서 물이 흘러 하늘로 가다. "*16
        new=old.replace("水中","강")
        self.assertIsNone(ts._hangul(old,new,"주제어: 하늘, 이야기"))
        self.assertEqual(ts._hangul(old,new,"주제어: 가람강, 하늘")[1],new)
        self.assertIsNone(ts._hangul(old,new.replace("물이","흙이",1),"주제어: 가람강, 하늘"))

    def test_unrelated_summary_preserves_own_glyphs(self):
        old="어떤 나무가 지나가던 사람의 앞에 서있었다. "*15
        new=old.replace("사람의","사림의",1)
        self.assertEqual(ts._hangul(old,new,"주제어: 나무")[0],ts.RULES[4])
        self.assertIsNone(ts._hangul(old,new.replace("나무","구름"),"주제어: 구름"))

