"""Independent print and OCR challenges. These cases have no dependency on a PDF archive."""
from copy import deepcopy
import unittest
from tests.test_dual_recovery import line
from printed import complete_summary_rows as s
from printed import print_readings as pr


class IndependentSummary(unittest.TestCase):
    def test_face_change_inside_regular_leading(self):
        rows=[line("바다를 바라보며 이야기한다.",120+15*i,10) for i in range(11)]
        self.assertFalse(s._same_run(rows))
        rows[1]=line("au bord de la mer",135,9)
        self.assertTrue(s._same_run(rows))
        rows[5]=line("Keywords: islands, sand",195,10)
        self.assertFalse(s._same_run(rows))
        rows[5]=line("언덕에 올라간다.",194,7)
        self.assertFalse(s._same_run(rows))

    def test_line_separation(self):
        rows=[line("보고서와 지도 이야기.",90+14*i,9)for i in range(9)]
        rows[1]=line("The old city",104,8.4)
        self.assertTrue(s._same_run(rows))
        rows[3]=line("지도가 일치하지 않았다.",132,9,x=210)
        self.assertFalse(s._same_run(rows))

    def test_expanded_ocr_in_otherwise_identical_text(self):
        a="The last row over the field. "*10
        x=a+"Several new days arrived. "+a
        y=x.replace("days","day")
        self.assertEqual(s._expansion(x,y)[:2],(s.RULES[1],y))
        self.assertIsNone(s._expansion(x,y.replace("arrived","left")))
        self.assertIsNone(s._expansion(y,x))
        self.assertIsNone(s._expansion(y,y))

    def test_unit_and_numeric_changes_do_not_match_word_rule(self):
        v="The last row over the field. "*7
        self.assertIsNone(s._expansion(v+"500 m. "+v,v+"50 m. "+v))
        self.assertIsNone(s._expansion(v+"river zone. "+v,v+"river. "+v))

    def test_ocr_inserts_article_and_changes_noun(self):
        v="The last row over the field. "*7
        x=v+"A map showing a ports remained. "+v
        y=x.replace("a ports","porto")
        self.assertEqual(s._expansion(x,y)[:2],(s.RULES[2],y))
        self.assertIsNone(s._expansion(x,y.replace("porto","port")))
        self.assertIsNone(s._expansion(x,y.replace("porto","other")))


    def test_heading_stroke_requires_an_unchanged_printed_sentence(self):
        opening="|\n오늘은 (어느 마을)을 연구한다."
        actual="오늘은 <어느 마을>을 연구한다."
        self.assertEqual(actual,s._edge_punct(opening,actual))
        self.assertIsNone(s._edge_punct(opening[2:],actual))
        self.assertIsNone(s._edge_punct(opening,actual.replace("마을","도시")))
        self.assertIsNone(s._edge_punct("|\nA | B","A | B"))
        self.assertIsNone(s._edge_punct("| on same line","on same line"))


class ReadOnlyGlyphs(unittest.TestCase):
    def test_positive_and_negative_advances(self):
        ink=("𝛍",41,8,25,(8,17,14,27),"F")
        blank=("𝛍",-1,8,25,(8,17,8,27),"F")
        self.assertTrue(pr._paired([ink,blank],1))
        self.assertFalse(pr._paired([ink,ink],1))
        self.assertFalse(pr._paired([ink,("𝛍",-1,9,25,blank[4],"F")],1))
        self.assertFalse(pr._paired([ink,("𝛍",-1,8,25,ink[4],"F")],1))
        self.assertFalse(pr._paired([ink,("𝛌",-1,8,25,blank[4],"F")],1))

    def test_ocr_disagreement(self):
        before="At night 6. -dB a visible signal."
        after="At night 6.4-dB a visible signal."
        words=[dict(uid="one",readings=[dict(ch="alpha",text=after),dict(ch="beta",text=before)])]
        self.assertEqual(pr._sources(words,before,after),{"alpha":"one"})
        words[0]['readings'][1]["text"]=after.replace("6.4","6.3")
        self.assertEqual(pr._sources(words,before,after),{"alpha":"one"})

    def test_muting_and_nonmutation(self):
        info={"abstract":{"page":1,"value":"Signal 6. -dB at night."}}
        old=deepcopy(info)
        stub=type("Article",(),{"count":1})()
        self.assertEqual(pr.readings(info,stub,disabled=pr.RULES),{})
        self.assertEqual(info,old)

