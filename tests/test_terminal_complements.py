"""Competing readings of broken terminal imprints and duplicate work checks."""
from copy import deepcopy
from unittest import TestCase
from tests.test_printed_witnesses import line,page
from printed.reference_pages import Flow
from printed import reference_end_imprints as grammar
from printed import reference_terminal_repairs as repairs
from printed import reference_terminal_gaps as gaps
from printed import complete_references as refs

def row(i,raw,**fields):
    return dict(uid="local"+str(i),style="authoryear",num=None,raw=raw,page=1,
        confidence=dict(source="layoutx_region"),**fields)

def book(channels=3,byline="한가온",title="연못 가장자리의 나무",collision=False):
    text="한가온, 『연못 가장자리의 나무』, 전주: 푸른빛, 2009."
    lines=[line("참고문헌",101,177,14),line("<단행본>",131),line(text,158)]
    a=[]
    for n in ("최승주","문지윤","이형진","나현우","오정호"):
        i=len(lines);new=f"{n}, 『생태와 물의 시간』, 창작사, 2013."
        a.append(row(i,new,authors=[n],authors_raw=n,year="2013",title="생태와 물의 시간",source="창작사"))
        lines.append(line(new,158+18*(i-2)))
    if collision:
        a.append(row(11,text,authors_raw=byline,title=title,year="2009",authors=[byline]))
    pg=page(lines,channels);pg.update(gutter=None)
    units=[dict(uid="local"+str(j),box=v["box"],type="Text",main_text=v["text"])for j,v in enumerate(lines)]
    f=Flow(1,lambda n:pg,read_units=lambda n:units)
    f.recomposed={1:pg};f.spelling=lambda:{1:"\n".join(t["text"]for t in lines)}
    return f,a

class TerminalTest(TestCase):
    def test_book_only_in_heading(self):
        f,a=book();snapshot=deepcopy(a)
        q=gaps.route(f,a)
        self.assertEqual(len(q),1)
        rule,x,p=q[0]
        self.assertEqual(rule,"closing_lost_place_book")
        self.assertEqual(x['title'],"연못 가장자리의 나무")
        self.assertEqual(x['source'],"전주: 푸른빛")
        self.assertEqual(x['uid'],"local2")
        self.assertEqual(len(p['ocr']),3)
        self.assertEqual(a,snapshot)
        self.assertFalse(gaps.route(f,[*a,x]))
        self.assertFalse(gaps.route(*book(collision=True)))
        self.assertFalse(gaps.route(*book(1)))

    def test_append_once_and_disable_in_isolation(self):
        f,a=book();rule=gaps.NAMES[1]
        raw,selected,audit=refs.choose(a,f)
        self.assertIn(len(a),selected)
        self.assertEqual(selected[len(a)]["printed_structure"]["rule"],rule)
        new=refs.apply(a,selected)
        again=refs.apply(new,refs.choose(new,f)[1])
        self.assertEqual(again,new)
        self.assertNotIn(len(a),refs.choose(a,f,locked=True)[1])
        self.assertNotIn(len(a),refs.choose(a,f,disabled={rule})[1])

    def test_shared_glyph_does_not_create_a_second_publication(self):
        text="山河研究會, 『山河研究誌』(青木書堂, 2008)."
        p=dict(full_text=text,page=1,start_uid="local1")
        x=grammar.parse(text,p)
        r=row(1,text.replace("河","何"),authors_raw="山何研究會",authors=["山何研究會"],title="山何研究誌",year="2008")
        kind,change=repairs._twin(r,x,p)
        self.assertEqual(kind,15)
        self.assertEqual(change["publisher"],"青木書堂")
        self.assertEqual(change["authors"],["山河研究會"])
        self.assertIsNone(repairs._twin(dict(r,title="山禾研究誌"),x,p))
        self.assertIsNone(repairs._twin(dict(r,source_review=True),x,p))
        self.assertIsNone(repairs._twin(dict(r,uid="other"),x,p))

    def test_piece_cannot_attach_to_unrelated_journal(self):
        head="윤소미, 「수변 수목의 계절과 기상 변화」, 『산림"
        tail="문화연구』 제32호, 2012."
        r=row(3,head,authors_raw=head)
        u=row(3,tail,year="2012")
        p=dict(page=1,start_uid="local3",full_text=head+tail,rows=[line(head,111),line(tail,129)])
        x=grammar.parse(p["full_text"],p)
        k,change=repairs._split(0,r,1,u,x,p)
        self.assertEqual(k,1)
        self.assertEqual(change['title'],"수변 수목의 계절과 기상 변화")
        self.assertEqual(change['source'],"산림문화연구")
        self.assertEqual(change['authors'],["윤소미"])
        for diff in (dict(uid="other"),dict(raw=tail.replace("32","33")),dict(year="2011"),dict(manual=True),dict(title="다른 기록")):
            self.assertIsNone(repairs._split(0,r,1,dict(u,**diff),x,p))

    def test_mixed_article_and_series_keeps_numeric_note(self):
        raw="김은비, 「섬 마을 바람의 변화에 관한 연구」, 『기상문화』51(기상학회, 2012)."
        p=dict(full_text=raw,page=1,start_uid="local1")
        x=grammar.parse(raw,p)
        v=row(1,raw.replace("바람","바람".replace("람","림")),year="2012",title="섬 마을 바림의 변화에 관한 연구",
              source="『기상문화』51(기상학회",authors_raw="김은비")
        k,change=repairs._edition(v,x,p)
        self.assertEqual(k,16)
        self.assertEqual(change["source"],"『기상문화』51")
        self.assertEqual(change["publisher"],"기상학회")
        self.assertNotIn("issue",change)
        self.assertIsNone(repairs._edition(dict(v,manual=True),x,p))
        self.assertIsNone(repairs._edition(dict(v,year="2013"),x,p))

