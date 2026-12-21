"""Independent examples of calendar, caption and periodical boundaries."""
from unittest import TestCase
from tests.test_intact_field_borders import printed
from printed import reference_intact_decisions as reading
from printed import complete_references as cr

def sample(votes=3,title="섬의 역사와 보존 방안",suffix="28(1), 12-20"):
    return printed(["김호수 (2019). "+title+".","<지역 연구>, "+suffix+"."],votes,
        authors_raw="김호수",authors=["김호수"],title=title+". <지역 연구>",source="28(1)",pages="12-20")

class CalendarBoundaryCase(TestCase):
    def test_venue_is_not_a_subtitle(self):
        f,r=sample(suffix="28(1)")
        r["pages"]=None
        rule,x,p=reading.route(f,[r])[0]
        self.assertEqual(x,dict(title="섬의 역사와 보존 방안",source="지역 연구",volume="28",issue="1"))
        self.assertTrue(p["ocr"])
        self.assertFalse(cr.choose([r],f,disabled=[rule])[1])
        self.assertFalse(cr.choose([r],f,locked=True)[1])
        out=cr.apply([r],cr.choose([r],f)[1])
        self.assertEqual(out[0]["source"],x["source"])
        self.assertEqual(out[0]["raw"],r["raw"])
        self.assertFalse(cr.choose(out,f)[1])
        for k in [dict(pages="19-22"),dict(doi="10.0000/ym"),dict(issue="5"),dict(manual=True),
                  dict(authors_raw="김언덕"),dict(uid="other"),dict(source_review=True),dict(year="1990")]:
            self.assertFalse(reading.route(f,[dict(r,**k)]))
        f,r=sample(1)
        self.assertFalse(reading.route(f,[r]))
        f,r=sample(suffix="28(1), 12-20. 임강산 (2021). 해안선")
        self.assertFalse(reading.route(f,[r]))

    def test_container_is_a_volume_number(self):
        f,r=sample(suffix="제28권 제1호")
        r.update(pages=None,layout="ko_5seg",source="제28권",container_title="제28권",volume="28",issue="1")
        rule,x,p=reading.route(f,[r])[0]
        self.assertEqual(x,dict(title="섬의 역사와 보존 방안",source="지역 연구",container_title="지역 연구"))
        self.assertFalse(reading.route(f,[dict(r,container_title="석사 논문")]))
        self.assertFalse(reading.route(f,[dict(r,volume="6")]))
        self.assertFalse(cr.choose([r],f,disabled=[rule])[1])

    def test_inner_work_in_title(self):
        name="섬의 역사 연구: <역사지>를 중심으로"
        f,r=sample(title=name)
        self.assertEqual(reading.route(f,[r])[0][1]["title"],name)
        f,r=sample(title=name.replace("역사지>","역사지"))
        self.assertFalse(reading.route(f,[r]))

    def test_date_part_of_case_name(self):
        for date,expected in [("2. 28",True),("2. 29",False),("13. 10",False)]:
            name="중앙법원 2019. "+date+". 선고 2018가123 판결"
            f,r=printed(name,authors_raw="중앙법원",authors=["중앙법원"],title=name.split("2019. ")[1])
            q=reading.route(f,[r])
            self.assertEqual(bool(q),expected)
            if expected:
                self.assertEqual(q[0][1],dict(title=name,source="중앙법원"))
                self.assertFalse(reading.route(f,[dict(r,title=name)]))

    def test_legal_caption_and_volume(self):
        f,r=printed("Bay v. Lake, 114 U.S. 290, 302 (2019).",
            authors_raw="Bay v. Lake",title="114 U.S. 290")
        rule,x,p=reading.route(f,[r])[0]
        self.assertEqual(x,dict(title="Bay v. Lake",source="114 U.S. 290, 302",volume="114"))
        self.assertIn("unverified_byline",p)
        self.assertNotIn("pages",x)
        self.assertFalse(reading.route(f,[dict(r,title="114 U.S. 290, 302")]))

    def test_periodical_dated_with_no_headline(self):
        f,r=printed("<자연과학신문>. 2019년 11월 15일.",authors_raw="<자연과학신문>",title="년 11월 15일")
        result=reading.route(f,[r])
        self.assertEqual(result[0][1],dict(title="자연과학신문",source="자연과학신문"))
        self.assertEqual(result[0][2]["citation_date"],"2019년 11월 15일")
        self.assertFalse(reading.route(f,[dict(r,title="새 소식")]))
