"""No network access is needed for a citation with a printed address."""
from unittest import TestCase
from tests.test_intact_field_borders import printed
from tests.test_printed_witnesses import page,line
from tests.test_book_boundaries import physical
from printed import reference_intact_media as media
from printed import complete_references as cr


def online(votes=3,volume=None):
    return printed(["3. Coastal Service. Harbor 2011 health report [Internet].",
                    "Salt Bay: Coastal Service; 2012 [cited 2019 Mar 2].",
                    "Available from: https://example.org/report_1."],votes,style="numbered",
        num=3,layout="url",title="Mar 2]. Available from: https://example.org/report_1",
        volume=volume,authors_raw="Coastal Service. Harbor 2011 health report [Internet]. Salt Bay: Coastal Service;")

class MediaBoundaries(TestCase):
    def test_online_publication_and_visit_are_distinct(self):
        f,r=online()
        rule,x,p=media.route(f,[r])[0]
        self.assertEqual(x["year"],"2012")
        self.assertEqual(x["title"],"Harbor 2011 health report")
        self.assertEqual(x["authors"],["Coastal Service"])
        self.assertEqual(x["publisher"],"Salt Bay: Coastal Service")
        self.assertEqual(p["access_locator"],"https://example.org/report_1")
        self.assertEqual(p["access_date"],"2019 Mar 2")
        self.assertFalse(cr.choose([r],f,disabled=[rule])[1])
        self.assertFalse(cr.choose([r],f,locked=True)[1])
        out=cr.apply([r],cr.choose([r],f)[1])
        self.assertEqual(out[0]["title"],x["title"])
        self.assertEqual(out[0]["raw"],r["raw"])
        self.assertFalse(cr.choose(out,f)[1])
        for field in [dict(year="2013"),dict(issue="9"),dict(manual=True),
                      dict(source_review=True),dict(title="Harbor 2011 health report"),dict(num=8),
                      dict(authors_raw="Other group"),dict(uid="other")]:
            self.assertFalse(media.route(f,[dict(r,**field)]))
        f,r=online(1)
        self.assertFalse(media.route(f,[r]))

    def test_day_cannot_create_a_new_volume(self):
        f,r=online(volume="2")
        _,x,p=media.route(f,[r])[0]
        self.assertNotIn("volume",x)
        self.assertEqual(p["unverified_prior_locator"],{"volume":"2"})
        self.assertFalse(media.route(f,[dict(r,volume="3")]))

    def test_organisation_alone_does_not_imply_a_title(self):
        f,r=printed(["3. Coastal Service, Harbor Authority [Internet].",
                    "Salt Bay: Coastal Service; 2012 [cited 2019 Mar 2].",
                    "Available from: https://example.org/sample."],style="numbered",
            num=3,layout="url",title="Mar 2]. Available from: https://example.org/sample",
            authors_raw="Coastal Service, Harbor Authority [Internet]. Salt Bay: Coastal Service;")
        self.assertFalse(media.route(f,[r]))

    def test_interior_mark_before_headline_end(self):
        f,r=printed('지역신문(2019), “농산물 수출...TV "새 시장 열린다”, 3.15.',
            title='농산물 수출...TV',source='새 시장 열린다”, 3.15',authors_raw="지역신문",grammar="quoted")
        _,x,p=media.route(f,[r])[0]
        self.assertEqual(x["title"],'농산물 수출...TV "새 시장 열린다')
        self.assertEqual(x["source"],'지역신문')
        self.assertEqual(p["citation_date"],"3.15")
        self.assertFalse(media.route(f,[dict(r,title='농산물 수출')]))

    def test_date_and_address_inside_credit(self):
        f,r=printed("농업자료센터 홈페이지 (https://example.org/info, 자료검색일 2018.11.12.)",
            year=None,layout="url",grammar="unknown",title=None,
            authors_raw="농업자료센터 홈페이지 (https://example.org/info, 자료검색일")
        _,x,p=media.route(f,[r])[0]
        self.assertEqual(x["title"],"농업자료센터 홈페이지")
        self.assertEqual(x["source"],"농업자료센터")
        self.assertNotIn("year",x)
        self.assertEqual(p["access_date"],"2018.11.12")
        self.assertFalse(media.route(f,[dict(r,year="2018")]))

