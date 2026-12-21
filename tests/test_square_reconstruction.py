"""Independent imaginary journal and web fixtures for square-number recovery."""
from copy import deepcopy
import unittest

from printed import complete_references as cr
from printed import reference_square_fields as printed
from printed import reference_square_sequence as sq
from printed import reference_strips as geom
from printed.reference_pages import Flow
from tests.test_printed_witnesses import line,page


def block(missing=2,channels=2,middle=None,labels=(1,2,3,4)):
    rows=[]; marks=[]
    for i,n in enumerate(labels):
        word=["western","eastern","northern","southern"][i]
        title=f"Long winter in the {word} valley"
        a=f'[{n}] L. Dale and J. Rose, “{title},”'
        b="Marine Studies, Vol.19, No.3, pp.718-735, 2018."
        y=148+i*33
        if i==1 and middle:
            marks.append(line("[2] "+middle,y))
        else:
            marks.extend([line(a,y),line(b,y+15,65)])
        if n==missing:continue
        rows.append(dict(uid=f"local{i*2}",num=n,page=1,style="bracketed",raw=a+" "+b,
                         title=title,year="2018",source="Marine Studies",
                         authors=["L. Dale","J. Rose"],authors_raw="L. Dale and J. Rose",
                         volume="19",issue="3",pages="718-735",confidence=dict(source="layoutx_region")))
    regions=[dict(uid=f"local{j}",main_text=v["text"],type="Text",box=v["box"])for j,v in enumerate(marks)]
    styles=[(t["text"],False,t["font"],tuple(t["box"]))for t in marks]
    f=Flow(1,lambda n:page(marks,channels),style_reader=lambda n:styles,read_units=lambda n:regions)
    return rows,f


class SquareRecovery(unittest.TestCase):
    def test_geometry_discard_header_and_separate_bands(self):
        a=[];w,h=510,810
        for y in range(108,206,15):
            a.extend([("A",False,"Test",(35,y,245,y+11)),("B",False,"Test",(259,y,480,y+11))])
        mark=geom.recompose(a+[("Folio",False,"Test",(25,67,420,78))],w,h)
        self.assertTrue(245<mark["gutter"]<259)
        self.assertEqual([["A"]*7,["B"]*7],[[t["text"]for t in r]for r in mark["columns"]])

    def test_spare_slot_and_disable(self):
        rows,f=block()
        saved=deepcopy(rows)
        b,chosen,audit=cr.choose(rows,f)
        self.assertEqual(saved,rows)
        self.assertEqual(b,chosen)
        self.assertEqual({3},set(chosen))
        result=cr.apply(rows,chosen)
        self.assertEqual(result[:-1],rows)
        self.assertEqual([1,3,4,2],[x["num"]for x in result])
        self.assertEqual("Long winter in the eastern valley",result[-1]["title"])
        self.assertFalse(cr.choose(result,f)[1])
        self.assertFalse(cr.choose(rows,f,disabled={audit[-1]["rule"]})[1])
        self.assertFalse(cr.choose(rows,f,locked=True)[1])

    def test_absent_label_lacks_support(self):
        for kw in [dict(channels=1),dict(channels=0),dict(labels=(1,6,2,9)),
                   dict(middle='L. Dale, “Cut off in the middle of the')]:
            rows,f=block(**kw)
            self.assertFalse(sq.route(f,rows)[1])
        rows,f=block()
        f.read_units=None
        self.assertFalse(sq.route(f,rows)[1])
        self.assertFalse(sq.route(f,rows[:1])[1])

    def test_do_not_invent_a_headline_or_year_from_site(self):
        rows,f=block(middle="Open Library [Internet] https://books.example.org/item")
        record=cr.apply(rows,cr.choose(rows,f)[1])[-1]
        self.assertIsNone(record["title"])
        self.assertIsNone(record["year"])
        self.assertEqual("Open Library",record["source"])
        self.assertEqual({"authors","title","year"},set(record["printed_structure"]["unprinted_fields"]))
        self.assertEqual("https://books.example.org/item",record["printed_structure"]["access_locator"])

    def test_split_locator_without_changing_title(self):
        rows,f=block(missing=None)
        rows[2].update(pages=None)
        r=printed.route(f,rows)
        self.assertEqual({2},set(r))
        self.assertEqual({"pages":"718-735"},r[2][1])
        for patch in [dict(manual=True),dict(source_review=True),dict(year="2013"),
                      dict(printed_structure=dict(rule="old")),dict(source="Other Journal")]:
            before=deepcopy(rows)
            before[2].update(patch)
            self.assertFalse(printed.route(f,before))
        self.assertFalse(printed.route(f,rows+[deepcopy(rows[2])]))

    def test_year_must_belong_to_this_publication(self):
        rows,f=block(missing=None)
        r=rows[0]
        r.update(raw=r["raw"]+" "+rows[1]["raw"],num=None,year="2031")
        self.assertFalse(printed.route(f,rows))

    def test_we_do_not_expand_bad_page_ranges_or_person_names(self):
        rows,f=block(missing=None)
        r=dict(rows[0],pages=None)
        s=r["raw"][4:]
        self.assertFalse(printed._literal(r,s.replace("718-735","718-42"),{}))
        self.assertFalse(printed._literal(r,s.replace("718-735","815-812"),{}))
        self.assertEqual((13,dict(pages="718-735")),printed._literal(r,s,{}))
        t="Archives, Rose Wood[Internet], https://books.example.org/item"
        self.assertFalse(printed._web(dict(authors_raw=t),t,{}))

    def test_language_tag_is_not_the_heading(self):
        r=dict(title="(in Korean)",year="2019",source=None,authors_raw="T. Brook")
        text="T. Brook, “Teaching in the early morning”, Music Journal, Vol.6, No.4, pp.7-17, 2019. (in Korean)"
        rule,x=printed._literal(r,text,{})
        self.assertEqual(9,rule)
        self.assertEqual("Teaching in the early morning",x["title"])
        self.assertFalse(printed._literal(dict(r,year="2009"),text,{}))

