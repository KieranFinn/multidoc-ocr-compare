"""Numbered references with independent title and locator evidence."""
from copy import deepcopy
import unittest
from printed import reference_details as detail

def example():
    title="Regional rainfall totals, a seasonal comparison"
    b="Journal of Coastal Studies"
    tail=b+", Vol.7, No.5, pp.151-180, 2023."
    x=dict(title=title,source=b,authors_raw="L.D. Storm",volume="7",issue="5",pages="151-180",year="2023")
    start="[4] L.D. Storm, “Regional rainfall totals"
    end="a seasonal comparison,” "+tail
    raw=start+", "+end
    r=dict(x,raw=raw,num=4)
    p=dict(full_text=raw,heading="4",style="page",first=[dict(text=start)],tail=[dict(text=end)])
    return r,x,p


class TestIndependentNumberedReading(unittest.TestCase):
    def test_page_carry_requires_real_initial_and_final_lines(self):
        r,x,p=example()
        self.assertIsNone(detail._changes(r,x,p,[]))
        r.update(title="Regional rainfall totals",source="a seasonal comparison, "+r["source"])
        self.assertEqual(detail._changes(r,x,p,[]),(8,dict(title=x["title"],source=x["source"])))
        self.assertIsNone(detail._changes(r,x,dict(p,tail=[]),[]))
        self.assertIsNone(detail._changes(r,x,dict(p,first=[dict(text="")]),[]))
        self.assertIsNone(detail._changes(r,x,dict(p,heading="5"),[]))

    def test_duplicated_line_requires_displaced_full_sequence(self):
        r,x,p=example()
        one=p["first"][0]["text"]+", "
        two="a seasonal comparison"
        three=",” "+x["source"]
        p.update(style="column",first=[dict(text=line)for line in [one,two,three]])
        p["tail"]=[dict(text=", Vol.7, No.5, pp.151-180, 2023.")]
        r.update(raw=one+"<sub>"+three+"</sub>"+r["raw"][len(one):],
                 title="Regional rainfall totals",source="a seasonal comparison "+x["source"])
        # A second copy of the end cell alone never licenses an edit.
        self.assertIsNone(detail._changes(dict(r,raw=one+three),x,p,[]))
        self.assertEqual(detail._changes(r,x,p,[])[0],9)
        self.assertEqual(p["duplicate_line"]["text"],three)

    def test_reused_opening_quote_and_possessive(self):
        r,x,p=example()
        r.update(raw=r["raw"].replace("”","“"),title="Regional rainfall totals",source="a seasonal comparison")
        p.update(full_text=r["raw"],tail=[])
        self.assertEqual(detail._changes(r,x,p,[])[0],6)
        r,x,p=example()
        r.update(title="Analysis of teachers' perceptions of school safety")
        r["raw"]=r["raw"].replace(x["title"],r["title"])
        x.update(title="Analysis of teachers",source="perceptions of school safety, "+x["source"])
        p.update(tail=[],full_text=r["raw"].replace("'",'"'))
        self.assertIsNone(detail._changes(r,x,p,[]))

    def test_protect_organization_versus_dataset_readings(self):
        r=dict(raw="[4] Field Unit, Census Department, National Office, [Farms by region], 2009.",
               num=4,authors_raw="Field Unit",title="Census Department",source="National Office",year="2009")
        x=dict(authors_raw="Field Unit, Census Department, National Office",title="Farms by region",year="2009")
        p=dict(full_text=r["raw"],heading="4",group_byline=True)
        before=deepcopy(r)
        self.assertIsNone(detail._changes(r,x,p,[]))
        self.assertEqual(r,before)

    def test_label_without_changing_the_older_typography(self):
        r,x,p=example()
        r.update(title=r["title"].replace("totals","<sub>totals</sub>"),pages=None)
        self.assertEqual(detail._changes(r,x,p,[]),(16,{"pages":"151-180"}))
        p["full_text"]=p["full_text"].replace("pp.","")
        self.assertIsNone(detail._changes(r,x,p,[]))

    def test_independent_locator_with_variant_in_the_header(self):
        r,x,p=example()
        r.update(raw=r["raw"].replace("seasonal","yearly"),title=r["title"].replace("seasonal","yearly"),pages=None)
        before=deepcopy(r)
        self.assertEqual(detail._changes(r,x,p,[]),(18,{"pages":"151-180"}))
        self.assertEqual(p["unverified_prior_locator"],{"title":r["title"]})
        self.assertIsNone(detail._changes(dict(r,raw=r["raw"].replace("151-180","151-189")),x,p,[]))
        self.assertEqual(r,before)
        r,x,p=example()
        r.update(raw=r["raw"].replace("L.D.","L.S."),authors_raw="L.S. Storm",pages=None)
        self.assertEqual(detail._changes(r,x,p,[]),(22,{"pages":"151-180"}))
        self.assertEqual(p["unverified_byline"],[r["authors_raw"]])
        self.assertIsNone(detail._changes(dict(r,issue="2"),x,p,[]))

    def test_explicit_issue_not_overwritten_from_unlabeled_numbers(self):
        r,x,p=example()
        x.update(issue="5a")
        r["raw"]=p["full_text"]=r["raw"].replace("No.5","No.5a")
        self.assertEqual(detail._changes(r,x,p,[]),(20,{"issue":"5a"}))
        r["raw"]=p["full_text"]=r["raw"].replace("No.5a","5a")
        self.assertIsNone(detail._changes(r,x,p,[]))

    def test_disjoint_target_needs_unique_tail(self):
        r,x,p=example()
        first=p["first"][0]["text"]
        r=dict(num=4,raw=first,authors_raw=first.split("] ")[1])
        other=dict(raw=p["tail"][0]["text"])
        self.assertIsNone(detail._changes(r,x,p,[(1,other),(2,other)]))
        self.assertEqual(detail._changes(r,x,p,[(2,other)])[0],10)
        self.assertEqual(p["partner_slot"],2)

