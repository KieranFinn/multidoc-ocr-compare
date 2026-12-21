"""Check order of article, venue and terminal locator from a second reading."""
from unittest import TestCase
from tests.test_intact_field_borders import printed
from printed import reference_intact_serials as serials
from printed import complete_references as cr


def reversal(votes=3):
    body="Coastal cities, lakes and rivers, Environmental Review, 17(4), 11-17."
    return printed("Hill, M. (2019). "+body,votes,grammar="italic",
                   title="Environmental Review",source="). "+body,pages="11-17")

class SerialBoundaryCase(TestCase):
    def test_old_italic_venue_cannot_replace_title(self):
        f,r=reversal()
        rule,x,p=serials.route(f,[r])[0]
        self.assertEqual(x,dict(title="Coastal cities, lakes and rivers",source="Environmental Review",
                                volume="17",issue="4"))
        self.assertEqual(p["contrasting_type"]["italic"],r["title"])
        self.assertFalse(cr.choose([r],f,disabled=[rule])[1])
        self.assertFalse(cr.choose([r],f,locked=True)[1])
        out=cr.apply([r],cr.choose([r],f)[1])
        self.assertEqual(out[0]["raw"],r["raw"])
        self.assertEqual(out[0]["pages"],"11-17")
        self.assertFalse(cr.choose(out,f)[1])
        for field in [dict(year="2013"),dict(issue="9"),dict(manual=True),dict(grammar="quoted"),
                      dict(source_review=True),dict(title=x["title"]),dict(pages="3-8"),
                      dict(authors_raw="Other group"),dict(uid="other")]:
            self.assertFalse(serials.route(f,[dict(r,**field)]))
        f,r=reversal(1)
        self.assertFalse(serials.route(f,[r]))

    def test_venue_does_not_cross_another_entry(self):
        body="Currents and the coast. Another Journal, 4, 99-120. Moss, J. (2015). Water. Environmental Review, 17(4), 11-17."
        f,r=printed("Hill, M. (2019). "+body,grammar="italic",title="Environmental Review",source=body)
        self.assertFalse(serials.route(f,[r]))
        f,r=reversal()
        other=dict(r,uid="other",title="Coastal cities, lakes and rivers",source="Environmental Review")
        self.assertTrue(serials.route(f,[r,other])[0][2]["complete_on_record"])
        self.assertFalse(cr.choose([r,other],f)[1].get(0))

    def test_issue_number_distinct_from_single_article_locator(self):
        body="The harbor at noon. Marine Studies, 6(1), 11."
        f,r=printed("Hill, M. (2019). "+body,grammar="italic",title="Marine Studies, 6",source=body)
        _,x,p=serials.route(f,[r])[0]
        self.assertEqual(x["volume"],"6")
        self.assertEqual(x["issue"],"1")
        self.assertNotIn("pages",x)
        self.assertEqual(p["unlabeled_locator"],"11")

    def test_printed_issn_never_serves_as_an_explicit_page_range(self):
        text="Lana V.Smith, Building a new science library[J].Books and Arts, 2019,02:71-77. ISSN : 1234-5679."
        f,r=printed(text,title="02:71-77. ISSN : 1234-5679",authors_raw=text.split(", 2019")[0],pages="1234-5679")
        _,x,p=serials.route(f,[r])[0]
        self.assertEqual(x["pages"],"71-77")
        self.assertEqual(p["issn_not_pages"],"1234-5679")
        self.assertEqual(x["title"],"Building a new science library")
        self.assertTrue(serials._identifier("1234-5679"))
        self.assertFalse(serials._identifier("1234-5670"))
        self.assertFalse(serials.route(f,[dict(r,pages="2222-4455")]))

    def test_only_a_start_page_is_printed(self):
        f,r=printed("Winter, Die Bedeutung der Regelung, ZX 2019, 41 ff.",
            title="41 ff",authors_raw="Winter, Die Bedeutung der Regelung, ZX")
        _,x,p=serials.route(f,[r])[0]
        self.assertEqual(x["title"],"Die Bedeutung der Regelung")
        self.assertNotIn("pages",x)
        self.assertEqual(p["unresolved_printed_page_range"],"41 ff.")
        self.assertFalse(serials.route(f,[dict(r,title="41-48")]))

    def test_in_press_and_links_are_not_part_of_the_title(self):
        credit="Hill M, Lake AD, Stone D, et al. Coastal trees and rainfall. Marine Studies, in press"
        f,r=printed("3. "+credit+" 2019.",style="numbered",num=3,authors_raw=credit,title="PUBMED | CROSSREF")
        _,x,p=serials.route(f,[r])[0]
        self.assertEqual(x["title"],"Coastal trees and rainfall")
        self.assertEqual(x["authors"],["Hill M","Lake AD","Stone D"])
        self.assertTrue(x["et_al"])
        self.assertEqual(p["separate_note"],"in press")
        self.assertFalse(serials.route(f,[dict(r,num=None)]))

    def test_empty_markup_and_nested_title(self):
        name="자연 연구 - 「생태 조사」 내용을 중심으로-"
        f,r=printed("이공원(2019), 「"+name+"」, 환경 연구 , 제5권, 제2호, pp.41-49.",
            title="<sub>",authors_raw="이공원",source="</sub> 「"+name+"」<sub>",volume="5",issue="2")
        _,x,p=serials.route(f,[r])[0]
        self.assertEqual(x["title"],name)
        self.assertEqual(x["source"],"환경 연구")
        self.assertEqual(x["pages"],"41-49")
        self.assertFalse(serials.route(f,[dict(r,issue="3")]))

