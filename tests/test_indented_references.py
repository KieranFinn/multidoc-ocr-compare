"""References split across panels and supplementary bilingual evidence."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from tests.test_printed_witnesses import line, page, trace
from tests.test_dual_recovery import line as printed
from printed import complete_references as cr
from printed import reference_resets as turn
from printed import reference_continued as signed
from printed import reference_works as works
from printed import print_parallel_panels as panels


def sample(header,tail,by="West, T",raw=None,offset=73,next_no=17,channels=2):
    first=page([line(header,618)])
    second=page([line("Journal of Forests",52,45,8),line(tail,95,offset),
                 line(f"{next_no}. Smith, R. (2019). Solar days at sea.",110)],channels=channels)
    row=dict(title=None,source=None,page=1,uid="u1",style="numbered",raw=raw or header,
             year="2017",authors_raw=by,authors=["West T"],confidence={"source":"layoutx_region"})
    return row,[first,second]


class OrderedPanels(unittest.TestCase):
    a="16. West, T. (2017). Inland trees on the"
    b="eastern hills. Journal of Forests, 5(2), 114-127."

    def test_replaces_a_displaced_tail(self):
        r,p=sample(self.a,self.b,raw=self.a+" sea floor. Marine Notes, 8(2), 93-99.")
        orig=deepcopy(r)
        rule,v,e=turn.revisit(trace(p),[r],0)
        self.assertEqual(turn.NAMES[4],rule)
        self.assertEqual("Inland trees on the eastern hills",v["title"])
        self.assertEqual(("5","2","114-127"),tuple(v[k]for k in ("volume","issue","pages")))
        self.assertEqual((1,2),(e["first_page"],e["last_page"]))
        self.assertNotIn("Solar days",e["full_text"])
        self.assertEqual(r,orig)

    def test_cannot_steal_unindented_or_out_of_sequence_tail(self):
        for kw in [dict(offset=52),dict(next_no=18),dict(channels=1)]:
            r,p=sample(self.a,self.b,**kw)
            self.assertIsNone(turn.revisit(trace(p),[r],0))

    def test_original_record_already_complete(self):
        r,p=sample(self.a,self.b,raw=self.a+" "+self.b)
        self.assertIsNone(turn.revisit(trace(p),[r],0))
        r,p=sample(self.a,self.b)
        self.assertIsNone(turn.revisit(trace(p),[r,deepcopy(r)],0))

    def test_switch_and_protection(self):
        r,p=sample(self.a,self.b,raw=self.a+" unrelated place. Other Journal, 38(1), 83-94.")
        patches,selected,log=cr.choose([r],trace(p))
        self.assertTrue(selected)
        changed=cr.apply([r],selected)
        self.assertEqual(r["raw"],changed[0]["raw"])
        self.assertEqual(r["uid"],changed[0]["uid"])
        self.assertFalse(cr.choose(changed,trace(p))[1])
        self.assertFalse(cr.choose([r],trace(p),disabled=[log[0]["rule"]])[1])
        self.assertFalse(cr.choose([r],trace(p),locked=True)[1])

    def test_page_number_cannot_go_backwards(self):
        a="16. West, T. (2017). Forecasts. Autumn Review, 6, 101-"
        r,p=sample(a,"142.")
        self.assertEqual("101-142",turn.revisit(trace(p),[r],0)[1]["pages"])
        r,p=sample(a,"53.")
        self.assertIsNone(turn.revisit(trace(p),[r],0))

    def test_unexplained_prior_doi_prevents_change(self):
        r,p=sample(self.a,self.b)
        r["doi"]="10.1234/copied"
        self.assertIsNone(turn.revisit(trace(p),[r],0))
        self.assertFalse(turn._footer_doi(r,dict(footer=[],style="column")))

    def test_standalone_author_and_year(self):
        lead="16. West, T. (2017)"
        r,p=sample(lead,"Patterns in a valley. East Journal, 5(4), 25-36.")
        self.assertIsNone(turn.revisit(trace(p),[r],0))
        lead="16. West, T. & North, R. (2017)"
        r,p=sample(lead,"Patterns in a valley. East Journal, 5(4), 25-36.","West, T. & North, R")
        self.assertEqual("Patterns in a valley",turn.revisit(trace(p),[r],0)[1]["title"])

    def test_first_surname_may_represent_a_complete_list(self):
        a="[16] West, T. F., & North, K. (2017)."
        b="Studying late summers. Weather Review, 20(3), 71-80."
        r,p=sample(a,b,"West")
        r["authors"]=["West"]
        rule,v,e=signed.recover(trace(p),[r],0)
        self.assertEqual("Studying late summers",v["title"])
        self.assertEqual(["West T. F","North K"],v["authors"])
        self.assertEqual(2,e["names_confirmed"])
        r["authors_raw"]="East"
        self.assertIsNone(signed.recover(trace(p),[r],0))

    def test_title_after_old_year_does_not_replace_an_existing_title(self):
        a="[16] West, T. F., & North, K. (2017)."
        r,p=sample(a,self.b,"West")
        r.update(authors=["West"],title="Existing statement")
        self.assertIsNone(signed.recover(trace(p),[r],0))
        r.update(title=None,year="2021")
        self.assertIsNone(signed.recover(trace(p),[r],0))

    def test_after_title_requires_source_like_imprint(self):
        a="16. West, T. (2017). Study of the north."
        r,p=sample(a,"Coast Sci. 12(3). 77-81.")
        r.update(title="Study of the north")
        self.assertEqual("Coast Sci",signed.recover(trace(p),[r],0)[1]["source"])
        r,p=sample(a,"North winds in spring.")
        r.update(title="Study of the north")
        self.assertIsNone(signed.recover(trace(p),[r],0))

    def test_chapter_and_container_have_separate_fields(self):
        a="16. West, T. (2017). Reading wind maps. In A. North & B. West (Eds.), Coastal"
        b="Climate (pp. 44-67). City: Forest Press."
        r,p=sample(a,b)
        r.update(title="Reading wind maps")
        rule,v,e=works.recover(trace(p),[r],0)
        self.assertEqual("Reading wind maps",v["title"])
        self.assertEqual("Coastal Climate",v["container_title"])
        self.assertEqual("44-67",v["pages"])
        self.assertEqual("City: Forest Press",v["publisher"])
        r.update(pages="5-8")
        self.assertIsNone(works.recover(trace(p),[r],0))

    def test_chapter_title_is_frozen_when_it_would_break_a_book_reference(self):
        r,p=sample(self.a,self.b)
        r["title"]="Wind and sea"
        proof=dict(ocr_first={"ch":["a"]},ocr_tail={"ch":["b"]},first_page=1)
        fields=dict(title=r["title"],editor="West",container_title=r["title"],source="Wind and sea")
        with patch.object(cr,"_carry",return_value=(works.NAMES[3],fields,proof)):
            self.assertTrue(cr.choose([r],trace(p))[1])
            fields["title"]="Reading wind maps"
            self.assertEqual("chapter_or_book",cr.choose([r],trace(p))[2][0]["reason"])


class AlternatePanels(unittest.TestCase):
    def test_contiguous_small_difference_allowed_only_after_colon(self):
        one=printed("한국의 섬에서 관찰한 계절의 변화:",94,17)
        two=printed("작은 바다와 나무에 관한 연구",117,15)
        self.assertTrue(panels._same_band([one],two,480))
        self.assertFalse(panels._same_band([printed("한국의 섬에서 관찰한 계절의 변화",94,17)],two,480))
        self.assertFalse(panels._same_band([one],printed("영문 초록",205,10),480))
        self.assertFalse(panels._same_band([one],printed("Eastern shores and the winter",117,15),480))

    def test_duplicate_english_only_with_unique_independent_panel(self):
        english="Coastal studies in three southern villages"
        meta={"title":english,"title_en":english,"abstract":"The tide rose slowly. "*20}
        art=SimpleNamespace(count=2,regions={"abstract":[dict(page=1,value="동해 바다에 관한 연구이다. "*30)]})
        out=deepcopy(meta)
        ko=dict(text="한국의 섬과 지리 변화에 관한 연구")
        summ=dict(text="동해 바다에 관한 연구이다. "*30)
        with patch.object(panels,"_read_title",return_value=[ko]),patch.object(panels,"_read_summary",return_value=summ):
            self.assertEqual({"title":ko,"abstract":summ},panels.readings(meta,art))
            self.assertEqual({"abstract":summ},panels.readings(meta,art,disabled=panels.RULES[:1]))
            self.assertEqual({"title":ko},panels.readings(meta,art,disabled=panels.RULES[1:]))
            self.assertFalse(panels.readings(dict(meta,title=ko["text"]),art))
            self.assertEqual(meta,out)
        with patch.object(panels,"_read_title",return_value=[ko,ko]):
            self.assertFalse(panels.readings(meta,art,disabled=panels.RULES[1:]))
