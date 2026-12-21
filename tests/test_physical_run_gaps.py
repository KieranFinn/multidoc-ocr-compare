"""Truncation inside a complete-looking imprint. All examples are synthetic."""
from unittest import TestCase
from copy import deepcopy
from tests.test_printed_witnesses import line,page
from tests.test_book_boundaries import physical
from printed.reference_pages import key
from printed import reference_line_runs as multi
from printed import complete_references as cr

def example(a,b,raw,channels=3,left=52,gap=16,**fields):
    material=page([line(a,192),line(b,192+gap,left)],channels)
    f=physical([material])
    r=dict(uid="local0",page=1,grammar="noquote",style="authoryear",year="2012",raw=raw,
          authors_raw="Ferry, M",authors=["Ferry M"],confidence={"source":"layoutx_region"})
    r.update(fields)
    return f,r
def city(channels=3,gap=16):
    return example("Ferry, M. 2012. Birds and the winter",
        "season. London: Salt Press.","Ferry, M. 2012. Birds and the winter . London: Salt Press.",
        channels=channels,gap=gap,title="Birds and the winter . London: Salt Press")

class RestorePhysicalRuns(TestCase):
    def test_stable_imprint_is_not_a_complete_title(self):
        f,r=city()
        name,reading,e=multi.route(f,[r])[0]
        self.assertEqual(reading["title"],"Birds and the winter season")
        self.assertEqual(reading["source"],"London: Salt Press")
        self.assertEqual(e["missing_run"],"season")
        raw,selected,trace=cr.choose([r],f)
        self.assertEqual(selected[0]["title"],reading["title"])
        self.assertEqual(cr.apply([r],selected)[0]["raw"],r["raw"])
        self.assertFalse(cr.choose(cr.apply([r],selected),f)[1])
        self.assertFalse(cr.choose([r],f,disabled=[name])[1])
        self.assertFalse(cr.choose([r],f,locked=True)[1])

    def test_same_author_consecutive_dates_cannot_cross(self):
        f,r=city()
        h="Ferry, M. 2012. Blue skies. London: May Press."
        lines=f.at(1)["columns"][0]
        g=physical([page([line(h,176),*lines],3)])
        self.assertFalse(multi._observe(g,dict(r,uid="local0",raw=lines[0]["text"]+" "+lines[1]["text"])))
        self.assertFalse(multi.route(f,[r,dict(r,uid="other",raw=h,title="Birds and the winter season")]))
        self.assertFalse(multi.route(f,[dict(r,source_review=True)]))
        self.assertFalse(multi.route(f,[dict(r,manual=True)]))
        for g,t in [city(1),city(gap=35)]:self.assertFalse(multi.route(g,[t]))
        self.assertFalse(multi.route(f,[dict(r,uid="local1")]))

    def test_issue_range_stays_with_issue(self):
        f,r=example("Ferry, M. 2012. “Water and light.” Journal of",
                    "Coastal Gardens 18(3-4), 68-73.",
                    "Ferry, M. 2012. “Water and light.” Journal of 18(3-4), 68-73.",
                    title="Water and light.",source="Journal of 18(3-4)",grammar="quoted",pages="3-4")
        _,x,p=multi.route(f,[r])[0]
        self.assertEqual((x["volume"],x["issue"],x["pages"]),("18","3-4","68-73"))
        self.assertNotIn("title",x)
        self.assertEqual(p["range_inside_issue"],"3-4")
        for alt in [dict(r,pages="72-81"),dict(r,volume="22"),dict(r,year="2020")]:
            self.assertFalse(multi.route(f,[alt]))

    def test_closing_quote_belongs_after_last_word(self):
        f,r=example('Ferry, M. (2012), "Views of the winter',
            'shoreline", Botanical Studies 14, 30-46.',
            'Ferry, M. (2012), "Views of the winter ", Botanical Studies 14, 30-46.',
            title="Views of the winter",grammar="quoted",source="Botanical Studies 14, 30-46",pages="30-46")
        rule,x,p=multi.route(f,[r])[0]
        self.assertEqual(rule,"gap_article_inside_quote")
        self.assertEqual(x["title"],"Views of the winter shoreline")
        self.assertEqual(x["source"],"Botanical Studies")
        self.assertEqual(len(p["ocr"]),3)
        self.assertFalse(multi.route(f,[dict(r,volume="11")]))

    def test_news_headline_keeps_quotes_inside(self):
        f,r=example("4. 강나리. (2020.04.05.). “개화 시기”... 해변",
           "공원에 봄이 오다. 자연 신문. https://example.org/news/2020",
           "4. 강나리. (2020.04.05.). “개화 시기”... 해변 자연 신문. https://example.org/news/2020",
           year="2020",authors_raw="강나리",authors=["강나리"],num=4,style="numbered",grammar="quoted",
           title="개화 시기",source="해변 자연 신문. https://example.org/news/2020",layout="url")
        rule,x,p=multi.route(f,[r])[0]
        self.assertEqual(x["title"],"“개화 시기”... 해변 공원에 봄이 오다")
        self.assertEqual(x["source"],"자연 신문")
        self.assertEqual(p["access_locator"],"https://example.org/news/2020")
        for alt in [dict(r,num=2),dict(r,year="2019"),dict(r,authors_raw="안다솔")]:
            self.assertFalse(multi.route(f,[alt]))

    def test_a_chapter_belongs_to_the_book_printed_before_pages(self):
        r=dict(title="Water",authors_raw="Ferry, M",year="2012",pages="25-43")
        p=dict(full_text="Ferry, M. (2012). Water and light. In B. Marine (Ed.), Flowers and cities (pp. 25–43). Shell Press.")
        _,x=multi._chapter(r,deepcopy(p))
        self.assertEqual(x["container_title"],"Flowers and cities")
        self.assertEqual(x["title"],"Water and light")
        self.assertEqual(x["publisher"],"Shell Press")
        self.assertIsNone(multi._chapter(r,dict(full_text=p["full_text"].replace("(Ed.)",""))))
        self.assertIsNone(multi._chapter(dict(r,editor="A. Spring"),p))

