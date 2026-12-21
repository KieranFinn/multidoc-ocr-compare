"""Independent year-final headings and print evidence at the right margin."""
import unittest
from copy import deepcopy
from printed import reference_end_imprints as grammar
from printed import reference_closing as closing
from printed import reference_terminal_rows as rows
from printed import complete_references as refs
from printed.reference_pages import Flow
from tests.test_printed_witnesses import page,line

def layout(channels=2):
    group=[line("참고문헌",156,200,14)]
    a=[]
    for i,n in enumerate(("김민서","윤지성","이석준","박하진")):
        title="물가 나무의 다양성: 제"+str(i+1)+"호의 기록"
        text=f"{n}, 「{title}」, 『생태연구』 제19권 제7호, 2012."
        group.append(line(text,192+i*18))
        a.append(dict(num=None,uid="id"+str(i+1),style="authoryear",raw=text,year="2012",page=1,
            authors_raw=n,authors=[n],title=title,source="생태연구",issue=str(i+1),confidence=dict(source="layoutx_region")))
    pg=page(group,channels);pg.update(gutter=None)
    units=[dict(uid='id'+str(k),type="Text",box=t["box"],main_text=t["text"])for k,t in enumerate(group)]
    f=Flow(1,lambda n:pg,read_units=lambda n:units)
    f.recomposed={1:pg}
    f.spelling=lambda:{1:"\n".join(t["text"]for t in group)}
    return f,a

class ClosingYearTest(unittest.TestCase):
    def edit(self,text,**fields):
        p=dict(full_text=text);x=grammar.parse(text,p)
        self.assertIsNotNone(x)
        return closing._edit(dict(raw=text,**fields),x,p)

    def test_outer_quote_through_two_books_and_afterword(self):
        text="문하민, 「남부의 강 : 『하천』과 『구름』을 중심으로」(동서대학교 석사학위 논문, 2018)."
        k,delta=self.edit(text,authors_raw="문하민",year="2018",title="남부의 강 : 『하천",source="과 『구름』을 중심으로(동서대학교 석사학위 논문")
        self.assertEqual(k,0)
        self.assertEqual(delta["title"],"남부의 강 : 『하천』과 『구름』을 중심으로")
        self.assertEqual(delta["source"],"동서대학교 석사학위 논문")
        self.assertIsNone(grammar.parse(text.replace("중심으로」","중심으로"),{}))

    def test_issue_in_caption_is_still_in_title(self):
        text="박선희, “도시계획과 법 제2호 해석”, 「도시학논총」 제19집 제4호, 2004."
        fields=dict(authors_raw="박선희",year="2004",issue="2",title="도시계획과 법 제2호 해석",source="도시학논총")
        self.assertEqual(self.edit(text,**fields),(6,{"volume":"19","issue":"4"}))
        self.assertIsNone(self.edit(text,**dict(fields,issue="6")))
        self.assertIsNone(self.edit(text,**dict(fields,issue="4",volume="19")))

    def test_private_delimiters_with_complete_inner_pair(self):
        text="문지훈, 「기록물과 「시의 언어」의 표현」, 역사학연구 제5권, 2021."
        _,d=self.edit(text,title="역사학연구",year="2021",volume="5")
        self.assertEqual(d,dict(title="기록물과 「시의 언어」의 표현",source="역사학연구",authors_raw="문지훈",authors=["문지훈"]))
        self.assertIsNone(grammar.parse(text.replace("언어」","언어"),{}))
        self.assertIsNone(grammar.parse(text.replace("제5권","제5권, 2020. 이민수, 「다음」"),{}))

    def test_unlabeled_series_number_held_with_source(self):
        text="이민정, 「새로운 문학의 흐름」, 『문학연구』65(우리문학학회, 2021)."
        ix,delta=self.edit(text,title="새로운 문학의 흐름",year="2021",authors_raw="이민정",source="『문학연구』65(우리문학학회")
        self.assertEqual(ix,21)
        self.assertEqual(delta,{"source":"『문학연구』65","publisher":"우리문학학회"})

    def test_disallow_document_dates_and_unmarked_contributors(self):
        self.assertIsNone(grammar.parse("원고접수일, 수정원고, 2020.",{}))
        self.assertIsNone(grammar.parse("李茂文, 2012.",{}))
        self.assertIsNone(grammar.parse("조지훈, 「작품의 이해」, 제8권 제2호, 강남학회, 2018.",{}))
        self.assertIsNone(grammar.parse("Reviewed: January, 04, 2022.",{}))
        a=grammar.parse("김민서, 『근대 회화 연구』, 서울: 작은숲, 2010.",{})
        self.assertEqual(a["publisher"],"서울: 작은숲")
        self.assertNotIn("source",a)

    def test_requires_two_votes_and_preserves_previous_values(self):
        f,a=layout();before=deepcopy(a)
        marks=closing.route(f,a)
        self.assertEqual(len(marks),4)
        self.assertEqual(marks[0][0],"closing_statute_number_in_title")
        self.assertEqual(marks[0][1],{"issue":"7","volume":"19"})
        self.assertEqual(a,before)
        f,a=layout(1)
        self.assertEqual(closing.route(f,a),{})
        f,a=layout();a[2]['source_review']=True;a[3]["manual"]=True
        self.assertEqual(list(closing.route(f,a)),[0,1])

