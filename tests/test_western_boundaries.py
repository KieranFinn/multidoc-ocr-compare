"""Synthetic reference headers with a trailing year."""
from unittest import TestCase
from copy import deepcopy
from tests.test_printed_witnesses import line,page,trace
from printed import reference_western_books as w

def passage(indent=72,channels=2,gap=17):
    left=page([line("Bibliography",473,150,12),
          line("Wood, J., Herb gardens, London: Roof Press, 2005.",520),
          line("June, Fay, Sowing, London: Rain Press, 2010.",537),
          line("Reed, D., The ponds, London: Rain Press, 2013.",554),
          line("New, F., “Autumn leaves”, In White, F. (ed.),",571),
          line("A guide to garden",588,72)],channels)
    right=page([line("20 Journal of Botany",65,120,8),
          line("Practice, London: Arbor Press, 2011.",104,indent),
          line("Bell, L., “Seasonal changes”, London: Rain Press, 2012.",104+gap),
          line("Dale, E., Moss and rain, London: Pond Press, 2010.",153),
          line("Other titles",170)])
    r=dict(title="London: Arbor Press",year="2011",grammar="noquote",
           layout="en_manual",authors=["Practice"],authors_raw="Practice")
    p=dict(page=2,column=0,at=1,heading_section={"page":1},rows=right["columns"][0][1:2],
           ocr=right["ocr"],full_text=right["columns"][0][1]["text"])
    return trace([left,right]),p,r

class TrailingYear(TestCase):
    def test_left_leaf_restores_chapter_only_at_hanging_imprint(self):
        f,p,r=passage()
        code,x=w._turn(f,p,r)
        self.assertEqual(code,0)
        self.assertEqual(x["title"],"Autumn leaves")
        self.assertEqual(x["container_title"],"A guide to garden Practice")
        self.assertEqual((p["page"],p["last_page"]),(1,2))
        for case in [passage(52),passage(channels=1),passage(gap=40)]:
            self.assertIsNone(w._turn(*case))
        f,p,r=passage()
        self.assertIsNone(w._turn(f,p,dict(r,source="A different work")))

    def test_author_first_name_cannot_absorb_title_or_internal_commas(self):
        a=dict(authors_raw="Dale",authors=["Dale"],title="Philip",source="Sand",
               grammar="noquote",layout="en_manual",year="2005")
        p=dict(full_text="Dale, Philip, Sand, Hills, and Rivers, Arbor Press, 2005.")
        self.assertIsNone(w._publishers(None,p,a))
        t="Sand, Hills, and Rivers"
        b=dict(a,source=t)
        kind,x=w._publishers(None,p,b)
        self.assertEqual(x["authors"],["Dale, Philip"])
        self.assertEqual(x["title"],t)
        self.assertTrue(w._check([dict(b,raw=p["full_text"])],0,x,p))
        self.assertFalse(w._check([dict(b,raw=p["full_text"]),dict(b,title=t)],0,x,p))
        self.assertIsNone(w._publishers(None,dict(full_text=p["full_text"].replace("Arbor Press","Meadow")),b))

    def test_quoted_german_clause_and_separate_edition(self):
        heading="Dorf, M.: Tiere. Die „Spuren“ im Garten"
        p=dict(full_text=heading+". Berlin: Stadt Verlag 2006.")
        r=dict(authors=["Dorf"],authors_raw="Dorf",grammar="noquote",layout="en_manual",
               year="2006",title=p["full_text"].split(", ")[1].split(" 2006")[0])
        k,x=w._continental(p,r)
        self.assertEqual(x["title"],"Tiere. Die „Spuren“ im Garten")
        self.assertFalse(w._balanced(x["title"].replace("“","")))
        self.assertIsNone(w._continental(p,dict(r,year="2005")))
        q=deepcopy(p);q["full_text"]=q["full_text"].replace(". Berlin",". 2. Aufl. Berlin")
        k,x=w._continental(q,dict(r,title=r["title"].replace(". Berlin",". 2. Aufl. Berlin")))
        self.assertEqual(q["separate_note"],"2. Aufl.")
        self.assertNotIn("Aufl",x["title"])
