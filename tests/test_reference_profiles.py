"""Header anchoring, literal attribution, and avoiding the adjacent career column."""
import unittest
from copy import deepcopy
from tests.test_printed_witnesses import line,page
from printed.reference_pages import Flow
from printed import reference_profiles as pr
from printed import complete_references as refs


def list_after_body(heading='References',channels=2,ordinals=(1,2,3,4)):
    lines=[line(heading,118,200,14)]
    for j,(ordinal,desc) in enumerate(zip(ordinals,("pine","oak","cedar","beech","ash","palm","maple","poplar"))):
        lines.append(line(f'[{ordinal}] M.S Lee, “An article about the {desc} tree,”',144+j*34))
        lines.append(line(f'Botany Studies, Vol.8, No.1, pp.{j+1}1-{j+1}9, 2019.',158+j*34,70))
    pg=page(lines,channels);pg.update(gutter=None)
    u=[dict(uid="local"+str(j),type='Text',main_text=t['text'],box=t['box']) for j,t in enumerate(lines)]
    f=Flow(1,lambda n:pg,read_units=lambda n:u)
    f.recomposed={1:pg}
    old=[dict(raw="2020년 5월 : 동부대학교 교육학 석사",page=1,uid="x",style="authoryear",year="2020"),
         dict(raw="2021년 3월 : 호수대학교 부교수",page=1,uid="z",style="authoryear",year="2021")]
    return f,old


class TestProfiles(unittest.TestCase):
    def test_disjoint_heading_preserves_legacy_prefix(self):
        f,rows=list_after_body()
        before=deepcopy(rows)
        _,sel,events=refs.choose(rows,f)
        self.assertEqual(rows,before)
        out=refs.apply(rows,sel)
        self.assertEqual(rows,out[:len(rows)])
        self.assertEqual(len(out),6)
        self.assertEqual([t["num"]for t in out[2:]],[1,2,3,4])
        self.assertEqual(out[3]["title"],"An article about the oak tree")
        self.assertEqual(out[3]["pages"],"21-29")
        self.assertEqual(events[-1]["proof"]["heading_section"]["row"]["text"],"References")
        self.assertFalse(refs.choose(rows,f,locked=True)[1])
        self.assertFalse(refs.choose(rows,f,disabled={events[-1]["rule"]})[1])
        self.assertFalse(refs.choose(out,f)[1])

    def test_refuse_numbered_body_or_one_weak_channel(self):
        for args in (dict(heading="Findings"),dict(channels=1)):
            f,a=list_after_body(**args)
            self.assertFalse(pr.route(f,a)[1])
        f,a=list_after_body()
        for extra in [dict(raw="L. Hill. Reference data. Wind Press, 2020."),dict(manual=True),dict(pages="1-18")]:
            self.assertFalse(pr.route(f,[dict(a[0],**extra),a[1]])[1])

    def test_dates_and_publisher_without_inventing_a_writer(self):
        evidence={}
        x=pr._extra('“A report about local rainfall,” West Coast Research, 2020.',evidence)
        self.assertEqual(x['title'],'A report about local rainfall')
        self.assertEqual(x['source'],'West Coast Research')
        self.assertIsNone(x.get('authors_raw'))
        self.assertTrue(evidence["heading_first"])
        evidence={}
        x=pr._extra("https://example.org/publications/guide",evidence)
        self.assertTrue(evidence['missing_title'])
        self.assertEqual(list(x),["source"])
        self.assertIsNone(pr._extra("https://example.org and other data",{}))

    def test_comma_in_an_edition_follows_complete_author_list(self):
        z="A. B. Reed, C. D. North, and E. F. Hill, Waves, clouds, and winds, Revised, 2nd ed. Forest: Waters, 2010."
        x=pr._nonserial(z,{})
        self.assertEqual(x["authors"],["A. B. Reed","C. D. North","E. F. Hill"])
        self.assertEqual(x["title"],"Waves, clouds, and winds, Revised, 2nd ed.")
        self.assertEqual(x["publisher"],"Waters")
        self.assertIsNone(pr._nonserial(z.replace("2010.","n.d."),{}))

    def test_independent_year_page_and_quoted_subtitle(self):
        b='S.T Lee, “Tidal patterns in the north, an annual survey“, Coastal Research, No.25, pp.811-825, 2023.'
        x=pr._extra(b,{})
        self.assertEqual(x["title"],"Tidal patterns in the north, an annual survey")
        self.assertEqual(x["issue"],"25")
        self.assertEqual(x["pages"],"811-825")
        self.assertEqual(x["year"],"2023")
        self.assertIsNone(pr._extra(b.replace("“,",""),{}))


    def test_reprinted_number_has_two_distinct_physical_positions(self):
        f,a=list_after_body(ordinals=(1,2,3,4,5,4,6,7))
        _,selected,events=refs.choose(a,f)
        full=refs.apply(a,selected)
        cases=[r for r in full[len(a):] if r["raw"].startswith("[4]")]
        self.assertEqual(len(cases),2)
        self.assertNotEqual(cases[0]["title"],cases[1]["title"])
        self.assertTrue(all(r["num"]is None for r in cases))
        marks=[r["printed_structure"]for r in cases]
        self.assertEqual({p["printed_number"]for p in marks},{"4"})
        self.assertEqual(len(set(tuple(p['printed_position'])for p in marks)),2)
        self.assertEqual([tuple(p["printed_position"])for p in marks],marks[0]["reused_positions"])
        self.assertFalse(refs.choose(full,f)[1])
        alt=refs.apply(a,refs.choose(a,f,disabled={"lost_section_repeated_number"})[1])
        self.assertEqual([r for r in full if r not in cases],alt)

