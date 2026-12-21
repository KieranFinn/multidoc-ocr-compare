"""Invented publications for the two-reading boundary checks."""
from unittest import TestCase
from collections import defaultdict
from copy import deepcopy
from tests.test_printed_witnesses import line,page
from tests.test_terminal_complements import row
from printed.reference_pages import Flow,key
from printed import reference_inline_books as books
from printed import reference_blank_cross as turn
from printed import reference_folio_slots as folio
from printed import reference_split_edition as split

def physical(pages):
    def read(n):
        return [dict(uid="local"+str(i),main_text=r["text"],box=r["box"],type="Text")
              for i,r in enumerate(pages[n-1]["columns"][0])]
    return Flow(len(pages),lambda n:pages[n-1],read_units=read)

def over_leaf(votes=3,nextleft=52,head="Dale, T., & Lee, F. (2020)."):
    one=page([line("References",321,170,12),
              line("Reed, V. (2010). Small plants.",573),
              line(head,596)],votes)
    two=page([line("Shade and early summer rain in coastal gardens.",102,69),
              line("Journal of Botany, 7(2), 13-28.",119,69),
              line("https://doi.org/10.9999/flowers.12",136,69),
              line("Blue, W. (2021). The last snow.",153,nextleft)],votes)
    f=physical([one,two]);scope=(1,0,0,"References"),2
    r=row(2,head,authors_raw="Dale, T., & Lee, F",year="2020")
    return f,r,scope

def with_footer(again=True,foot_y=660,size=7,votes=3):
    h="Garden Review. 2022 Vol. 2, No. 1"
    title="Native flowers, ice and water"
    statement="Vale, T. (2009). "+title+". Journal of Botany, 10, 23-35."
    before=page([line("References",100,170,14),line(h if again else "Note",foot_y,63,size)])
    current=page([line(statement,101),line("Scarlet, L. (2008). Autumn rain.",117),
                  line(h,foot_y,63,size)],votes)
    r=dict(row(0,h+" "+statement,year="2009",authors_raw="Garden Review",title="Native flowers",
       volume="2",issue="1",source="ice and water. Journal of Botany",pages="23-35",authors=["Garden Review"]),page=2)
    return physical([before,current]),r,((1,0,0,"References"),2)

class PageJoins(TestCase):
    def test_title_follows_a_dated_byline(self):
        f,r,scope=over_leaf()
        rule,x,p=turn.propose(f,r,scope,0,[r])
        self.assertEqual(rule,turn.NAMES[0])
        self.assertEqual(x["title"],"Shade and early summer rain in coastal gardens")
        self.assertEqual(x["doi"],"10.9999/flowers.12")
        self.assertEqual(len(p["ocr_tail"]),3)
        for f,r,scope in [over_leaf(1),over_leaf(nextleft=69)]:
            self.assertIsNone(turn.propose(f,r,scope,0,[r]))
        f,r,scope=over_leaf()
        self.assertIsNone(turn.propose(f,r,scope,0,[r,dict(r,title=x["title"])]))
        self.assertIsNone(turn.propose(f,dict(r,year="2018"),scope,0,[r]))

    def test_separate_doi_requires_unique_draw(self):
        url="https://doi.org/10.9999/botany.12"
        a,b,c=line("Volume and pages",130,68),line(url,148,68),line("New work",166)
        f=physical([page([a,b,c])])
        f._spelling={1:url}
        runs=[(url,"Serif",b["box"])]
        f.trace_reader=lambda n:runs
        self.assertEqual(turn._printed_id(f,1,b,a,c)["doi"],"10.9999/botany.12")
        self.assertIsNone(turn._printed_id(f,1,b,line("Margin",130),c))
        self.assertIsNone(turn._printed_id(f,1,b,a,line("Far away",200)))
        runs.extend(runs[:])
        self.assertIsNone(turn._printed_id(f,1,b,a,c))
        f._spelling[1]+=url
        self.assertIsNone(turn._printed_id(f,1,b,a,c))

    def test_repeated_small_footer_does_not_supply_real_issue(self):
        f,r,s=with_footer()
        rule,x,p=folio._one(f,[r],s,0,r)
        self.assertEqual(rule,folio.NAMES[2])
        self.assertEqual(x["volume"],"10")
        self.assertEqual(x["authors_raw"],"Vale, T")
        self.assertEqual(x["title"],"Native flowers, ice and water")
        self.assertNotIn("issue",x)
        self.assertEqual(p["unverified_prior_locator"],{"issue":"1"})
        self.assertEqual(len(p["repeated_footer"]),2)
        for u,v,w in [with_footer(False),with_footer(size=10),with_footer(votes=1),with_footer(foot_y=380)]:
            self.assertIsNone(folio._one(u,[v],w,0,v))
        self.assertIsNone(folio._one(f,[r,dict(r,title=x["title"])],s,0,r))
        self.assertIsNone(folio._one(f,[r],s,0,dict(r,pages="23-99")))

    def test_existing_book_blocks_more_complete_duplicate(self):
        prefix="이소희 (2010). 황혼의 나무와 계절. 서울: 바"
        whole=prefix+"다사."
        a=row(5,prefix,year="2010",authors_raw="이소희",title="황혼의 나무와 계절. 서울: 바")
        b=row(5,whole,year="2010",authors_raw="이소희",title="황혼의 나무와 계절. 서울: 바다사")
        q=dict(title="황혼의 나무와 계절",source="서울: 바다사",publisher="서울: 바다사")
        p=dict(full_text=whole)
        out=defaultdict(list)
        split._register(out,[a,b],0,(0,q,deepcopy(p)))
        self.assertFalse(out)
        split._register(out,[a],0,(0,q,deepcopy(p)))
        self.assertEqual(out[0][0][1],q)
        split._register(out,[dict(a,source_review=True)],0,(0,q,deepcopy(p)))
        self.assertEqual(len(out[0]),1)

class Publications(TestCase):
    def test_inner_comma_and_chapter(self):
        text="The coast, the trees and their birds. In F. Martin (Ed.), A Field Guide (pp. 50-65). Hill Press."
        p=dict(rest=text,full_text=text)
        a=dict(title="The coast",source="the trees and their birds. In F. Martin (Ed.)",
               pages="50-65",grammar="noquote")
        k,x=books._chapter(p,a)
        self.assertEqual(k,5)
        self.assertEqual(x["title"],"The coast, the trees and their birds")
        self.assertEqual(x["container_title"],"A Field Guide")
        self.assertEqual(x["editor"],"F. Martin")
        for r in (dict(a,pages="56-65"),dict(a,source="Unrelated")):
            self.assertIsNone(books._chapter(p,r))
        book=dict(a,title=x["container_title"],source=text,grammar="italic")
        self.assertIsNone(books._chapter(p,book))
        self.assertEqual(books._chapter(p,book,True)[0],"separate")
        self.assertIsNone(books._chapter(dict(p,rest=text.replace("(Ed.)","")),a))

    def test_contrasting_faces_bound_the_whole_title(self):
        t="산길에서 만난, 여름"
        spans=[["김나리 (2019).",False,"Light",[52,90,143,101]],
               [t,False,"Heavy",[143,90,235,101]],
               [". 바다사.",False,"Light",[235,90,284,101]]]
        p=dict(page=1,byline="김나리",year="2019",rest=t+". 바다사.",rows=[line(" ".join(v[0]for v in spans),100)])
        f=physical([page(p["rows"])]);f.style_reader=lambda n:spans
        r=dict(title="산길에서 만난",source="여름. 바다사",grammar="noquote")
        self.assertEqual(books._native(f,p,r)[1]["title"],t)
        spans[1][2]="Light"
        self.assertIsNone(books._native(f,p,r))

    def test_translator_credit_cannot_be_the_publisher(self):
        t="물과 나무[Water and trees]. (홍가람, 이가람 역). 부산: 해변사(원전은 2008년에 출판)."
        p=dict(page=1,rest=t,year="2015",ocr={})
        r=dict(title="물과 나무[Water and trees]. (홍가람",source="이가람 역). 부산: 해변사",
               grammar="noquote")
        f=physical([page([])])
        k,x=books._trans(f,p,r)
        self.assertEqual(k,13)
        self.assertEqual(x["title"],"물과 나무[Water and trees]")
        self.assertEqual(x["publisher"],"부산: 해변사")
        self.assertEqual(p["translator_statement"],"(홍가람, 이가람 역)")
        self.assertIsNone(books._trans(f,dict(p,year="2001"),r))
        self.assertIsNone(books._trans(f,dict(p,rest=t.replace(" 역","")),r))

