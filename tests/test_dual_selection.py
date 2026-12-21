import unittest
from copy import deepcopy

from printed import dual_selection as ds
from printed import physical_citations as refs
from layoutx import printed_term_flow as terms
from layoutx import printed_byline_flow as roster
from layoutx import printed_native_flow as native


class MockPage:
    def __init__(self, text):
        self.text=text

    def get_text(self, mode="text", **kw):
        return [(0,0,1,1,w) for w in self.text.split()] if mode=="words" else self.text

    def get_textpage(self):
        return self

    def get_textbox(self,*args,**kw):
        return self.text


class Arbitration(unittest.TestCase):
    def test_reject_missing_glyphs(self):
        a={"doc":"toy","title":{"value":"A complete heading"}}
        b={"doc":"toy","title":{"value":"An unrelated block in another column"}}
        ev={"title":{"rule":"sim","page":1,"before":a["title"]["value"],
                     "evidence":{"rows":[{"box":[0,0,5,5],"text":b["title"]["value"]}],"following":"names"}}}
        result,log=ds.select(a,b,ev,[MockPage("A complete heading")],lambda _:[])
        self.assertEqual(a,result)
        self.assertEqual("A",log[0]["selected"])

    def test_restore_subtitle_and_freeze(self):
        text="Substantial title and subtitle"
        a={"title":{"value":"Substantial title"}}
        b={"title":{"value":text}}
        ev={"title":{"rule":"sim","page":1,"before":a["title"]["value"],
                     "evidence":{"rows":[{"box":[0,0,5,5],"text":text}],"following":"names"}}}
        for options,expected in (({},b),({"disabled":["sim"]},a),({"locked":["title"]},a)):
            m,_=ds.select(a,b,ev,[MockPage(text)],lambda _:[],**options)
            self.assertEqual(m,expected)

    def test_group_cannot_half_win(self):
        a={"authors":[{"name":"Test Name"}],"affiliations":["School"]}
        b={"authors":[{"name":"Test Name"},{"name":"More People"}],"affiliations":["Other"]}
        ev={"authors":{"rule":"first","before":a["authors"],"page":1,"evidence":{"page":1}}}
        m,_=ds.select(a,b,ev,[MockPage("Test Name More People")],lambda _:[])
        self.assertEqual(m,a)

    def test_immutable_links(self):
        a={"doc":"toy","citation_spans":[1]}
        b={"doc":"toy","citation_spans":[2]}
        with self.assertRaises(ValueError):
            ds.choose_document(a,b,{},[],None,{})

    def test_balanced_terms(self):
        self.assertEqual(["Example, two","Extended (a, b)","Last"],
                         terms._split("Example, two; Extended (a, b); Last"))
        self.assertEqual([],terms._split("one, two (three, four"))

    def test_damaged_brackets(self):
        self.assertIsNone(terms._pair_slots("어휘(words, 교육(education)"))
        self.assertEqual(4,len(terms._pair_slots("지도(map), 나무(tree), 물(water, 강(river)")[0]))

    def test_raised_markers(self):
        self.assertEqual([["1","2"],["2"]],roster._parse("Test Person{1,2}, More People{2}")[1])
        self.assertIsNone(roster._parse("Test Person{1}, Department of Science{2}"))
        self.assertFalse(native._personal("Abstract and Analysis"))

    def test_citation_integrity(self):
        row=dict(raw="Example, T. (2021). First, second part of article. Example Review, 1(2), 21-29.",
                 title="First",source="second part of article. Example Review",year="2021",uid="u0",page=1,
                 style="authoryear",authors_raw="Example, T")
        orig=deepcopy(row)
        for repeats in (0,1,2):
            result,_=refs.choose([row],[MockPage(row["raw"]*repeats)])
            self.assertEqual("First, second part of article" if repeats==1 else "First",result[0]["title"])
            self.assertEqual(orig,row)
            for k in ("raw","page","uid"):
                self.assertEqual(orig[k],result[0][k])
        row["raw"]=row["raw"].replace("second part of article","AB")
        self.assertIsNone(refs.propose(row))
