"""Independent checks for field-level cuts in a physically intact publication."""
from unittest import TestCase
from tests.test_printed_witnesses import line,page
from tests.test_book_boundaries import physical
from printed.reference_pages import key
from printed import reference_intact_titles as band
from printed import complete_references as cr

def printed(text,votes=3,**fields):
    if isinstance(text,str):text=[text]
    rows=[line(v,125+16*i,52 if i==0 else 70)for i,v in enumerate(text)]
    f=physical([page(rows,votes)])
    r=dict(uid="local0",style="authoryear",page=1,year="2019",authors_raw="Hill, M",
           authors=["Hill M"],confidence=dict(source="layoutx_region"),raw=" ".join(text),grammar="noquote")
    return f,dict(r,**fields)

def initial(votes=3):
    return printed(["Hill, M. 2019. S“hores and coastal gardens.”","Journal of Gardens Vol. 24, no. 8, 170-178."],
                  votes,grammar="quoted",title="hores and coastal gardens.",source="Journal of Gardens",
                  volume="24",issue="8",pages="170-178")

class PrintedBoundaryCase(TestCase):
    def test_initial_preceding_quote_is_part_of_word(self):
        f,r=initial()
        rule,x,p=band.route(f,[r])[0]
        self.assertEqual(x,{"title":"Shores and coastal gardens"})
        self.assertEqual(p["missing_head"],"S")
        self.assertEqual(len(p["ocr"]),3)
        self.assertEqual(cr.choose([r],f)[1][0]["title"],x["title"])
        self.assertFalse(cr.choose([r],f,disabled=[rule])[1])
        self.assertFalse(cr.choose([r],f,locked=True)[1])
        out=cr.apply([r],cr.choose([r],f)[1])
        self.assertEqual(out[0]["raw"],r["raw"])
        self.assertFalse(cr.choose(out,f)[1])
        for field in [dict(year="2016"),dict(pages="170-193"),dict(manual=True),dict(source_review=True),
                      dict(title="Shores and coastal gardens"),dict(uid="local1")]:
            self.assertFalse(band.route(f,[dict(r,**field)]))
        other,record=initial(1)
        self.assertFalse(band.route(other,[record]))

    def test_comma_is_not_the_publication_boundary(self):
        f,r=printed("Hill, M. (2019). Sand, water, and the shifting shore. Coastal Studies, 8(1), 21-28.",
                    title="Sand",source="water",pages="21-28")
        _,x,p=band.route(f,[r])[0]
        self.assertEqual(x["title"],"Sand, water, and the shifting shore")
        self.assertEqual((x["source"],x["volume"],x["issue"]),("Coastal Studies","8","1"))
        self.assertFalse(band.route(f,[dict(r,raw=r["raw"].replace("Sand, ",""))]))
        self.assertFalse(band.route(f,[dict(r,pages="21-29")]))
        full=dict(r,title=x["title"],source=x["source"],uid="another")
        self.assertTrue(band.route(f,[r,full])[0][2]["complete_on_record"])
        self.assertFalse(cr.choose([r,full],f)[1].get(0))

    def test_no_title_may_reach_across_another_publication(self):
        q="Hill, M. (2019). “Below the sea.” Journal of Gardens 2(3), 54-61."
        w="Stone, B. “Around the corner.” Blue Water 3(1), 86-93."
        f,r=printed([q,w],grammar="quoted",title="Below the sea.",source=q.split("” ")[1]+" "+w,pages="54-61")
        self.assertFalse(band.route(f,[r]))
        self.assertFalse(band.route(f,[dict(r,pages=None)]))
        self.assertFalse(band.route(f,[dict(r,pages="86-93")]))

    def test_identical_subscripts_survive_a_new_boundary(self):
        t="A survey of CO2 storage and CO2 removal in the field, North Shore"
        f,r=printed(["3. Hill, M. (2019) "+t+".","Journal of Coastal Gardens 12(4): 5433."],
                    title="A survey of $ CO_{2} $ storage and $ CO_{2} $ removal in the field",
                    source="North Shore. Journal of Coastal Gardens 12(4): 5433",num=3,style="numbered")
        name,x,p=band.route(f,[r])[0]
        self.assertEqual(x["title"],r["title"]+", North Shore")
        self.assertEqual(p["unlabeled_locator"],"5433")
        self.assertNotIn("pages",x)
        self.assertIsNone(band._keep_math(r,{},"Only one CO2"))
        self.assertFalse(band.route(f,[dict(r,num=9)]))

    def test_old_issue_range_is_not_a_page_range(self):
        f,r=printed("Hill, M. (2019). New island dunes. Coastal Studies, 8(1-2), 21-28.",
                    grammar="italic",title="Coastal Studies, 8",
                    source="). New island dunes. Coastal Studies, 8(1-2), 21-28",pages="1-2")
        name,x,p=band.route(f,[r])[0]
        self.assertEqual((x["title"],x["issue"],x["pages"]),("New island dunes","1-2","21-28"))
        self.assertEqual(p["range_inside_issue"],"1-2")

    def test_volume_label_with_published_journal_is_an_alternate(self):
        f,r=printed("Hill, M. (2019). Eine neue Studie der Tiere. In: Zeitschrift für Forschung, Jg. 11 (4), 56-62.",
           title="Eine neue Studie der Tiere. In: Zeitschrift für Forschung",source="Jg. 11 (4)",pages="56-62")
        raw,selected,notes=cr.choose([r],f)
        self.assertEqual(raw[0]["title"],"Eine neue Studie der Tiere")
        self.assertEqual(notes[0]["reason"],"source_designator")
        self.assertFalse(selected)

    def test_one_line_can_contain_multiple_runs_but_not_another_column(self):
        words=["Hill, M. 2019. S“hores and coastal gardens.”","Journal of Gardens","Vol. 24, no. 8, 170-178."]
        _,r=initial()
        groups=[line(words[0],210),line(words[1],226,64),line(words[2],226,195)]
        groups[1]["box"][2]=185
        f=physical([page(groups,3)])
        self.assertEqual(band.route(f,[r])[0][1]["title"],"Shores and coastal gardens")
        groups[2]=line(words[2],226,312)
        self.assertFalse(band.route(physical([page(groups,3)]),[r]))

