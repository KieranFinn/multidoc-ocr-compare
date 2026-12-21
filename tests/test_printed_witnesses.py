"""Synthetic witnesses for page turns and errors at printed column boundaries."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from printed import complete_references as cr
from printed.reference_pages import Flow, key
from printed import reference_leaf as leaf
from printed import reference_insets as insets
from printed import reference_witness as witness


def line(s,y,x=52,size=10):
    return dict(text=s,box=[x,y-size,415,y+1],size=size,baseline=y,col=0,font="Synthetic")


def page(lines,channels=2):
    tokens=[("local"+str(i),key(r["text"])) for i,r in enumerate(lines)]
    return dict(columns=[lines],width=480,height=720,stream="".join(t for _,t in tokens),
                ocr={str(i):tokens for i in range(channels)})


def trace(pages):
    return Flow(len(pages),lambda n:pages[n-1])


def climate():
    a="12. North, A. F., South, W. N., & Martin, R."
    b="(2018). Clear skies over the eastern islands."
    c="Journal of Coastal Studies, 36(2), 101-119."
    following="13. East, T. (2020). Patterns of summer rain."
    first=page([line(a,621),line("- 51 -",675,236,9)])
    second=page([line("Coastal studies",62,75,8),line(b,107,74),line(c,123,74),line(following,139)])
    row=dict(uid="box_a",style="numbered",num=12,authors_raw="North, A. F., South, W. N., & Martin, R",
             year=None,title=None,source=None,page=1,raw=a,confidence={"source":"layoutx_region"})
    return row,[first,second]


def broken():
    first="15. Taylor A, North B, Smith J. Patterns of light in urban"
    second="orchards in winter. Journal of Garden Design 2018;21:58-72."
    row=dict(uid="box_b",style="numbered",num=15,authors_raw="15. Taylor A",title="North B",
             source=None,year="1999",page=1,raw=first+" forests in summer. Ecology 1999;2:50-53.",
             confidence={"source":"layoutx_region"})
    p=page([line("15. Taylor A, North B,",600),line("Smith J. Patterns of light in urban",615,73),
            line("48",653,200)])
    q=page([line(second,98,73),line("16. Case T, Green K. Seasons at sea.",115)])
    return row,[p,q]


class TurnTests(unittest.TestCase):
    def test_first_line_is_byline_next_page_is_title(self):
        r,p=climate()
        earlier=deepcopy(r)
        out=leaf.read(trace(p),[r],0,None,{})
        self.assertIsNotNone(out)
        _,f,proof=out
        self.assertEqual("Clear skies over the eastern islands",f["title"])
        self.assertEqual(["North A. F","South W. N","Martin R"],f["authors"])
        self.assertEqual(("2018","36","2","101-119"),tuple(f[k]for k in ("year","volume","issue","pages")))
        self.assertEqual((1,2),(proof["first_page"],proof["last_page"]))
        self.assertNotIn("Patterns of summer rain",proof["full_text"])
        self.assertEqual(earlier,r)

    def test_ordinal_and_indentation_are_both_required(self):
        for second,successor in [(line("(2018). Clear skies over the eastern islands.",107,52),13),
                                 (line("(2018). Clear skies over the eastern islands.",107,74),15)]:
            r,p=climate()
            items=p[1]["columns"][0]
            p[1]=page([items[0],second,items[2],line(str(successor)+". Other work",139)])
            self.assertIsNone(leaf._panel_number(trace(p),r))

    def test_unconfirmed_tail_is_not_a_candidate(self):
        r,p=climate()
        p[1]["ocr"]={}
        self.assertIsNone(leaf.read(trace(p),[r],0,None,{}))

    def test_first_page_and_second_page_must_be_adjacent(self):
        r,p=climate()
        self.assertIsNone(leaf.read(trace([p[0],page([line("Unrelated",99)]),p[1]]),[r],0,None,{}))

    def test_paper_footer_is_not_the_year_of_the_quoted_paper(self):
        r,p=climate()
        p[0]["columns"].insert(0,[line("Journal of Data Vol.8, No.2 (July 2021) 93",682)])
        r["raw"]+=" Journal of Data Vol.8, No.2 (July 2021) 93"
        self.assertEqual(682,leaf._printed_footer(trace(p),r,{})["baseline"])
        p[0]["columns"][0][0]["baseline"]=389
        self.assertIsNone(leaf._printed_footer(trace(p),r,{}))

    def test_different_entry_tail_does_not_decide_publication_year(self):
        r,p=broken()
        _,f,pr=leaf.read(trace(p),[r],0,None,{})
        self.assertEqual("Patterns of light in urban orchards in winter",f["title"])
        self.assertEqual("2018",f["year"])
        self.assertEqual("Journal of Garden Design",f["source"])
        self.assertNotIn("forests in summer",pr["full_text"])

    def test_intact_page_range_blocks_exchange(self):
        r,p=broken()
        r["pages"]="50-53"
        self.assertIsNone(leaf.read(trace(p),[r],0,None,{}))

    def test_accepted_turn_preserves_raw_and_can_be_disabled(self):
        r,p=climate()
        _,selected,log=cr.choose([r],trace(p))
        final=cr.apply([r],selected)
        self.assertIn(0,selected)
        self.assertEqual(r["raw"],final[0]["raw"])
        self.assertEqual("box_a",final[0]["uid"])
        self.assertFalse(cr.choose(final,trace(p))[1])
        self.assertFalse(cr.choose([r],trace(p),disabled=[log[0]["rule"]])[1])
        self.assertFalse(cr.choose([r],trace(p),locked=True)[1])
        self.assertFalse(cr.choose([dict(r,manual=True)],trace(p))[1])

    def test_different_credit_on_first_row_cannot_replace_byline(self):
        r,p=climate()
        r["raw"]=r["raw"].replace("Martin","Jones")
        self.assertIsNone(leaf.read(trace(p),[r],0,None,{}))

    def test_existing_complete_copy_has_precedence_over_new_twin(self):
        r,p=climate()
        offer=dict(title="Clear skies over the eastern islands",source="Journal of Coastal Studies")
        evidence=dict(ocr={"engine":["unit"]},complete_on_record=2)
        with patch.object(leaf,"read",return_value=(leaf.NAMES[7],offer,evidence)):
            _,selected,log=cr.choose([r,dict(r,manual=True)],trace(p))
        self.assertEqual("existing_complete_entry",log[0]["reason"])
        self.assertFalse(selected)


class InsideTests(unittest.TestCase):
    def test_multiple_foreign_fragments_need_the_same_printed_correction(self):
        self.assertEqual("개인 학습과 공동 학습",insets._languages("개인 학TEMP과 공동 학TEMP","개인 학습과 공동 학습"))
        self.assertIsNone(insets._languages("개인 학TEMP과 공동 학TEMP","개인 학습과 공동 학교"))

    def test_damaged_letter_without_trailing_anchor_is_not_supplied(self):
        self.assertIsNone(insets._languages("보고서�","보고서명"))
        self.assertEqual("연구보고서",insets._languages("연구�고서","연구보고서"))

    def test_distinct_channels_can_witness_distinct_rows(self):
        rows=[line("A marked field with separate words",108),
              line("Journal of Natural Landscapes, 22(1), 63-78.",124,75)]
        a,b=[key(t["text"])for t in rows]
        band=page(rows)
        band["ocr"]={"one":[("x",a+b[:9])],"two":[("y",b)]}
        f=trace([band])
        proof=witness._attest(f,1,0,rows,a+b,"serial_journal_in_title")
        self.assertTrue(cr._print_ok(f,proof))
        self.assertFalse(proof["ocr"])
        self.assertEqual(2,len(proof["ocr_by_row"]))
        band["ocr"].pop("two")
        self.assertIsNone(witness._attest(trace([band]),1,0,rows,a+b,"serial_journal_in_title"))

    def test_two_lines_from_different_margins_do_not_form_one_entry(self):
        rows=[line("North, S. (2011). The changing forest.",81),
              line("East, R. (2010). Another article.",96)]
        p=page(rows)
        self.assertIsNone(witness._bounded(trace([p]),1,p["stream"]))

    def test_missing_character_in_center_does_not_pass_by_endpoints(self):
        rows=[line("A long quotation beginning here",109),
              line("and ending after a second phrase",124,75)]
        p=page(rows)
        p["ocr"]={"a":[("head",p["stream"][:25]),("tail",p["stream"][-20:])]}
        self.assertIsNone(witness._attest(trace([p]),1,0,rows,p["stream"],"serial_comma_in_title"))

    def test_existing_volumes_are_not_changed_by_a_similar_spelling(self):
        self.assertFalse(witness._unchanged_numbers({"volume":"15"},{"volume":"13"}))
        self.assertTrue(witness._unchanged_numbers({"title":"Weather"},{"volume":"13"}))

    def test_repeated_printed_row_is_not_assumed_unique(self):
        rows=[line("Long complete title and exact publication place",102)]
        p=page(rows*2)
        self.assertIsNone(witness._bounded(trace([p]),1,key(rows[0]["text"])))

