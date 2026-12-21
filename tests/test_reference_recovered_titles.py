"""Unfilled captions, embedded quotes and dates from overlapping lines."""
from unittest import TestCase
from copy import deepcopy
from printed import reference_blank_slots as blank
from printed import reference_blank_labels as short
from printed import reference_blank_imprints as eng
from printed import reference_terminal_overflow as overflow
from printed.reference_pages import Flow
from tests.test_printed_witnesses import line,page
from tests.test_terminal_complements import row
from printed import complete_references as refs

def band(raw):
    return dict(full_text=raw,page=1,at=1,column=0,ocr={"a":["local1"],"b":["local1"],"c":["local1"]},
                rows=[line(raw,120)],year="2010",start_uid="local1")

def reading(text,dates=3,**value):
    lines=[line("참고문헌",106,176,14),line(text,132)]
    a=[row(1,text,**value)]
    for k,n in enumerate(("최유미","성지훈","김은선","윤수진"),2):
        item=f"{n}, 「물가와 정원의 여름」, 『풍경연구』 제9권 제1호, 2004."
        lines.append(line(item,132+18*(k-1)))
        a.append(row(k,item,authors_raw=n,authors=[n],title="물가와 정원의 여름",source="풍경연구",
            volume="9",issue="1",year="2004"))
    pg=page(lines,dates);pg.update(gutter=None)
    units=[dict(uid="local"+str(k),box=v["box"],type="Text",main_text=v["text"])for k,v in enumerate(lines)]
    f=Flow(1,lambda n:pg,read_units=lambda n:units)
    f.recomposed={1:pg}
    f.spelling=lambda:{1:"\n".join(t["text"]for t in lines)}
    return f,a

class BlankTitleTest(TestCase):
    def test_one_letter_has_a_byline_and_external_imprint(self):
        f,items=reading("서윤. 2013. 『숲』. 인천: 오래된집.",year="2013",authors_raw="서윤",
             authors=["서윤"],source="『숲』. 인천: 오래된집",grammar="ambiguous_quote")
        save=deepcopy(items)
        rule,delta,p=blank.route(f,items)[0]
        self.assertEqual(delta,dict(title="숲",source="인천: 오래된집"))
        self.assertEqual(items,save)
        self.assertEqual(rule,"blank_one_letter")
        self.assertEqual(refs.choose(items,f,disabled={rule})[1],{})
        self.assertEqual(refs.choose(items,f,locked=True)[1],{})
        r=refs.apply(items,refs.choose(items,f)[1])
        self.assertEqual(r[0]["raw"],items[0]["raw"])
        self.assertFalse(blank.route(f,r))
        self.assertEqual(refs.apply(r,refs.choose(r,f)[1]),r)
        for patch in (dict(title="숲"),dict(year="2016"),dict(source_review=True),dict(uid="other")):
            self.assertFalse(blank.route(f,[dict(items[0],**patch)]+items[1:]))

    def test_two_character_title_without_a_complete_imprint_does_not_promote(self):
        original="박정윤. 2007. 『나무』. 부산: 초여름."
        f,a=reading(original,year="2007")
        self.assertEqual(blank.route(f,a)[0][1],dict(title="나무",authors=["박정윤"],authors_raw="박정윤",publisher="부산: 초여름"))
        self.assertFalse(blank.route(*reading(original,1,year="2007")))
        self.assertFalse(blank.route(*reading(original.replace("부산: ",""),year="2007")))
        self.assertFalse(blank.route(*reading(original.replace("』",""),year="2007")))

    def test_press_release_ellipsis_reading_is_available_but_preserves_A(self):
        text="아침일보. 2012. 바람이 불던 밤...연못에서 하늘을 만나다. 보도자료(2012/11/06)."
        f,a=reading(text,authors=["아침일보"],authors_raw="아침일보",year="2012",grammar="noquote")
        raw,selected,review=refs.choose(a,f)
        self.assertEqual(raw[0]["title"],"바람이 불던 밤...연못에서 하늘을 만나다")
        self.assertNotIn(0,selected)
        self.assertEqual(review[0]["reason"],"undelimited_release")
        self.assertEqual(refs.apply(a,selected),a)
        self.assertEqual(refs.choose(a,f,disabled={review[0]["rule"]})[0],{})

    def test_web_release_date_corroborates_year_but_is_not_the_title(self):
        text=("생활통계원. (2022a). 공원통계예측(2019~2050) 보도자료. "
              "https://data.example.org/file?a=1200 76&n=80(배포일자:2022.10.21.).")
        r=row(1,text,authors_raw="생활통계원",authors=["생활통계원"],layout="url",pages="2019-2050",year="2022")
        p=band(text)
        name,x=short.propose(r,p)
        self.assertEqual(name,"blank_dated_web_release")
        self.assertEqual(x,dict(title="공원통계예측(2019~2050)",source="보도자료"))
        self.assertEqual(p["range_inside_book"],"2019-2050")
        self.assertEqual(p["access_locator"],"https://data.example.org/file?a=120076&n=80")
        for edit in (dict(year="2019"),dict(pages="2019-2051"),dict(title="保留"),dict(source_review=True)):
            self.assertIsNone(short.propose(dict(r,**edit),band(text)))
        other=text.replace("일자:2022","일자:2021")
        self.assertIsNone(short.propose(dict(r,raw=other),band(other)))

    def test_year_ending_in_doi_needs_byline_issue_pages(self):
        h="Martin, C., Jones, L., & Rivera, H."
        title="Water and shade in small gardens"
        text=h+" (2016). "+title+". Studies in Design, 8(4), 212-228. https://doi.org/10.0000/example.1986"
        r=row(1,text,authors_raw="Martin",authors=["Martin"],source="Jones",year="1986",pages="212-228",doi="10.0000/example.1986")
        q=band(text)
        name,x=eng.propose(r,q)
        self.assertEqual(name,"blank_doi_suffix_confusion")
        self.assertEqual(x["title"],title)
        self.assertEqual(x["year"],"2016")
        self.assertEqual(len(x["authors"]),3)
        self.assertEqual(x["source"],"Studies in Design")
        self.assertNotIn("doi",x)
        for field in (dict(doi="10.0000/example.1985"),dict(year="1984"),dict(pages="212-229"),dict(source="Other"),dict(title=title)):
            self.assertIsNone(eng.propose(dict(r,**field),band(text)))

    def test_nested_title_ending_before_press_type(self):
        s="문화교육부, “봄 소식: 「정원 이야기」 발표(3.4)” 보도자료, 2010. 3. 4."
        r=row(1,s,authors_raw="문화교육부",year="2010",title="봄 소식: 「정원 이야기",source="발표(3.4)” 보도자료")
        k,x=overflow._nested(None,band(s),r)
        self.assertEqual(k,14)
        self.assertEqual(x,dict(title="봄 소식: 「정원 이야기」 발표(3.4)",source="보도자료"))
        self.assertIsNone(overflow._nested(None,band(s),dict(r,source="보도자료")))
        self.assertIsNone(overflow._nested(None,band(s),dict(r,manual=True)))

    def test_borrowed_series_name_with_private_glyph(self):
        s="송수진, 「문화의 공간에 대한 연구」, 문화연구』, 제9권 2호, 2010."
        p=band(s);x=overflow._alias(p)
        r=row(1,s,authors_raw="송수진, 「문화의 공간에 대한 연구」",year="2010",title="문화연구",volume="9",issue="2")
        k,v=overflow._remark(p,r,x)
        self.assertEqual(k,10)
        self.assertEqual(v["authors_raw"],"송수진")
        self.assertEqual(v["title"],"문화의 공간에 대한 연구")
        self.assertEqual(v["source"],"문화연구")
        self.assertIsNone(overflow._remark(p,dict(r,volume="8"),x))

    def test_inner_date_in_annual(self):
        s="國家硏究院, 1992, 『공공정책통계연보(1990)』."
        r=row(1,s,authors_raw="國家硏究院",authors=["國家硏究院"],year="1990")
        rule,x=short.propose(r,band(s))
        self.assertEqual(rule,"blank_annual_heading")
        self.assertEqual(x,dict(year="1992",title="공공정책통계연보(1990)"))
        self.assertIsNone(short.propose(dict(r,year="1991"),band(s)))

    def test_angle_brackets_and_internal_comma(self):
        s="박민영(2016). 미술, 공예의 의미와 역사. <예술연구>, 5(3)."
        r=row(1,s,authors_raw="박민영",year="2016",source="공예의 의미와 역사. <예술연구>")
        _,x=eng.propose(r,band(s))
        self.assertEqual(x,dict(title="미술, 공예의 의미와 역사",volume="5",issue="3",source="예술연구"))
        self.assertIsNone(eng.propose(dict(r,volume="8"),band(s)))

