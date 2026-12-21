"""Synthetic physical sheets. No article-specific names or stored test data needed."""
import unittest
from types import SimpleNamespace as NS
from tests.test_dual_recovery import line
from printed import complete_sheet_numbers as sh
from printed import print_choice as pc


class Paper:
    def __init__(self, n=4):
        self.count=n
        self.pdf=[NS(rect=NS(width=900,height=630)) for _ in range(n)]
        self.rows={}
        for i in range(1,n+1):
            self.rows[i]=[
                line(("" if i==1 else "A walk by the shore ")+str(3+2*i),36,9,x=70,w=244),
                line(str(4+2*i)+" Travel Review",36,9,x=590,w=175)]
        self.missing=set()
        self.short=set()

    def lines(self,n):
        return self.rows[n]

    def reread(self,n,r):
        return r.text if (n,r.text) not in self.short else "?"

    def units(self,n):
        return [dict(type="Page-header",main_text=r.text,uid=str(n)+str(i),
                     readings=[dict(ch=ch,text=r.text)for ch in ("one","two","three")])
                for i,r in enumerate(self.rows[n]) if (n,i) not in self.missing]

    def occurrence(self,n,s):
        return {"one":["x"],"two":["y"]} if any(s in r.text for r in self.rows[n]) else {}


def metadata():
    return dict(title=dict(value="A walk by the shore",page=1),journal=dict(value="Travel Review"),
                pages=dict(value="6-9",confidence=dict(source="layoutx_page_series")))


class PrintedSheets(unittest.TestCase):
    def test_both_halves(self):
        art=Paper()
        x,=list(sh.proposals(metadata(),art))
        self.assertEqual("5-12",x.changes["pages"]["value"])
        self.assertEqual(list(range(5,13)),x.proof["ordered_pages"])
        self.assertEqual(sh.VERSION,x.changes["pages"]["confidence"]["source"])

    def test_missing_one_interior_marker_is_low_and_kept_in_log(self):
        art=Paper()
        art.missing.add((2,1))
        _,win,log=pc.decide(metadata(),art,[sh])
        self.assertEqual("5-12",win["pages"]["value"])
        self.assertEqual("low",win["pages"]["confidence"]["level"])
        self.assertEqual([],log["decisions"][0]["check"]["folio_agreement"])
        _,none,_=pc.decide(metadata(),art,[sh],disabled={sh.RULES[0]})
        self.assertEqual(metadata(),none)

    def test_absent_endpoint_and_incomplete_reread(self):
        art=Paper()
        art.missing.add((4,1))
        self.assertFalse(list(sh.proposals(metadata(),art)))
        art.missing.clear()
        art.short.add((3,art.lines(3)[1].text))
        self.assertFalse(list(sh.proposals(metadata(),art)))

    def test_wrong_page_order_or_another_article(self):
        art=Paper()
        for s in ("9 Travel Review","8 Different Journal"):
            art.rows[2][1]=line(s,36,9,x=590,w=175)
            self.assertFalse(list(sh.proposals(metadata(),art)))
        art=Paper()
        art.rows[3][0]=line("Two walks along the shore 9",36,9,x=70,w=224)
        self.assertFalse(list(sh.proposals(metadata(),art)))

    def test_consecutive_headers_need_both_roles_and_at_least_four(self):
        art=Paper(5)
        for n in art.rows:
            art.rows[n]=[line(str(23+n)+" Inland Waters",38,9)]
        check=lambda t,n:"Inland" in t
        self.assertIsNotNone(sh._run(art,2,5,23,check))
        self.assertIsNone(sh._run(art,2,4,23,check))
        self.assertIsNone(sh._run(art,2,5,22,check))
        art.rows[3]=[line("26 Other Section",38,9)]
        self.assertIsNone(sh._run(art,2,5,23,check))

    def test_parallel_journal_columns_require_same_issue(self):
        art=Paper(7)
        for n,a,b in ((1,"강과 바다","제4권 제1호 2023 pp. 1-7"),
                      (7,"Rivers and Oceans","Vol. 4 No. 1 2023")):
            art.rows[n]=[line(a,44,9,x=62,w=158),line(b,44,9,x=250,w=152),
                         line("Research on water",108,16)]
        for n in [2,4]:
            art.rows[n]=[line(str(n)+" 강과 바다 · Rivers and Oceans",575,8)]
        meta=dict(journal={"value":"강과 바다 · Rivers and Oceans","confidence":{"source":"running_header"}},
                  volume="4",issue="1",year=2023)
        x,=list(sh.proposals(meta,art))
        self.assertEqual(x.changes["journal_en"]["value"],"Rivers and Oceans")
        self.assertEqual(x.changes["journal"]["value"],"강과 바다")
        self.assertFalse(list(sh.proposals(dict(meta,issue="2"),art)))
        self.assertFalse(list(sh.proposals(dict(meta,journal_en={"value":"Existing"}),art)))
        art.rows[7][1]=line("Vol. 4 No. 2 2023",44,9,x=250,w=152)
        self.assertFalse(list(sh.proposals(meta,art)))
