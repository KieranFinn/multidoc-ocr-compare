"""Author-date references with real layout requirements and invented contents."""
from copy import deepcopy
import unittest

from tests.test_printed_witnesses import line, page, trace
from printed import reference_dates as dates
from printed import complete_references as references
from printed.reference_pages import key


def example(channels=2,indent=71):
    a="Frost, R. (2018). Streams in spring: a survey of the north."
    b="Marine Studies, 7(2), 81-93."
    row=dict(uid="local1",page=1,style="authoryear",year="2018",authors_raw="Frost, R",
             authors=["Frost R"],raw=a.replace("a survey of the north.","*a survey of the north*.")+" "+b,
             title="a survey of the north",source="). "+a.split("). ")[-1]+" "+b,pages="81-93",
             confidence=dict(source="layoutx_region"),grammar="italic")
    f=trace([page([line("Smith, A. (2019). Trees. Report 3.",150),
                   line(a,165),line(b,180,indent)],channels)])
    return row,f


class TestDatedSerial(unittest.TestCase):
    def test_subtitle_alone_and_title_overlap(self):
        row,f=example()
        before=deepcopy(row)
        name,x,p=dates.recover(f,[row],0)
        self.assertEqual(row,before)
        self.assertEqual("Streams in spring: a survey of the north",x["title"])
        self.assertEqual(dict(volume="7",issue="2",source="Marine Studies"),{k:x[k]for k in ["volume","issue","source"]})
        self.assertEqual(len(p["ocr"]),2)
        raw,selected,records=references.choose([row],f)
        self.assertEqual(raw,selected)
        self.assertEqual(name,records[0]["rule"])
        self.assertFalse(references.choose([row],f,locked=True)[1])
        self.assertFalse(references.choose([row],f,disabled=(name,))[1])
        self.assertFalse(references.choose(references.apply([row],selected),f)[1])

    def test_duplicate_weak_evidence_or_loss_of_indent(self):
        for opts in [dict(channels=0),dict(channels=1),dict(indent=54),dict(indent=52)]:
            row,f=example(**opts)
            self.assertIsNone(dates.recover(f,[row],0))
        row,f=example()
        for key,value in (("manual",True),("doi","10.1/a"),("year","1951"),("pages","110-119"),("grammar","other")):
            self.assertIsNone(dates.recover(f,[dict(row,**{key:value})],0))
        self.assertIsNone(dates.recover(f,[row,dict(row,uid="other")],0))

    def test_an_embedded_range_is_not_the_publication_date(self):
        raw="정은솔. 2016. “해양 연구의 자료 비교(2000~2011).” 『물결연구』 제13집 2호, 55-79."
        candidate,p=dates.split(raw)
        self.assertEqual("2016",candidate["year"])
        self.assertEqual(("13","2"),(candidate["volume"],candidate["issue"]))
        old=dict(style="authoryear",year="2011",raw=raw,title="물결연구",issue="13",
                 authors_raw="정은솔",publisher="55-79.")
        rule,x=dates._edit(old,candidate,dict(p,full_text=raw))
        self.assertEqual(2,rule)
        self.assertIn("2011",x["title"])
        self.assertEqual("2",x["issue"])
        self.assertIsNone(dates._edit(dict(old,issue="7"),candidate,dict(p,full_text=raw)))

    def test_locator_cannot_override_a_complete_article(self):
        raw="Reed, R. (2018). Islands in the east. Marine Science, 36(3), 172-195."
        x,p=dates.split(raw)
        self.assertIsNone(dates._edit(dict(x,raw=raw,style="authoryear"),x,dict(p,full_text=raw)))
        for text in (raw.replace("195","92"),raw.replace("(2018)","(201x)"),raw+" Retrieved from https://example.org",
                     raw.replace("36(3),",""),raw.replace("Marine Science","Washington Press, USA")):
            self.assertIsNone(dates.split(text),text)

    def test_inner_comma_in_balanced_quotes(self):
        raw="김다솔 (2021). 소설 ‘서쪽 해안, 동쪽 해안’의 내용과 의미, 바다문학, 34, 15-25."
        x,p=dates.split(raw)
        old=dict(style="authoryear",raw=raw,year="2021",authors_raw="김다솔",
                 title="소설 ‘서쪽 해안",source="동쪽 해안’의 내용과 의미",pages="15-25")
        rule,delta=dates._edit(old,x,dict(p,full_text=raw))
        self.assertEqual(rule,8)
        self.assertEqual(delta["source"],"바다문학")
        self.assertEqual(key(delta["title"]),key(old["title"]+old["source"]))
        self.assertIsNone(dates._edit(dict(old,source="동쪽 해안의 내용과 의미"),x,dict(p,full_text=raw)))

