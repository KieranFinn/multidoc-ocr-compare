"""Independent page fixtures.  The extraction code sees no external registration."""
import unittest
from copy import deepcopy
from tests.test_printed_witnesses import page,line
from printed.reference_pages import Flow,key
from printed import reference_partition as part
from printed import complete_references as refs


def article(raw,author,title,source):
    return dict(uid="f1",raw=raw,authors_raw=author,authors=[author],
                title=title,source=source,year="2019",style="authoryear",
                page=1,confidence=dict(source="layoutx_region"))


def print_page(votes=2):
    text="나해은 (2019). 바다에서 관찰한 물결의 움직임 연구. 해양학회지, 8(4), 21-39."
    ls=[line("References",100,179,12),line("가구름 (2017). 해변에서 수집한 기록 모음.",124),
        line(text,146),line("박하늘 (2020). 태풍 뒤의 도시 변화 자료.",165)]
    pg=page(ls,votes)
    fl=Flow(1,lambda n:pg,read_units=lambda n:[])
    a="나해은 바다에서 관찰한 물결의 움직임 연구 해양학회지"
    r=article(a+" (2019). . , 8(4), 21-39.",a,None,"21-39")
    return dict(r,pages="21-39"),fl


def restore(old,text):
    from printed.reference_date_rows import _lead
    w=_lead(text)
    if not w:return
    proof=dict(page=1,byline=w["who"].strip(" ,."),year=w["when"]or w["year"],
               rest=w["body"],full_text=text,rows=[line(text,150)],ocr={"x":[],"y":[]})
    return part._recover(Flow(1,lambda n:{}),proof,old)


class TestPartition(unittest.TestCase):
    def test_displaced_year_recovered_only_by_print(self):
        r,f=print_page()
        before=deepcopy(r)
        raw,patch,events=refs.choose([r],f)
        out=refs.apply([r],patch)
        self.assertEqual(r,before)
        self.assertEqual(out[0]["authors"],["나해은"])
        self.assertEqual(out[0]["title"],"바다에서 관찰한 물결의 움직임 연구")
        self.assertEqual(out[0]["source"],"해양학회지")
        self.assertEqual(out[0]["volume"],"8")
        self.assertEqual(out[0]["issue"],"4")
        self.assertEqual(out[0]["raw"],r["raw"])
        self.assertEqual(patch,raw)
        self.assertIn("stream_match",events[0]["proof"])
        self.assertFalse(refs.choose(out,f)[1])
        self.assertFalse(refs.choose([r],f,disabled={events[0]["rule"]})[1])
        self.assertFalse(refs.choose([r],f,locked=True)[1])

    def test_distinct_year_wrong_author_mixed_pages_and_weak_ocr(self):
        r,f=print_page()
        for old in (dict(r,manual=True),dict(r,year="2018"),dict(r,source_review=True),
                    dict(r,raw=r["raw"].replace("물결","정보")),dict(r,pages="63-88")):
            self.assertFalse(part.route(f,[old]))
        r,f=print_page(1)
        self.assertFalse(part.route(f,[r]))

    def test_city_versus_real_subtitle_and_editor(self):
        text="Hill, B. (2019). Rivers in spring: a comparison. London: Wind Press."
        r=article(text,"Hill, B","Rivers in spring: a comparison. London: Wind Press",None)
        _,x,_=restore(r,text)
        self.assertEqual(x["title"],"Rivers in spring: a comparison")
        self.assertEqual(x["source"],"London: Wind Press")
        self.assertIsNone(restore(dict(r,**x),text))
        self.assertIsNone(restore(r,text.replace("Wind Press","Another Press")))
        line2="Hill, B. (2019). Rivers in spring. In Waters of the North. London: Wind Press."
        self.assertIsNone(restore(article(line2,"Hill, B","Rivers in spring",None),line2))

    def test_chapter_and_collection_do_not_merge(self):
        s="Wood, B. (2019). Voices in the forest. In R. Cave & S. Lake (Eds.), Songs of birds (pp. 7-14). Ocean Press."
        r=article(s,"Wood, B","Voices in the forest. In R. Cave","& S. Lake (Eds.)")
        _,v,_=restore(dict(r,pages="7-14"),s)
        self.assertEqual(v["title"],"Voices in the forest")
        self.assertEqual(v["source"],v["container_title"])
        self.assertEqual(v["editor"],"R. Cave & S. Lake")
        self.assertEqual(v["publisher"],"Ocean Press")
        self.assertIsNone(restore(dict(r,pages="5-14"),s))

    def test_preexisting_recovery_keeps_its_slot(self):
        v={"title":"Complete caption","source":"Journal"}
        for reason in ("disabled","printed_title_and_imprint"):
            a=dict(rule=part.NAMES[0],index=0,after=v,choice="B",proof={})
            b=dict(rule="different",index=1,after=v,choice="A",reason=reason)
            selected={0:v}
            part.keep_occurrences([dict(year="2020"),dict(year="2020")],selected,[a,b])
            self.assertFalse(selected)
            self.assertEqual(a["choice"],"A")
            self.assertEqual(a["proof"]["other_recovered_slots"],[2])

