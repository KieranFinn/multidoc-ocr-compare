"""No paper identifiers or external matches. Exercise the actual assembly route."""
import unittest
from copy import deepcopy
from tests.test_printed_witnesses import line,page
from printed import complete_references as refs
from printed import reference_date_rows as bands
from printed import reference_date_slots as slots
from printed import reference_publications as work
from printed.reference_pages import Flow,key


def list_page(heading='References',channels=2,offset=72):
    ls=[line(heading,105,206,13)]
    old=[]
    for j,person in enumerate(['North','East','West','South']):
        head=person+', J. (2020). A study of '+person.lower()+' shores.'
        tail='Journal of Water, 3(4), '+str(44+j*10)+'-'+str(49+j*10)+'.'
        ls.extend([line(head,150+j*32),line(tail,166+j*32,offset)])
        if j!=1:
            old.append(dict(raw=head+' '+tail,page=1,style="authoryear",uid='local'+str(j*2+1),year='2020',
                     authors_raw=person+', J',title='A study of '+person.lower()+' shores',
                     source='Journal of Water',volume='3',issue='4',pages=tail.split()[-1][:-1],authors=[person+' J'],
                     confidence=dict(source="layoutx_region")))
    pg=page(ls,channels)
    units=[dict(uid="local"+str(i),type='Text',main_text=v['text'],box=v['box'])for i,v in enumerate(ls)]
    return old,Flow(1,lambda n:pg,read_units=lambda n:units)

def try_read(s):
    m=bands._lead(s)
    if m is None:return
    return work.parse(dict(rest=m["body"],byline=m["who"].strip(" ,."),year=m['year']or m['when'],full_text=s))


class TestDateSlots(unittest.TestCase):
    def test_append_does_not_displace_or_renumber(self):
        items,flow=list_page()
        before=deepcopy(items)
        b,e,a=refs.choose(items,flow)
        self.assertEqual(items,before)
        self.assertEqual(b,e)
        out=refs.apply(items,e)
        self.assertEqual(len(out),4)
        self.assertEqual(out[:-1],items)
        self.assertIsNone(out[-1]["num"])
        self.assertEqual("local3",out[-1]["uid"])
        self.assertEqual("A study of east shores",out[-1]["title"])
        self.assertEqual("54-59",out[-1]["pages"])
        self.assertFalse(refs.choose(out,flow)[1])
        self.assertFalse(refs.choose(items,flow,disabled={a[-1]["rule"]})[1])
        self.assertFalse(refs.choose(items,flow,locked=True)[1])

    def test_refuse_missing_heading_margins_or_channels(self):
        for options in [dict(heading="Abstract"),dict(offset=55),dict(channels=0),dict(channels=1)]:
            items,f=list_page(**options)
            self.assertFalse(slots.route(f,items))

    def test_page_may_begin_with_another_author(self):
        col=[line("Brown, J. (2020). Another full publication.",92),
             line("Marine Studies 11(2), 42-49.",108,71),line("Woods, J. (2018). Different work.",125)]
        a=[line("North, J. (2016). A study of the sea.",610),line("Town: Example Press.",626,71)]
        book=[page(a),page(col)]
        self.assertIsNone(bands._leaf(Flow(2,lambda n:book[n-1]),1,0,a))
        book[-1]=page(col[1:])
        turn=bands._leaf(Flow(2,lambda n:book[n-1]),1,0,a[:1])
        self.assertIsNotNone(turn)
        self.assertEqual(turn[3][0]["text"],col[1]["text"])

    def test_article_locator_is_explicit(self):
        t="East, B., North, C., & West, D. (2021). “A study of water,” Coastal Studies, 4(3), Article 211."
        r=try_read(t)
        self.assertEqual(r["title"],"A study of water")
        self.assertEqual(r["pages"],"211")
        self.assertEqual(len(r["authors"]),3)
        self.assertIsNone(try_read(t.replace("Article ","")))

    def test_notice_chapter_and_degree(self):
        n=try_read("Public Research Office (2017). Public libraries (Education Notice No. 2017-10). East: Office.")
        self.assertEqual("2017-10",n["notice_no"])
        self.assertEqual("Public libraries",n["title"])
        c=try_read("Lee, K. (2017). Assessing beaches. In R. North (Ed.), Sea studies (pp. 11-50). York: Example Press.")
        self.assertEqual(c["title"],"Assessing beaches")
        self.assertEqual(c["source"],"Sea studies")
        self.assertEqual(c["editor"],"R. North")
        d=try_read("김하은 (2020). 강수량 변동에 관한 지역분석. 석사학위논문, 해양대학교.")
        self.assertEqual(d["source"],"석사학위논문, 해양대학교")
        self.assertIsNone(try_read("participating by 2019, has been hit by a crisis during changes."))

    def test_keep_evidence_and_do_not_infer_imprint(self):
        r=try_read("ABCD(2021), ABCD Economic Survey: East 2021(2021.3)")
        self.assertEqual("ABCD Economic Survey: East 2021",r["title"])
        self.assertFalse(r.get("source"))
        self.assertFalse(r.get("publisher"))
        self.assertIsNone(try_read("Yang, K. (1999). Cases: a study."))

