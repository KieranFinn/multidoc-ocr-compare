"""Small, local counterexamples for the two independent readings."""
import unittest
from copy import deepcopy
from types import SimpleNamespace

from layoutx import printed_geometry as geo, printed_title_bands as tb
from printed import dual_recovery as dual
from printed import print_choice as pc
from printed import complete_terms
from printed import complete_references as citations
from printed import complete_runs
from printed.reference_pages import Flow, key


def line(text,n,size=16,x=80,w=320,font="F"):
    return geo.line([geo.Span(text,size,font,(x,n-size,x+w,n+1),n,0)])


class TitleTests(unittest.TestCase):
    def test_subtitle_before_byline(self):
        head=line("Reading the Weather:",105)
        sub=line("A comparison of coastal basins",130,13)
        author=line("Taylor North*",157,10)
        bands=list(tb.groups([head,sub,author],1,480,680))
        self.assertEqual((head,sub),bands[0].rows)
        self.assertEqual(author,bands[0].after[0])

    def test_never_append_parallel_title(self):
        head=line("산과 강의 지리",111)
        english=line("Mountains and River Basins",134,16)
        self.assertFalse(tb._continues([head],english,490))
        self.assertFalse(tb._continues([english],line("김 하 늘*",150,11),490))

    def test_gap_or_abstract_disallows_continuation(self):
        title=line("Reading the Weather",100)
        self.assertFalse(tb._continues([title],line("another study",193),490))
        self.assertFalse(tb._continues([title],line("Abstract",126),490))

    def test_superscript_after_algorithm_and_inside_formula(self):
        normal=geo.Span("Paths with A",16,"F",(10,90,104,105),104,0)
        star=geo.Span("*",9,"F",(105,89,113,95),98,0)
        self.assertEqual("Paths with A*",tb._row_text(geo.line([normal,star]))[0])
        main=geo.Span("Measurements of CO",16,"F",(10,90,104,105),104,0)
        sub=geo.Span("2",9,"F",(105,92,110,108),107,0)
        self.assertEqual("Measurements of CO₂",tb._row_text(geo.line([main,sub]))[0])
        self.assertEqual("Measurements of CO",tb._row_text(geo.line([main,star]))[0])

    def test_raw_longest_without_defect_evidence_cannot_win(self):
        a={"doc":"sample","title":{"value":"Map of an Estuary"}}
        b=deepcopy(a)
        b["title"]["value"]+="\nTaylor West, Department of Geography"
        _,winner,proof=dual.dual_selection.compete(
            a,b,{"source_boundaries":{"changes":{}}},None,None,{})
        self.assertEqual(a,winner)
        self.assertEqual("A",proof["groups"][0]["selected"])

    def test_unexplained_publication_difference_rejected(self):
        field={"value":"Rainfall Patterns"}
        with self.assertRaises(ValueError):
            dual.project({"doc":"article","title":{"value":"Signed Review"}},
                         {"doc":"article","title":field},
                         {"doc":"article","title":{"value":"Rainfall in Winter"}},
                         {"groups":[{"fields":["title"],"selected":"B"}],"references":[]})


class SelectionTests(unittest.TestCase):
    def test_keyword_apostrophe_and_nested_parentheses(self):
        self.assertEqual(["teacher's work","test (yes, no [first, last])","final term"],
                complete_terms.top_level("teacher's work, test (yes, no [first, last]), final term"))
        for v in ("first, test (open, third","first, second]","first, 'quoted, words', end",
                  "first; second, final","first,,last"):
            self.assertIsNone(complete_terms.top_level(v))

    def test_body_missing_letters_cannot_replace_a_word(self):
        left="ab"*38+"xyz"+"cd"*22
        self.assertTrue(complete_runs._gaps(left,left.replace("xyz","xmyz")))
        self.assertIsNone(complete_runs._gaps(left,left.replace("xyz","xmrz")))
        self.assertIsNone(complete_runs._gaps(left,left+"a"))

    def test_nonempty_roman_protected(self):
        old=[{"name":"백하늘","roman":"Baek Haneul","markers":["1"]}]
        self.assertFalse(pc.putative_addition(old,[dict(old[0],roman="New")]))
        old[0]["roman"]=None
        self.assertFalse(pc.putative_addition(old,[dict(old[0],roman="New",markers=["2"])]))
        self.assertTrue(pc.putative_addition(old,[dict(old[0],roman="Baek Haneul")]))
        self.assertFalse(pc.putative_addition(old,[]))

    def test_pdf_rectangle_and_channel_both_required(self):
        t=line("A complete printed value",101)
        proposal=pc.Offer("rule",{"abstract_en":"complete"},[(1,[t])],[(1,"complete")],"missing",{})
        fake=SimpleNamespace(count=1,reread=lambda n,r:r.text,occurrence=lambda n,s:{})
        def read(locked=(),hard=(),disabled=()):
            return pc.guard(fake,{},proposal,locked=locked,hard=hard,disabled=disabled)
        self.assertEqual("ocr_not_confirmed",read()[1]["reason"])
        fake.occurrence=lambda n,s:{"first":["u"]}
        self.assertTrue(read()[0])
        self.assertFalse(read(locked={"abstract_en"})[0])
        self.assertFalse(read(hard={"abstract_en"})[0])
        self.assertFalse(read(disabled={"rule"})[0])
        fake.reread=lambda n,r:"partial"
        self.assertEqual("outside_physical_rows",read()[1]["reason"])

    def test_ids_are_never_used_to_bridge_different_articles(self):
        with self.assertRaises(ValueError):
            dual.project({"doc":"other"},{"doc":"sample"},{"doc":"sample"},{})

    def test_all_names_unique(self):
        self.assertEqual(len(dual.RULES),len(set(dual.RULES)))


def row(text,n=1):
    return {"uid":"u1","page":n,"raw":text,"confidence":{"source":"layoutx_region"},
            "style":"authoryear","authors_raw":"West, T.","year":"2022",
            "title":"Wind","source":"rain and snow","grammar":"noquote"}


def flow(records,ocr=True):
    def page(n):
        rows=records[n-1]
        return {"columns":[rows],"height":600,"width":450,"stream":key(" ".join(v["text"]for v in rows)),
                "ocr":{"engine":[("item"+str(i),key(v["text"]))for i,v in enumerate(rows)]} if ocr else {}}
    return Flow(len(records),page)


class CitationTests(unittest.TestCase):
    original="West, T. (2022). Wind, rain and snow. Journal of Climate, 8(2), 43-61."

    def test_source_boundary_and_immutable_id(self):
        items=[row(self.original)]
        frozen=deepcopy(items)
        page=flow([[line(self.original,105).record()]])
        raw,selected,log=citations.choose(items,page)
        self.assertEqual("B",log[0]["choice"])
        self.assertEqual("Wind, rain and snow",selected[0]["title"])
        self.assertEqual("Journal of Climate",selected[0]["source"])
        self.assertEqual(items,frozen)
        new=citations.apply(items,selected)
        self.assertEqual("u1",new[0]["uid"])
        self.assertEqual(self.original,new[0]["raw"])
        self.assertEqual({},citations.choose(new,page)[1])
        self.assertEqual({},citations.choose(items,page,disabled={log[0]["rule"]})[1])
        self.assertEqual({},citations.choose(items,page,locked=True)[1])
        with self.assertRaises(ValueError):
            citations.apply(new,selected)

    def test_must_see_unique_text_and_ocr(self):
        record=line(self.original,100).record()
        for evidence in (flow([[record,record]]),flow([[record]],False),flow([[line("unrelated",105).record()]])):
            self.assertFalse(citations.choose([row(self.original)],evidence)[1])

    def test_dotted_locator(self):
        p=citations._imprint("Wind. Journal of Climate 22.4: 91–128.")
        self.assertEqual({"volume":"22","issue":"4","pages":"91–128"},p[1])
        self.assertEqual("Wind. Journal of Climate",p[0])
        self.assertIsNone(citations._imprint("Weather. Report 2019.2: 1-14."))

    def test_annual_report_date_is_not_an_automatic_volume(self):
        self.assertIsNone(citations._imprint("Wind. A report, April 2022, 3-6."))
        self.assertIsNone(citations._imprint("Wind. Reports, 57(2), 2022, 3-6."))

    def test_abbreviated_journal_stays_in_one_piece(self):
        t,j,_=citations._boundary("Wind in the harbour. J. Ocean. Sci")
        self.assertEqual("Wind in the harbour",t)
        self.assertEqual("J. Ocean. Sci",j)

    def test_city_does_not_extend_heading(self):
        for extra in ("London, UK: Publisher.","Boston, MA: Publisher.","4th Edition. New Jersey: Publisher."):
            r=row("West, T. (2022). Winter weather, "+extra)
            r.update(title="Winter weather",source=extra)
            self.assertIsNone(citations._internal(r))

    def test_review_and_duplicate(self):
        item=row(self.original)
        page=flow([[line(self.original,100).record()]])
        for mark in ("source_review","manual","printed_structure"):
            self.assertFalse(citations.choose([dict(item,**{mark:True})],page)[1])
        full=dict(item,title="Wind, rain and snow",source="Journal of Climate",volume="8",pages="43-61",issue="2")
        self.assertFalse(citations.choose([item,full],page)[1])

    def test_paired_controls_are_not_in_source(self):
        self.assertEqual("언어학회",citations._journal("-언어학회\x03"))
        self.assertIsNone(citations._journal("언어\x03학회"))

    def test_no_binding_with_wrong_reference_order(self):
        item=row(self.original)
        same={"doc":"article","references":[item]}
        history={"groups":[],"references":[{"selected":"B","uid":"u1","raw":item["raw"],"index":0}]}
        with self.assertRaises(ValueError):
            dual.project(dict(same,references=[item,dict(item)]),same,same,history)


class AdjoiningRuns(unittest.TestCase):
    def test_only_two_supported_syllables_replace_a_collapsed_character(self):
        from printed.complete_endings import _syllable
        original="이 연구는 지역 주민의 의견을 하나씩 모아 정리하여 살펴볼로써 기존 제안의 한계를 파악했다."
        printed=original.replace("볼로써","봄으로써")
        trailer=" 주민 의견의 차이를 지역별로 검토하는 과정에서 중복되는 응답을 정리했다."*4
        value=original+trailer
        info={"value":printed+trailer,"page":1}
        source={"abstract":{"value":value}}
        art=SimpleNamespace(lines=lambda n:[line(printed,125)],occurrence=lambda *a:{"a":1,"b":2})
        def choices():
            return list(_syllable(source,art,"abstract",value,info))
        self.assertEqual(choices()[0].changes["abstract"]["value"],info["value"])
        art.occurrence=lambda *a:{"a":1}
        self.assertFalse(choices())
        art.occurrence=lambda *a:{"a":1,"b":2}
        info["value"]=printed+trailer+"추가 내용"
        self.assertFalse(choices())

    @staticmethod
    def marked(before,after,n,index="1"):
        return geo.line([geo.Span(before,10,"F",(10,n-10,166,n),n,0),
                         geo.Span(index,5,"F",(166,n-7,169,n-3),n-3,0),
                         geo.Span(after,10,"F",(169,n-10,390,n),n,0)])

    def test_numbered_parent_is_reused_with_two_independent_signatures(self):
        from printed.complete_panels import _medical
        meta=dict(authors=[{"name":"홍진"},{"name":"이봄","affiliation":"소아과학교실"}])
        prior=["가상대학교 의과대학 응급의학교실","소아과학교실"]
        n=self.marked("가상대학교의과대학응급의학교실, ","소아과학교실",154)
        by=line("홍진·이봄",138,11)
        en="Departments of Emergency Medicine and "
        text="Pediatrics, Example University College of Medicine, City"
        art=SimpleNamespace(occurrence=lambda n,s:{"a":["u"],"b":["v"]})
        def choices(last):
            return list(_medical(meta,art,[by,n,last],prior))
        good=choices(self.marked(en,text,188))
        self.assertEqual(good[0].changes["affiliations"][1],"가상대학교 의과대학 소아과학교실")
        self.assertEqual(good[0].changes["authors"][1]["affiliation"],good[0].changes["affiliations"][1])
        self.assertEqual(meta["authors"][1]["affiliation"],"소아과학교실")
        self.assertFalse(choices(self.marked(en,text,188,"2")))
        self.assertFalse(choices(self.marked(en,text+"; Another University",188)))
        self.assertFalse(choices(line(en+"1"+text,188,10)))
        art.occurrence=lambda *a:{"a":1}
        self.assertFalse(choices(self.marked(en,text,188)))

    def test_unrelated_publisher_cannot_extend_an_italic_title(self):
        from printed import reference_clauses as clauses
        base="West, T. (2022). *Clouds and* Rain. Example University Press."
        item=dict(row(base),title="Clouds and",source="Rain")
        outcome=clauses.recover(item)
        self.assertEqual(outcome[1]["title"],"Clouds and Rain")
        self.assertFalse(clauses.recover(dict(item,raw=base.replace("and*","and the sky*"))))
        self.assertFalse(clauses.recover(dict(item,raw=base.replace("Rain.","Vol. 2."))))

    def test_two_halves_of_nested_headline_are_not_separate_fields(self):
        from printed import reference_clauses as clauses
        text='West, T. (2022). "A local forecast, "Heavy rain" in the valley". Evening Journal, April 21st. https://example.org/a'
        item=dict(row(text),title="A local forecast")
        value=clauses.recover(item)
        self.assertEqual(value[1]["title"],'A local forecast, "Heavy rain" in the valley')
        self.assertEqual(value[1]["source"],"Evening Journal")
        self.assertFalse(clauses.recover(dict(item,raw=text.replace('rain"','rain'))))

    def test_reparse_rejects_another_volume_or_pages(self):
        from printed.reference_reprint import _unit
        text="West, T. (2022). 지역건강의 실태와 교육 참여의 관계를 살펴보는 연구. 교육학연구, 8(2), 43-61."
        fields=dict(title="지역건강의 실태와 교육 참가의 관계를 살펴보는 연구",source="교육학연구",
                    volume="8",issue="2",pages="43-61")
        item=dict(row(text.replace("참여","참가")),**fields)
        self.assertTrue(_unit("serial_journal_in_title",item,text,fields))
        self.assertFalse(_unit("serial_journal_in_title",item,text.replace("8(2)","9(2)"),fields))
        self.assertFalse(_unit("serial_journal_in_title",item,text.replace("43-61","43-67"),fields))


    def test_title_number_and_katakana_long_vowel_in_journal(self):
        from printed import reference_frames as frames
        text="西田花(2019), 音の分析(2), 年代別の分析方法と実例, 試験センター紀要 8, 12-31."
        item=dict(row(text),year="2019",authors_raw="西田花",title="音の分析(2)",
                  source="年代別の分析方法と実例",pages="12-31",volume=None)
        expected=frames.recover(item)[1]
        self.assertEqual(expected["title"],"音の分析(2), 年代別の分析方法と実例")
        self.assertEqual(expected["source"],"試験センター紀要")
        self.assertFalse(frames.recover(dict(item,volume="7")))
        self.assertFalse(frames.recover(dict(item,raw=text.replace("紀要","書店"))))
        self.assertFalse(frames.recover(dict(item,raw=text.replace("(2)",""))))

    def test_report_period_requires_delimited_source_and_possible_years(self):
        from printed import reference_frames as frames
        text="West, T. (2022). 현장조사, 2014~2018. 정책연구6, 5-20."
        item=dict(row(text),title="현장조사",source="2014~2018",pages="5-20",volume="6")
        self.assertEqual(frames.recover(item)[1]["title"],"현장조사, 2014~2018")
        self.assertFalse(frames.recover(dict(item,raw=text.replace("2018","2023"))))
        self.assertFalse(frames.recover(dict(item,raw=text.replace("~2018.","."))))
        self.assertFalse(frames.recover(dict(item,raw=text.replace("5-20.","5-22."))))



class RereadBoundaryTests(unittest.TestCase):
    def test_numbered_locator_does_not_override_a_real_title(self):
        from printed import reference_roles as rr
        text="West, T. (2022). A survey of wind and snow. *Journal of Climate, 8*(2), 43-61."
        damaged=dict(row(text),grammar="italic",title="Journal of Climate, 8",pages="43-61")
        v=rr.recover(damaged)
        self.assertEqual("A survey of wind and snow",v[1]["title"])
        self.assertEqual("Journal of Climate",v[1]["source"])
        self.assertFalse(rr.recover(dict(damaged,title="An actual title")))
        self.assertFalse(rr.recover(dict(damaged,volume="9")))
        self.assertFalse(rr.recover(dict(damaged,raw=text.replace("*",""))))

    def test_paired_quotes_do_not_absorb_next_author(self):
        from printed import reference_roles as rr
        raw="김보람(2022), 「도시의 강수 분포 및 하천 수량 연구」, 『기후연구』, 7(3): 21-38."
        damaged=dict(row(raw),title="기후연구",authors_raw="김보람",grammar="quoted",source="『기후연구』")
        result=rr.recover(damaged)
        self.assertEqual(result[1]["title"],"도시의 강수 분포 및 하천 수량 연구")
        self.assertFalse(rr.recover(dict(damaged,raw=raw.replace("」",""))))
        self.assertFalse(rr.recover(dict(damaged,raw=raw+" Park, A. (2021). Next work.")))
        self.assertFalse(rr.recover(dict(damaged,authors_raw="최다정")))

    def test_inner_run_needs_hanging_indent_and_a_second_reading(self):
        from printed.reference_interruptions import from_rows
        first="West, T. (2022). A survey of the differences between"
        second="wind and rain. London: Weather Press."
        item=dict(row(first+" . London: Weather Press."),title="A survey of the differences between",
                  source="London: Weather Press")
        def propose(indent,independent=True):
            return from_rows(flow([[line(first,130,10).record(),line(second,145,10,x=indent).record()]],independent),item)
        self.assertEqual(propose(99)[1]["title"],"A survey of the differences between wind and rain")
        self.assertFalse(propose(80))
        self.assertFalse(propose(99,False))
        item["raw"]=first+" . Oxford: Weather Press."
        self.assertFalse(propose(99))

    def test_separate_qualification_keeps_the_printed_words(self):
        from printed.reference_interruptions import _split_note
        base="Children in rural classrooms"
        self.assertEqual(_split_note(base+" (2nd ed.)"),(base,"(2nd ed.)"))
        self.assertEqual(_split_note(base+" (study 2)"),(base+" (study 2)",""))
        self.assertEqual(_split_note(base+" [Unpublished master's thesis]"),
                         (base,"[Unpublished master's thesis]"))

    def test_partial_journal_with_a_running_head(self):
        from printed.reference_edges import _accepted
        stem="City schools and the introduction of new"
        end="policies. Journal of Education, 9(1), 3-17."
        old=dict(row("West, T. (2022). "+stem),title=stem,source=None)
        result=_accepted(old,stem,stem+" "+end,end,"page")
        self.assertEqual(result[1],stem+" policies")
        self.assertFalse(_accepted(old,stem,stem+" "+end,"Li, Q. (2020). "+end,"page"))
        self.assertFalse(_accepted(dict(old,issue="2"),stem,stem+" "+end,end,"page"))

    def test_line_spelling_requires_two_appearances_and_no_conflicting_print(self):
        from printed.reference_edges import _spacing
        a="도시 설계 전";b="략"
        gap=dict(first=[dict(text=a)],tail=[dict(text=b)])
        title=a+" "+b
        def read(text):
            page=SimpleNamespace(spelling=lambda:{1:text})
            return _spacing(page,{},title,"Weather",gap)
        self.assertEqual(read("전략 등의 계획")[0],title)
        self.assertEqual(read("전략 등의 계획, 전략과 전 략")[0],title)
        self.assertEqual(read("전략 등의 계획, 전략과 방향")[0],"도시 설계 전략")

    def test_continued_keyword_requires_a_close_and_corroborating_readings(self):
        from printed import complete_term_bands as cb
        terms=["Winter","Wind"]
        b1=line("【Key Words: Winter, Wind, Rain in",150,10)
        b2=line("the City】",165,10,x=123)
        art=SimpleNamespace(occurrence=lambda *args:{"X":1,"Y":2})
        def extract(b):
            t="Winter, Wind, Rain in "+b.text
            return cb._boxed(art,4,[b1,b],t,terms)
        self.assertEqual(extract(b2).changes["keywords_en"][-1],"Rain in the City")
        self.assertFalse(extract(line("the City",165,10,x=123)))
        art.occurrence=lambda *args:{"X":1}
        self.assertFalse(extract(b2))

    def test_footnote_after_keyword_page_turn_blocks_the_next_article(self):
        from printed import complete_term_bands as cb
        a=line("Keywords: Maps, Rain in",702,10)
        b=line("the Alps, Report on",718,10)
        end=line("Weather, Rivers",80,10)
        stamp=line("접수 및 심사 2021",110,8)
        pg=SimpleNamespace(rect=SimpleNamespace(height=800))
        tail=[end,stamp]
        art=SimpleNamespace(count=2,pdf=[pg,pg],occurrence=lambda *args:{"X":1,"Y":2},lines=lambda n:tail)
        def attempt():
            return cb._turn(art,1,[a,b],"Maps, Rain in the Alps, Report on",
                            ["Maps","Rain in the Alps","Report on"])
        self.assertEqual(attempt().changes["keywords_en"][-2:],["Report on Weather","Rivers"])
        tail[1]=line("The first article",110,8)
        self.assertFalse(attempt())
        tail[:]=[line("Weather, Rivers",80,10,font="alt"),stamp]
        self.assertFalse(attempt())

    def test_snapshot_recheck_requires_physical_and_rerun_consensus(self):
        rows=[line("Key words",200,9,x=5,w=64),line("Weather, Rivers, Rainfall",200,9,x=80)]
        art=SimpleNamespace(count=1,lines=lambda n:rows,occurrence=lambda *args:{"R":1,"N":2},
                            reread=lambda n,t:t.text)
        stable={"keywords_en":["Weather","Rivers","Rainfal"]}
        good={"keywords_en":["Weather","Rivers","Rainfall"]}
        bad={"keywords_en":["Weather","Rivers","Rainfalls"]}
        self.assertEqual(dual.snapshot_terms(stable,good,art)[1],good)
        self.assertFalse(dual.snapshot_terms(stable,bad,art)[1])
        self.assertFalse(dual.snapshot_terms(stable,good,art,hard={"keywords_en"})[1])
        self.assertFalse(dual.snapshot_terms(stable,good,art,disabled={"term_after_isolated_label"})[1])
        self.assertFalse(dual.snapshot_terms(good,good,art)[1])


class EmploymentBoundaryTests(unittest.TestCase):
    def setUp(self):
        from printed import complete_credits
        self.cc=complete_credits
        self.art=SimpleNamespace(pdf=[SimpleNamespace(rect=SimpleNamespace(height=800))],
                    occurrence=lambda n,t:{"one":True,"two":True},count=5)

    def test_each_person_must_own_the_mail_before_the_company(self):
        rows=[line("* Adele West(제1저자, west@example.org)",600,10),line("Snow Studies College",615,10,x=95),
              line("** Ralph North(교신저자, north@example.org)",630,10),line("Das Institut",645,10,x=95)]
        aa=[dict(name="Adele West",markers=["*"]),dict(name="Ralph North",markers=["**"])]
        pick=lambda:self.cc._pair({},self.art,rows,["Snow Studies College"],aa)
        self.assertEqual(pick().changes["authors"][1]["affiliation"],"Das Institut")
        aa.reverse()
        self.assertFalse(pick())
        aa.reverse()
        rows[-1]=line("Das Institut",645,10,x=80)
        self.assertFalse(pick())

    def test_second_abbreviated_employer_is_not_an_expansion(self):
        rows=[line("김강 **",110,10),line("* 새별대 기후연구소",600,10),line("** 햇빛대",615,10)]
        aa=[dict(name="박별",markers=["*"]),dict(name="김강",markers=["**"])]
        self.art.units=lambda n:[dict(type="Footnote",main_text="* 새별대 기후연구소 ** 햇빛대")]
        pick=lambda:self.cc._pair({},self.art,rows,["새별대 기후연구소"],aa)
        self.assertFalse(pick())
        rows[0]=line("박별* · 김강**",110,10)
        self.assertEqual(pick().changes["affiliations"],["새별대 기후연구소","햇빛대"])
        self.art.units=lambda n:[]
        self.assertFalse(pick())

    def test_alma_mater_and_current_employer_are_distinct(self):
        rows=[line("최바다 (동쪽대학교)",120,10)]
        tail=[line("* 최바다는 서쪽대학교 국어학과에서 박사학위를 받았으며, 동쪽대학교 산림",680,10),
              line("보호센터 부교수로 재직 중이다.",695,10)]
        self.art.lines=lambda n:tail if n==4 else []
        pick=lambda:self.cc._present(self.art,rows,["동쪽대학교"],[dict(name="최바다",affiliation="동쪽대학교")])
        self.assertEqual(pick().changes["affiliations"],["동쪽대학교 산림보호센터"])
        tail[-1]=line("보호센터 부교수로 재직한 적이 있다.",695,10)
        self.assertFalse(pick())

    def test_authority_requires_both_signature_and_complete_note(self):
        title="한국 강수량의 변화에 관한 최근 연구"
        rows=[line("최 바 다**",150,10),line("** 동쪽대학교 강사. E-mail: sky@example.org",500,10)]
        pick=lambda:self.cc._running(dict(title=dict(value=title)),self.art,rows,["동쪽대학교",title+" 144"],[dict(name="최바다")])
        self.assertEqual(pick().changes["affiliations"],["동쪽대학교"])
        rows[0]=line("최 바 다*",150,10)
        self.assertFalse(pick())

    def test_publisher_credit_cannot_replace_a_contributor(self):
        rows=[line("Louis East is a Professor at Eastern University (email: e@example.org)",560,10),
              line("Maria West is a Lecturer at Western University (email: w@example.org)",575,10),
              line("ISSN 1234-5678 © Test Publisher",590,10),line("Example Journal",605,10)]
        aa=[dict(name="Louis East"),dict(name="Maria West")]
        pick=lambda:self.cc._academic(self.art,rows,["© Test Publisher","Example Journal"],aa)
        self.assertEqual(pick().changes["affiliations"],["Eastern University","Western University"])
        aa.reverse()
        self.assertFalse(pick())

    def test_declaration_is_not_an_employment(self):
        declaration="본 논문은 김강 학위논문을 수정하여 작성한 논문이다."
        rows=[line("* "+declaration,580,10),line("** 해빛대학교 기후학과 교수(단독저자: x@example.org)",595,10)]
        aa=[dict(name="김강")]
        pick=lambda:self.cc._degree(self.art,rows,[declaration,"해빛대학교 기후학과"],aa)
        self.assertEqual(pick().changes["affiliations"],["해빛대학교 기후학과"])
        rows[1]=line("** 해빛대학교 기후학과 교수(단독저자: x@example.org)",650,10)
        self.assertFalse(pick())

    def test_corrupted_parallel_credit_keeps_roman_assignment(self):
        rows=[line("** 햇빛대학교 기후학과 교수 | Professor, Eastern University |",560,10),
              line("Corresponding Author | e@example.org |",575,10)]
        aa=[dict(name="김강",markers=["**"],affiliation="Eastern\x00University")]
        pick=lambda:self.cc._nulls(self.art,rows,["햇빛대학교\x00기후학과"],aa)
        self.assertEqual(pick().changes["authors"][0]["affiliation"],"Eastern University")
        aa[0]["markers"]=["*"]
        self.assertFalse(pick())


    def test_department_must_follow_same_note_and_same_school(self):
        self.art.pdf=[SimpleNamespace(rect=SimpleNamespace(height=720))]
        rows=[line("박별1) (새별대학교)",135,11),line("강산2) (햇빛대학교)",149,11),
              line("< 요 약 >",190,10),line("1) 새별대학교 미래학과 강사",620,9),
              line("2) 햇빛대학교 기후학과 교수 / 교신저자: sky@example.org",634,9)]
        old=["새별대학교","햇빛대학교"]
        people=[dict(name=name,markers=[str(n)+")"],affiliation=school)
                for n,(name,school) in enumerate(zip(("박별","강산"),old),1)]
        def propose():
            return self.cc.detailed_positions(self.cc.RULES[-1],self.art,rows,old,people)
        new=propose()
        self.assertEqual(new.changes["affiliations"],["새별대학교 미래학과","햇빛대학교 기후학과"])
        rows[3]=line("2) 새별대학교 미래학과 강사",620,9)
        self.assertFalse(propose())
        rows[3]=line("1) 바람대학교 미래학과 강사",620,9)
        self.assertFalse(propose())
        rows[3]=line("1) 새별대학교 미래학과 강사",620,9)
        people.append(dict(name="〈요약〉",affiliation="새별대학교 미래학과"))
        self.assertEqual(len(propose().changes["authors"]),2)
        rows[2]=line("김 강",190,10)
        self.assertFalse(propose())


class SignedHeadingTests(unittest.TestCase):
    def test_nested_books_have_to_balance(self):
        from printed import reference_brackets as rb
        alt="농업 연구 『강과 바람』, 『겨울 산』과 교육"
        printed=alt.replace("『","\uf000").replace("』","\uf000")
        self.assertEqual(rb._private_books(printed,alt),alt)
        self.assertFalse(rb._private_books(printed[:-5],alt))
        self.assertFalse(rb._private_books(printed,alt.replace("강과 바람』","강과 바람")))

    def test_folding_does_not_discard_a_real_space(self):
        from printed import reference_brackets as rb
        lines=[dict(text="겨울 산의 개"),dict(text="발 현장")]
        self.assertEqual(rb._folds(lines,"겨울 산의 개 발 현장","겨울 산의 개발 현장"),"겨울 산의 개발 현장")
        self.assertEqual(rb._folds(lines,"겨울 산의 개 발 현장","겨울 산의 개 발 현장"),"겨울 산의 개 발 현장")

    def test_second_reading_has_to_print_the_same_credit_and_issue(self):
        from printed import reference_brackets as rb
        correct="박하늘, 「시집 『구름』과 저녁 바람의 풍경」, 『산지연구』 제18호, 산지연구회, 2022."
        typo=correct.replace("구름","구릉")
        old=dict(row(typo),authors_raw="박하늘",title="시집 『구릉")
        def match(raw,independent=True):
            item=flow([[line(raw,155,10).record()]])
            o=item.at(1)["ocr"]
            if not independent:o.clear()
            o["other"]=[("x",key(typo))]
            return rb.read_again(item,old,"nested_title_quotes",{"title":"시집 『구릉』과 저녁 바람의 풍경"},typo)
        self.assertEqual(match(correct)[1]["title"],"시집 『구름』과 저녁 바람의 풍경")
        self.assertFalse(match(correct,False))
        self.assertFalse(match(correct.replace("제18","제17")))
        self.assertFalse(match(correct.replace("박하늘","김바다")))
        self.assertFalse(match(correct.replace("구름』","구름")))

    def test_competing_entries_must_be_rejected(self):
        from printed import reference_brackets as rb
        sample="김바다. 2022. “한반도 도시, 경제와 통신.” 『도시연구』제18집, 120-135."
        old=sample.replace("통신","통심")
        item=flow([[line(sample,y,10).record()for y in (125,225)]])
        item.at(1)["ocr"]["other"]=[("x",key(old))]
        r=dict(row(old),authors_raw="김바다",title="경제와 통심")
        self.assertFalse(rb.read_again(item,r,"explicit_title_before_imprint",dict(title="한반도 도시, 경제와 통심"),old))
        self.assertEqual(rb._extract(sample,"explicit_title_before_imprint",key("김바다 2022"),key("도시연구 제18집 120-135"))[1],
                         "한반도 도시, 경제와 통신")


    def test_translator_does_not_become_part_of_book_title(self):
        from printed import reference_brackets as rb
        first="박하늘. (2022). 지리학: 해변의 산"
        a="림조사와 바닷가의 변화. (김";b="바다 역). 인천: 가람출판사."
        r=dict(row(first),title="지리학: 해변의 산",authors_raw="박하늘",source=None)
        group=[line(s,100+i*15,10,x=80 if not i else 98).record()for i,s in enumerate([first,a,b])]
        item=flow([group]);ch=item.at(1)["ocr"]
        for name in ["A","B"]:ch[name]=[("u1",key(first+a+b))]
        proof=dict(first_page=1,last_page=1,style="row",first=group[:1],tail=group[1:],
                   ocr_first=item.ocr(1,key(first)),full_text=first+" "+a+" "+b,ocr_tail={})
        fn=lambda:rb.translated_book(item,r,{"source":"인천: 가람출판사"},proof)
        q=fn()
        self.assertEqual(q[1]["title"],"지리학: 해변의 산림조사와 바닷가의 변화")
        self.assertEqual(q[2]["separate_note"],"(김바다 역)")
        group[-1]["text"]=b.replace("역","씀")
        self.assertFalse(fn())



class FaceTests(unittest.TestCase):
    def setup_book(self,title,pub,old,credit="West, T. (2022).",joined=True):
        from printed import reference_style as st
        raw=" ".join((credit,title,pub)).strip()
        record=dict(row(raw),title=old,source=None)
        item=flow([[line(raw,144,10).record()]])
        item.at(1)["ocr"]["foreign"]=[("u1",key(raw))]
        spans=[[s,f,"Slanted"if f else"Upright",[]]for s,f in (
                 (credit,False),(title,True),(pub,False))if s]
        if joined:item.style_reader=lambda n:spans
        return item,record,spans

    def test_italic_comma_continuation_requires_signed_page_and_ocr(self):
        from printed import reference_style as st
        title="Rain in the valley, snow in the mountains"
        flow0,r,spans=self.setup_book(title,". Meadow Press.","Rain in the valley")
        out=st.read_italic(flow0,r)
        self.assertEqual(out[1],dict(title=title,source="Meadow Press"))
        self.assertFalse(st.part(spans+spans,r))
        self.assertFalse(st.read_italic(flow0,dict(r,year="2021")))
        self.assertFalse(st.read_italic(flow0,dict(r,uid="z2")))
        flow0,r,_=self.setup_book(title,". Meadow Press.","Rain in the valley")
        del flow0.at(1)["ocr"]["engine"]
        self.assertFalse(st.read_italic(flow0,r))

    def test_city_set_in_italics_and_printed_date(self):
        from printed import reference_style as st
        for t,p in [("Rivers of the north. Portville",", Ocean: Bay Press."),
                    ("Rivers of the north, Portville",": Bay Press.")]:
            item,r,_=self.setup_book(t,p,"Rivers of the north")
            self.assertFalse(st.read_italic(item,r))
        item,r,_=self.setup_book("Rivers of the north, a memoir.","Valley: Pasture Press, 2022.",
                                "Rivers of the north","West, T.,")
        self.assertEqual(st.read_italic(item,r)[0],st.NAMES[1])

    def test_imprint_and_edition_ownership(self):
        from printed import reference_style as st
        for source,k in [("Hill Press.",3),("(3rd ed.). Hill Press.",4)]:
            t="The illustrated winter garden."
            item,r,sp=self.setup_book(t,source,t+" "+source)
            x=st.read_italic(item,r)
            self.assertEqual(x[0],st.NAMES[k])
            self.assertEqual(x[1]["source"],source[:-1])
            self.assertFalse(st.read_italic(item,dict(r,publisher="Hill Press")))
            self.assertFalse(st.read_italic(item,dict(r,pages="82-96")))

    def test_no_imprint_and_journal_require_different_boundaries(self):
        from printed import reference_style as st
        item,r,_=self.setup_book("Forecasts for rain, fog, and sleet","","Forecasts for rain")
        self.assertEqual(st.read_italic(item,r)[0],st.NAMES[2])
        q,r,_=self.setup_book("Journal of Rivers, 18","(2), 13-29.","Journal of Rivers",
                       "West, T. (2022). Seasonal patterns in the north.")
        v=st.read_italic(q,r)
        self.assertEqual(v[0],st.NAMES[5])
        self.assertEqual(v[1]["title"],"Seasonal patterns in the north")
        self.assertFalse(st.read_italic(q,dict(r,volume="17")))



class ReopenedAbstract(unittest.TestCase):
    def test_contact_and_keywords_must_be_independently_identifiable(self):
        from printed import complete_foreign as cf
        from unittest.mock import patch
        pg=SimpleNamespace(rect=SimpleNamespace(width=500),get_text=lambda:"Corresponding author West Tokyo lab.contact@publisher.com")
        paper=SimpleNamespace(pdf=[pg,pg],count=2,units=lambda n:[],occurrence=lambda n,s:{"a":[1],"b":[1]})
        previous="Corresponding author West Tokyo lab.contact@publisher.com"
        texts=["This paper compares five different basins across time",
               "and considers the implications of changing land use.",
               "We selected ten landscapes and collected daily samples.",
               "Water levels were restored when wetlands were retained.",
               "The same tendency was found in all of the samples.",
               "The results support the proposed interpretation."]
        text=" ".join(texts)
        rows=[line(t,140+12*i,10)for i,t in enumerate(texts)]
        frame=([SimpleNamespace(heading="Abstract",endpoint="",page=1,rows=rows)],text)
        def call(lead,n):
            with patch.object(cf,"prose_lines",return_value=[line(lead,90,10)]), \
                    patch.object(cf.flow,"_evidence",return_value=(text,{})):
                return cf._tagged(paper,previous,n,"layoutx_header",frame)
        result=call("Key words: Water, Climate",1)
        self.assertEqual(result.changes["abstract_en"]["value"],text)
        self.assertFalse(call("References",1))
        self.assertFalse(call("Key words: Water",2))
        paper.occurrence=lambda n,s:{"one":[1]}
        self.assertFalse(call("Key words: Water",1))

    def test_two_columns_turn_above_left_contact(self):
        from printed import complete_foreign as cf
        from unittest.mock import patch
        paper=SimpleNamespace(pdf=[SimpleNamespace(rect=SimpleNamespace(width=500))],
            occurrence=lambda n,s:{"a":["first"],"b":["first"]})
        start=line("Abstract",154,14,55,100)
        pieces=["An investigation of meadow changes during the spring",
                "using a series of interviews with local residents revealed",
                "that the first blooms appeared before the last frost.",
                "A comparison across sites was used to separate seasonal",
                "trends from other processes. The data indicated that",
                "further work would help clarify the role of rainfall",
                "in accelerating the rate of germination.",
                "These results apply to all the sites studied."]
        left=[line(s,178+i*12,10,55,186)for i,s in enumerate(pieces[:6])]
        right=[line(s,152+i*12,10,276,185)for i,s in enumerate(pieces[6:])]
        keys=line("Key words: rainfall",189,10,276,170)
        note=line("Received: 20 May 2022",273,8,55,150)
        before=" ".join(pieces)
        def call(body,parts):
            with patch.object(cf,"prose_lines",return_value=[start,keys]+parts+[note]):
                return cf._spilled(paper,body+"\nReceived: 20 May 2022\nCorresponding author",)
        self.assertEqual(call(before,left+right).changes["abstract_en"]["value"],before)
        self.assertFalse(call(before,left+right[:1]))
        self.assertFalse(call(before.replace("seasonal","regional"),left+right))
        self.assertFalse(call(before,left+right[::-1]))



class AbstractGlyphs(unittest.TestCase):
    def test_compatibility_letters_need_graphic_evidence(self):
        from printed import complete_glyphs as cg
        ha=[[25,9,42,13,72],[14,20,58,23,116],[20,29,52,51,255],[29,59,41,70,69]]
        self.assertTrue(cg._shape("\uf537",ha))
        self.assertFalse(cg._shape("\uf537",ha[:-1]))
        self.assertFalse(cg._shape("\uf537",ha[:3]+[[8,60,50,70,52]]))
        self.assertFalse(cg._shape("\uf538",ha))
        saek=[[43,9,55,45,163],[5,12,39,36,213],[15,42,24,50,51],[14,55,58,74,198]]
        self.assertTrue(cg._shape("\ue99a",saek))
        self.assertFalse(cg._shape("\ue99a",ha))

    def test_book_bracket_cannot_be_inferred_from_number_alone(self):
        from printed import complete_glyphs as cg
        part=SimpleNamespace(page=1)
        old=r"See $ {^{\P}AB 1234-1:2020} $ and $ {^{\P}AB 1234-2:2021} $."
        b="See 『AB1234-1:2020』 and 『AB1234-2:2021』."
        def parse(u,v):
            doc=SimpleNamespace(units=lambda n:[dict(uid="x",readings=u)])
            return cg._quotes(doc,old,[part],v)
        readings=[dict(ch="x",text=b),dict(ch="y",text=old)]
        self.assertEqual(parse(readings,b)[1],"See 『AB 1234-1:2020』 and 『AB 1234-2:2021』.")
        self.assertFalse(parse(readings[1:],b))
        self.assertFalse(parse(readings,b.replace("2021","2022")))
        self.assertFalse(parse(readings,b.replace("』","")))

    def test_letter_ownership_does_not_allow_a_displaced_character(self):
        from printed import complete_glyphs as cg
        left="이 연구는 강과 산의 환경 변화와 계절성에 주목하며 " * 6
        right="기록된 기상 자료와 환경을 분석하여 변화를 살펴보았다. " * 5
        core="기존의 기록에서 가을비의 이름을 다르게 표기하였다."
        full=left+core+right
        page=SimpleNamespace(get_text=lambda *a:[(0,0,0,0,full)]if a else full)
        paper=SimpleNamespace(pdf=[page],occurrence=lambda n,t:{"scan":["u1"]})
        piece=SimpleNamespace(page=1,rows=[line(core,200,10)])
        mixed=full.replace("가을비","가Zz비")
        self.assertEqual(cg._hangul(paper,mixed,[piece],full)[1],full)
        self.assertFalse(cg._hangul(paper,mixed,[piece],full.replace("강과","강과 긴",1)))
        self.assertFalse(cg._hangul(paper,mixed,[piece,piece],full))
        self.assertFalse(cg._hangul(paper,mixed,[piece],full.replace("가을비","가V비")))



class ClosedPanels(unittest.TestCase):
    @staticmethod
    def panel():
        return SimpleNamespace(pdf=[None],count=1,occurrence=lambda n,s:{"x":["p"],"y":["p"]})

    def test_boxed_terms_require_same_order_and_closing_mark(self):
        from unittest.mock import patch
        from printed import complete_pair_marks as marks
        source=self.panel()
        a=line("【Key words: Harvest, River (East, West),",500,9)
        b=line("Clay, Lakes】",513,9,110)
        def read(first,second,base):
            with patch.object(marks,"prose_lines",return_value=[first,second]):
                return marks._boxed(base,source)
        values=["River (East, West)","Clay","Lakes】"]
        result=read(a,b,values)
        self.assertEqual(result.changes["keywords_en"],["Harvest","River (East, West)","Clay","Lakes"])
        self.assertFalse(read(a,b,["Clay","Sand】"]))
        self.assertFalse(read(a,b,values[:-1]+["Lakes"]))
        self.assertFalse(read(a,line("Clay, Lakes】",560,9),values))
        self.assertFalse(read(a,line("Clay, Lakes】",513,9,font="G"),values))
        source.occurrence=lambda n,s:{"p":["p"]}
        self.assertFalse(read(a,b,values))

    def test_paired_book_in_terms_requires_both_ends_and_ocr(self):
        from printed import complete_pair_marks as marks
        from unittest.mock import patch
        source=self.panel()
        y="The Salt Wind"
        label=line("Keywords: Wind, \uf000The Salt Wind\uf000, Water",510,10)
        other=line("The name of the novel is \uf000The Salt Wind\uf000.",430,10)
        values=["Wind","\uf000The Salt Wind\uf000","Water"]
        def run(rows,witness):
            source.units=lambda n:[dict(uid="v",readings=[dict(ch="scan",text=witness)])]
            with patch.object(marks,"prose_lines",return_value=rows):
                return marks._book_term(source,values)
        full="『"+y+"』"
        self.assertEqual(run([other,label],full+full)[0][1],full)
        self.assertFalse(run([other,label],full))
        self.assertFalse(run([label],full+full))
        self.assertFalse(run([other,label],"『The Salt』"*2))

    def test_raised_markers_must_be_superscripts(self):
        from printed import complete_registers as reg
        def row(size,dy):
            spans=[geo.Span("Jane North",11,"F",(5,89,52,101),100,0),
                   geo.Span("1,2",size,"F",(52,100-dy-size,65,101-dy),100-dy,0)]
            return SimpleNamespace(spans=spans,size=11,baseline=100)
        self.assertEqual(reg._raised([row(6,4)]),["1,2"])
        self.assertEqual(reg._raised([row(6,0)]),[])
        self.assertEqual(reg._raised([row(11,4)]),[])

    def test_merged_institution_never_becomes_two_incomplete_names(self):
        from printed import complete_registers as reg
        address=("1Division of Ecology, West University, City; Departments of 2Zoology and "
                 "3Botany, North Institute, City, Country")
        numbers=list("123")
        rows,index=reg._blocks(address,numbers)
        self.assertEqual(index,{"1":0,"2":1,"3":1})
        self.assertEqual(rows[-1],"Departments of Zoology and Botany, North Institute, City, Country")
        self.assertFalse(reg._blocks(address.replace(" and 3"," 3"),numbers))
        self.assertFalse(reg._blocks(address.replace("3Botany","2Botany"),numbers))
        self.assertFalse(reg._blocks(address.replace("North Institute, City, Country","North"),numbers))

    def test_name_and_role_have_independent_boundaries(self):
        from printed import complete_registers as reg
        case=reg._SIGN.fullmatch("임가람**(바다대학교 지리(연계)학과, 조교수)")
        self.assertEqual(case[1],"임가람")
        self.assertEqual(case[3],"바다대학교 지리(연계)학과")
        self.assertEqual(case[4],"조교수")
        self.assertTrue(reg._closed(case[3]))
        self.assertFalse(reg._closed("지리(연계학과"))
        self.assertFalse(reg._closed("지리)연계(학과"))
        self.assertFalse(reg._SIGN.fullmatch("임가람(바다대학교 지리과 조교수"))
        self.assertFalse(reg._SIGN.fullmatch("조교수)"))



class PrintedEndTests(unittest.TestCase):
    @staticmethod
    def paper(pages,engines=2):
        def fetch(n):
            table=pages[n-1]
            records=[("box"+str(i),key(v["text"]))for i,v in enumerate(table)]
            return dict(columns=[table],height=620,width=440,stream="".join(t for i,t in records),
                        ocr={str(i):records for i in range(engines)})
        return Flow(len(pages),fetch)

    @staticmethod
    def group(*lines,first_y=135):
        return [line(s,first_y+17*i,10,x=88 if i else 70).record() for i,s in enumerate(lines)]

    def test_date_belongs_to_quoted_title(self):
        from printed.reference_outer import recover
        note="나가람. 2022. “강과 도시(1995~2007)의 역사 연구.” 『도시연구』 제15권 2호, 38-51."
        r=dict(row(note),title="~2007)의 역사 연구.”",source="『도시연구』",year="1995",
               authors_raw="나가람",pages="38-51",issue="15")
        panel=self.paper([self.group(note)])
        hit=recover(panel,r)
        self.assertEqual(hit[1]["title"],"강과 도시(1995~2007)의 역사 연구")
        self.assertEqual((hit[1]["volume"],hit[1]["issue"],hit[1]["year"]),("15","2","2022"))
        self.assertFalse(recover(panel,dict(r,authors_raw="이가람")))
        self.assertFalse(recover(panel,dict(r,pages="38-61")))
        self.assertFalse(recover(panel,dict(r,year="1996")))
        self.assertFalse(recover(self.paper([self.group(note)],0),r))

    def test_outer_pair_not_first_inner_pair(self):
        from printed.reference_outer import recover
        note="張三. 2022. 『古籍「山海」傳本考釋』. 南京: 古書出版社."
        r=dict(row(note),authors_raw="張三",title="古籍「山海",source="傳本考釋』. 南京: 古書出版社")
        hit=recover(self.paper([self.group(note)]),r)
        self.assertEqual(hit[1]["title"],"古籍「山海」傳本考釋")
        self.assertEqual(hit[1]["publisher"],"古書出版社")
        bad=note.replace("傳本考釋』","傳本考釋")
        self.assertFalse(recover(self.paper([self.group(bad)]),dict(r,raw=bad)))

    def test_edited_volume_cannot_be_silently_replaced_by_a_chapter(self):
        text="이가람. 2022. “산과 해안의 지리.” 박나무 편, 『지리와 문화』. 서울: 가람."
        r=dict(row(text),authors_raw="이가람",title="지리와 문화",source="박나무 편, 『지리와 문화』. 서울: 가람")
        p=self.paper([self.group(text)])
        proposal,winner,ev=citations.choose([r],p)
        self.assertFalse(winner)
        self.assertEqual("산과 해안의 지리",proposal[0]["title"])
        self.assertEqual("chapter_or_book",ev[0]["reason"])

    def test_geometry_for_printed_glyph_requires_all_rows(self):
        from printed.reference_register import _linegroup,_replace_inside
        band=self.group("West, T. 2022. Winds and ice.","Journal of Winds, 12(5), 4-16.")
        self.assertTrue(_linegroup(band))
        self.assertFalse(_linegroup(band+[line("North, F.",169,10,x=70).record()]))
        self.assertFalse(_linegroup(band+[line("Coastal",201,10,x=88).record()]))
        self.assertEqual(_replace_inside("Mountain wint","mountainwind"),"Mountain wind")
        self.assertFalse(_replace_inside("Plate 328","plate348"))

    def test_hanging_quoted_paper_after_ocr_closed_early(self):
        from printed.reference_galleys import revisit
        a="나가람. 2022. “강과 하구의 지역 특성"
        b="변화와 대응 연구.” 하늘대학교 석사학위 논문."
        r=dict(row(a+"”. "+b),title="강과 하구의 지역 특성",authors_raw="나가람",
               source="변화와 대응 연구.” 하늘대학교 석사학위 논문")
        self.assertEqual(key(revisit(self.paper([self.group(a,b)]),r)[1]["title"]),key("강과 하구의 지역 특성 변화와 대응 연구"))
        self.assertFalse(revisit(self.paper([self.group(a,b)],0),r))
        shifted=[line(a,115,10,x=70).record(),line(b,132,10,x=70).record()]
        self.assertFalse(revisit(self.paper([shifted]),r))

    def test_credit_requires_equal_count(self):
        from printed.reference_galleys import _credit
        people=["이가람","박해진"]
        self.assertEqual(_credit("이가람·박해준","이가람·박해진",people,{})["authors"],["이가람","박해준"])
        self.assertFalse(_credit("김가람·박해준","이가람·박해진",people,{}))
        self.assertFalse(_credit("이가람","이가람·박해진",people,{}))

    def test_retrieval_date_not_url_or_title(self):
        from printed.reference_locator import separate
        a="West, T. (2022). Coastal wind patterns. https://example.org/win"
        b="ds (검색일: 2023/02/12)."
        txt=a+" "+b
        r=dict(row(txt),title=txt.split("(2022). ")[1],source=None)
        page=self.paper([self.group(a,b)])
        hit=separate(page,r)
        self.assertEqual(hit[1]["title"],"Coastal wind patterns")
        self.assertEqual(hit[1]["source"],"https://example.org/winds (검색일: 2023/02/12)")
        self.assertEqual(hit[2]["access_locator"],"https://example.org/winds")
        self.assertFalse(separate(page,dict(r,year="1997")))
        self.assertFalse(separate(page,dict(r,source="Coast")))
        self.assertFalse(separate(self.paper([self.group(a,b)],0),r))
        self.assertFalse(separate(page,dict(r,raw=txt.replace("example.org","different.org"))))

    def test_link_has_one_printed_host_and_no_invented_repair(self):
        from printed.reference_locator import _locator
        self.assertEqual(_locator("https://example.org/ice-r ain")[0],"https://example.org/ice-rain")
        self.assertEqual(_locator("https://example.org/ice (Zugriff am 20.03.2019).")[0],"https://example.org/ice")
        self.assertFalse(_locator("https://example.org/ https://example.net/"))
        self.assertFalse(_locator("https://example.org/ice-"))
        self.assertFalse(_locator("https://example.org/ice (2015"))

    def test_locator_at_top_needs_indent_and_following_byline(self):
        from printed.reference_endmatter import append_range
        a="West, T. (2022). Coastal wind patterns."
        b="Journal of Climate, 8(2),"
        h=self.group(a,b,first_y=522)
        top=line("43-61.",102,10,x=88).record()
        next_row=line("North, S. (2021). Sea ice.",119,10,x=70).record()
        r=dict(row(a+" "+b),title="Coastal wind patterns. Journal of Climate",source="8(2)")
        page=self.paper([h,[top,next_row]])
        hit=append_range(page,r)
        self.assertEqual(hit[1],dict(title="Coastal wind patterns",source="Journal of Climate",
                                     volume="8",issue="2",pages="43-61"))
        self.assertFalse(append_range(self.paper([h,[top,next_row]],1),r))
        self.assertFalse(append_range(self.paper([h,[top]]),r))
        self.assertFalse(append_range(self.paper([h,[top,line("continued",119,10,x=88).record()]]),r))
        self.assertFalse(append_range(self.paper([h,[line("29. North",100,10,x=88).record(),next_row]]),r))
        self.assertFalse(append_range(self.paper([self.group(a,b),[top,next_row]]),r))

    def test_same_word_only_at_actual_wrap(self):
        from printed.reference_wordbreaks import joins
        a="Exposure to wind at different elev"
        b="ations and sites."
        paper=self.paper([self.group(a,b)])
        paper.article_text=lambda:{1:"Various elevations are listed. Higher elevations are colder."}
        paper.words=lambda n:{"scan":[("word","Exposure to wind at different elevations and sites.")]}
        proof=paper.witness(1,a+" "+b)
        x,log=joins(paper,proof,a+" "+b)
        self.assertTrue(x.endswith("different elevations and sites."))
        self.assertEqual(len(log),1)
        self.assertFalse(joins(paper,dict(proof,rows=self.group(a+" "+b)),a+" "+b)[1])
        paper.article_text=lambda:{1:"No matching full word."}
        paper._spelling=None
        paper.word_index=None
        paper.words=lambda n:{}
        self.assertFalse(joins(paper,proof,a+" "+b)[1])

    def test_running_header_before_continuation(self):
        from printed.reference_turns import _aligned
        a=line("Cold mountain regions.",100,10,x=73).record()
        b=line("Spring, 26(2), 22–49.",117,10,x=73).record()
        self.assertTrue(_aligned([a,b],10))
        self.assertFalse(_aligned([a,line("Next chapter",118,10,x=57).record()],10))
        self.assertFalse(_aligned([a,line("Another heading",114,14,x=73).record()],10))

