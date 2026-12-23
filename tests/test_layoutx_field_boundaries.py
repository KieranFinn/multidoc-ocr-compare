from layoutx import abstracts, compare, references
from layoutx import extract


TITLE = "새로운 학술 제도의 발전과 연구 방법에 관한 분석"
PARA = ("이 논문에서는 학술 연구의 발전을 위해 적용된 제도와 관련 정책을 살펴본다. "
        "연구 자료를 정리하고 여러 지역에서 시행된 정책의 성과를 비교하였다.")
SECOND = ("다음으로 검토 대상인 여러 연구 제도의 성격을 분석하였다. "
          "이러한 분석을 토대로 정책의 특징과 장기적인 발전 방향을 제시하였다.")


def block(uid, page, kind, text, top, bottom, *, left=120, right=880, **extra):
    return dict(uid=uid, page=page, type=kind, main_text=text,
                box=[left, top, right, bottom], **extra)


def page(*blocks):
    return {"w": 1000, "h": 1500, "unified": list(blocks)}


def test_recover_korean_title_from_second_page_and_from_english_title_companion():
    english = "A methodological approach to music education"
    second = dict(page(block("t2", 2, "Section-header", TITLE, 150, 200),
                       block("a2", 2, "Text", "김교수(대학교 교수)", 220, 245),
                       block("b2", 2, "Text", PARA * 2, 280, 420),
                       block("k2", 2, "Text", "주제어: 음악, 교육", 450, 475)), page=2)
    ps = [dict(page(block("t1", 1, "Section-header", english, 150, 200)), page=1), second]
    title, unit, rule = extract.recover_korean_title(ps, english, ps[0]["unified"][0], english)
    assert (title, unit["uid"], rule) == (TITLE, "t2", "second_page_korean_front")

    mixed = block("mix", 1, "Text", "Se-Hwan Yoon, Kwang-Su Ryu*\nDepartment of Physics Education, Korea National University of Education\n" + TITLE, 230, 340,
                  members={"dots": [{"cat": "Section-header", "text": TITLE}]})
    ps = [dict(page(block("t1", 1, "Section-header", english, 150, 200), mixed), page=1)]
    title, unit, rule = extract.recover_korean_title(ps, english, ps[0]["unified"][0], english)
    assert (title, unit["uid"], rule) == (TITLE, "mix", "english_then_korean_title")


def test_second_page_korean_abstract_accepts_marked_and_unlabelled_regions():
    for marked in (True, False):
        body = ("본 연구는 음악 교육의 방법론을 분석하고 실제 수업에 적용하였다. "
                "연구 결과는 학생의 음악적 이해와 수업 참여가 향상되었음을 보여준다.") * 2
        units = [block("t2", 2, "Section-header", TITLE, 150, 200),
                 block("a2", 2, "Text", "김교수(대학교 교수)", 220, 245)]
        if marked:
            units.append(block("h2", 2, "Section-header", "## 요 약", 270, 295))
        units.extend([block("b2", 2, "Text", body, 310, 450),
                      block("k2", 2, "Text", "주제어: 음악, 교육", 480, 505),
                      block("s2", 2, "Section-header", "I. 서론", 540, 565)])
        result = abstracts._second_page_korean_abstract(
            {0: page(), 1: page(*units)}, {"value": TITLE, "page": 2, "uid": "t2"})
        assert result["value"] == body
        assert result["page"] == 2
        assert "b2" in result["confidence"]["body_uids"]


def test_second_page_marked_abstract_keeps_all_paragraphs_until_keywords():
    opening = "본 연구는 교육 현장의 음악 수업이 학생들에 미치는 영향을 분석하였다. " * 3
    results = "연구 결과, 참여 학생의 음악적 자신감과 창작 능력에 유의미한 개선이 나타났다. " * 3
    conclusion = "이를 통해 음악 교육의 교수 방법을 개선할 수 있는 구체적인 실천 방향을 제안한다."
    content = "\n".join((opening.strip(), results.strip(), conclusion))
    second = page(block("t2", 2, "Section-header", TITLE, 150, 200),
                  block("h2", 2, "Text", "요 약\n" + content, 250, 630),
                  block("k2", 2, "Text", "주제어: 음악, 교육", 660, 688),
                  block("s2", 2, "Section-header", "I. 서론", 750, 778))
    abstract = abstracts._second_page_korean_abstract({0: page(), 1: second},
                                                      {"value": TITLE, "uid": "t2"})
    assert abstract["value"] == content


def test_korean_title_uses_independent_corroboration_in_mixed_byline_block():
    english = "A methodological approach to music education"
    correct = "2015 개정 교육과정 중학교 기술교과 로봇 체험활동과제 개발"
    incorrect = correct.replace("로봇", "로见")
    lead = block("en", 1, "Section-header", english, 120, 180)
    mixed = block("ko", 1, "Text", correct, 200, 310, members={
        "dots": [{"cat": "Section-header", "text": incorrect}],
        "paddle": [{"cat": "Section-header", "text": correct}],
        "mineru": [{"cat": "Text", "text": "University of Education\n" + correct}],
    })
    assert extract.recover_korean_title([page(lead, mixed)], english, lead, english)[0] == correct


def test_second_page_front_rules_exclude_abstract_from_title_and_keep_year_opening():
    english = "A study of lifelong music education"
    body = "2015 음악과 교육과정을 기준으로 본 연구는 학생의 음악 활동을 분석하였다. " + PARA * 2
    second = dict(page(block("t2", 2, "Section-header", TITLE, 150, 200),
                       block("h2", 2, "Section-header", "요 약\n" + body, 500, 680),
                       block("s2", 2, "Section-header", "I. 서론", 720, 745)), page=2)
    ps = [dict(page(block("t1", 1, "Section-header", english, 150, 200)), page=1), second]
    title, unit, rule = extract.recover_korean_title(ps, english, ps[0]["unified"][0], english)
    assert (title, unit["uid"], rule) == (TITLE, "t2", "second_page_korean_front")

    result = abstracts._second_page_korean_abstract(
        {0: ps[0], 1: second}, {"value": TITLE, "page": 1, "uid": "elsewhere"})
    assert result["value"] == body
    assert result["confidence"]["source"] == "layoutx_second_page_korean"


def test_english_tail_replaces_korean_front_abstract(tmp_path):
    import json

    doc = tmp_path / "sample"
    unified = doc / "unified"
    unified.mkdir(parents=True)
    korean = ("본 연구는 최근 법률 개정의 핵심 내용을 비교하여 분석하였다. "
              "각 개정의 배경과 쟁점을 검토하고 우리 법률에 주는 의미를 제시하였다.") * 2
    english = ("This paper examines recent legislative developments and compares the central issues "
               "of the amendments. The analysis explains their implications for future legal reform.") * 2
    first = dict(page(block("h1", 1, "Section-header", "ABSTRACT", 200, 225),
                      block("b1", 1, "Text", korean, 240, 420),
                      block("k1", 1, "Text", "주제어: 법률, 개정", 450, 475)), page=1)
    last = dict(page(block("h2", 2, "Section-header", "## ABSTRACT", 200, 225),
                     block("b2", 2, "Text", english, 240, 420),
                     block("k2", 2, "Text", "Keywords: law, reform", 450, 475)), page=2)
    for index, value in enumerate((first, last)):
        (unified / f"page_{index}.json").write_text(json.dumps(value), encoding="utf-8")
    (doc / "metadata.json").write_text(json.dumps({
        "title": {"value": TITLE, "page": 1, "uid": "title"},
        "title_en": {"value": "Recent legal reforms and comparative implications"},
    }), encoding="utf-8")

    abstracts.extract_abstracts("sample", str(tmp_path))
    result = json.loads((doc / "metadata.json").read_text(encoding="utf-8"))
    assert result["abstract_en"]["value"] == english
    assert result["abstract_en"]["page"] == 2
    assert result["abstract_en"]["confidence"]["selection_rule"] == "english_tail_over_korean_front"


def test_english_tail_recovers_prose_block_before_marked_head():
    english = ("Prostitution for children and juveniles is a serious crime with lasting harm. "
               "This study examines the limits of current law and proposes legislative measures.") * 2
    lead = "Nam Sung Eun*\n* Graduate Student, Department of Law\n" + english
    page2 = page(block("lead", 2, "Text", lead, 200, 390),
                 block("head", 2, "Section-header", "ABSTRACT", 430, 455))
    result = abstracts._english_before_tail_head({0: page(), 1: page2}, page2["unified"][1])
    assert result["value"] == english
    assert result["confidence"]["body_uids"] == ["lead"]


def test_reference_geometry_keeps_dense_blocks_and_short_entries():
    header = block("head", 1, "Section-header", "참고문헌", 175, 205, left=453, right=553)
    dense = block("dense", 1, "Text", "김사영(1996), 관광학연구 20(1), 221-241.\n김향자(2000), 도시관광진흥방안연구.\n김현주(2020), 한국관광정책 79.\n권오은(2020), 서울대학교 석사학위논문.", 175, 500, left=129, right=772)
    short = block("short", 1, "Text", "대법원 2011. 3. 10. 선고 2009도70 판결.", 520, 545, left=123, right=484)
    pdata = {17: dict(page(header, dense, short), page=18)}
    body = references.first_page_body_uids(pdata, {17}, (17, "head", 175, 205))
    assert body == {}


def test_cyrillic_reference_fallback_accepts_year_and_archive_evidence():
    unit = block("ru", 1, "Text", "", 100, 150, review=False, confidence={"level": "high"})
    blocks = [{"p": 0, "col": 0, "u": unit,
               "t": "Аврорин В. А., Лебедева Е. П., Орочские тексты и словарь, Л.: Наука, 1888.\nСидоров Н. П., “Материалы об орочах”, СФХКМ, Ф.45/1, Л.5."}]
    entries = references._cyrillic_entries(blocks, {0})
    assert len(entries) == 2
    assert entries[0]["text"].startswith("Аврорин")


def test_numbered_reference_fallback_does_not_promote_unnumbered_fragments():
    unit = block("numbered", 1, "Text", "", 100, 150, review=False, confidence={"level": "high"})
    text = ("22. Yorkston E, Turner C, Schuler PJ. Quantifying the effect of a community-based injury prevention program\n"
            "Smith D, Sweeney RL, et al. Injury prevention and control in children. Ann Emerg Med 2001;38:405-14.")
    blocks = [{"p": 0, "col": 0, "u": unit, "t": text}]
    numbered = references._numbered_entries(blocks, {0})
    assert len(numbered) == 1 and numbered[0]["num"] == 22
    assert references._latin_entries(blocks, {0}) == []
    entries = numbered + [dict(numbered[0], num=None, text=numbered[0]["text"].removeprefix("22. "))]
    assert len(references._dedup_entries(entries)) == 1
    docker = references._trim_author_tail({
        "text": "[17] *Docker* [Internet], https://docs.docker.com/\n고 성 재(Seong-Jae Ko)\n[정회원]\n2023년 1월 ~ 현재 : 컨설턴트"})
    assert docker["text"] == "[17] *Docker* [Internet], https://docs.docker.com/"
    assert references.is_valid_reference(docker)
    parts = [{"num": None, "text": "<경향신문>"}, {"num": None, "text": "<세계일보>"}]
    joined = [{"num": None, "text": "현성일(2007). <북한의 국가전략과 파워엘리트>. 서울: 선인.\n<경향신문>\n<세계일보>"}]
    separate = references._dedup_entries(parts + joined)
    assert len(separate) == 3
    assert separate[-1]["text"].endswith("서울: 선인.")


def test_reference_dedup_keeps_different_issuing_organizations_and_wrapped_citations():
    tail = "『2020년도 경영실적보고서』, 2021.3."
    rows = [{"num": None, "text": name + tail, "page": 1, "uid": "bibliography"} for name in
            ("건강보험심사평가원, ", "국립공원공단, ", "_____, ")]
    citation = {"num": 20, "text": "20. 허명순. (2013). 아파트 관리비 결정 요인\n분석과 절감 방안 연구.",
                "page": 1, "uid": "bibliography"}
    duplicate = dict(citation, num=None, text=citation["text"].splitlines()[0], fallback=True)
    assert references._dedup_entries([citation, duplicate, *rows]) == [citation, *rows]
    assert not references.is_valid_reference({"text": "논문 접수 일: 2025년 5월 7일"})
    assert not references.is_valid_reference({"text": "게재 확정 일: 2025년 7월 18일"})
    assert references.is_valid_reference({"text": "홍길동, 『논문 접수 일과 연구윤리』, 교육학회, 2025."})
    for label in ("원고접수일 : 2025. 06. 06.", "수정원고접수일 : 2025. 08. 01.",
                  "윈고접수일 : 2024. 11. 23.", "수정완고접수일 : 2025. 02. 01.",
                  "게재 신청일 : 2023. 11. 07", "수정 제출일 : 2023. 12. 06"):
        assert not references.is_valid_reference({"text": label})
    assert not references.is_valid_reference({"text": "Accepted : 8\x00March,\x002025 3인익명\x00 심사필"})
    assert not references.is_valid_reference({"text": "·1996년:연세대학교 전자계산학과(공학석사)"})
    assert not references.is_valid_reference({"text": "유득규(俞得奎): 대구가톨릭대학교 박사과정을 수료하였다."})


def test_reference_split_recovers_independent_url_entries_before_dedup():
    first = "서울대학교(2022), <서울대학교 중장기발전계획>, 서울, 서울대학교."
    second = "«동아사이언스», <대학의 역할>, <https://www.dongascience.com/news.php?idx=41001>, 2020.10.27."
    third = "«한국대학신문», <생성형 AI 교육>, <https://news.unn.net/news/articleView.html?idxno=551792>, 2023.09.04."
    fourth = "«경희대학교 후마니타스 칼리지», <https://hc.khu.ac.kr/hc_kor/user/contents/view.do?menuNo=4300107>(2023.8.30)"
    joined = {"num": None, "text": "\n".join((first, second, third, fourth)), "page": 25, "uid": "refs"}
    separate = [{"num": None, "text": text, "page": 25, "uid": "refs", "fallback": True}
                for text in (first, second, third, fourth)]
    split = references._split_independent_entries([joined] + separate)
    result = references._dedup_entries(split)
    assert [entry["text"] for entry in result] == [first, second, third, fourth]
    wrapped = {"num": None, "text": "Smith, J. (2020), *A complete reference*.\n<https://example.com/reference>",
               "page": 25, "uid": "refs"}
    assert references._split_independent_entries([wrapped]) == [wrapped]


def test_reference_dedup_does_not_drop_a_different_source_occurrence_by_prefix():
    complete = {"num": None, "text": "홍길동(2024), “완전한 연구 제목”, 『학술지』, 2024.",
                "page": 10, "uid": "left"}
    other = {"num": None, "text": "홍길동(2024), “완전한", "page": 11, "uid": "right", "fallback": True}
    assert references._dedup_entries([complete, other]) == [complete, other]


def test_reference_continuation_requires_number_sequence_and_leading_fragment():
    previous = {"num": 3, "text": "3. 강정구, 마강래. (2017). 지역의 주택가격이 초혼\nJournal of Real Estate Analysis Vol.11, No.2 (July 2025) 59",
                "page": 19, "uid": "left"}
    successor = {"num": 4, "text": "4. 구한민, 김갑성. (2023). 공공임대주택 연구.", "page": 20, "uid": "right"}
    fragment = {"num": None, "text": "시기에 미치는 영향. 한국지역개발학회지, 29(2), 97-110.",
                "page": 20, "uid": "right", "line_no": 0, "fallback": True}
    result = references._merge_numbered_continuations([previous, successor, fragment])
    assert len(result) == 2
    assert result[0]["text"] == "3. 강정구, 마강래. (2017). 지역의 주택가격이 초혼 시기에 미치는 영향. 한국지역개발학회지, 29(2), 97-110."
    trailing = dict(fragment, line_no=4)
    assert len(references._merge_numbered_continuations([previous, successor, trailing])) == 3
    numbered_fragment = dict(fragment, text="4. 구한민, 김갑성. (2023). 독립된 후속 문헌.")
    assert len(references._merge_numbered_continuations([previous, successor, numbered_fragment])) == 3
    assert not references.is_valid_reference({"text": "Journal of Real Estate Analysis Vol.11, No.2 (July 2025) 59"})


def test_reference_abstract_boundary_preserves_citations_above_and_opposite_column():
    heading = block("refs", 1, "Section-header", "참고문헌", 80, 105, left=100, right=300)
    left = block("left", 1, "Text", "김사영(1996). 거점관광개발 연구. 관광학연구, 221-241.", 130, 180, left=100, right=450)
    right = block("right", 1, "Text", "이영희(2020). 도시관광 연구. 관광학연구, 1-25.", 130, 180, left=600, right=950)
    abstract = block("abs", 1, "Text", "<Abstract>", 240, 265, left=100, right=250)
    prose = block("prose", 1, "Text", "This study examines the development of cultural tourism.", 290, 350, left=100, right=450)
    for unit in (heading, left, right, abstract, prose):
        unit.update(review=False, readings=[], confidence={"level": "high"})
    refs = references._reference_blocks({0: page(heading, left, right, abstract, prose)}, {0},
                                        (0, "refs", 80, 105))
    assert {item["uid"] for item in refs} == {"left", "right"}


def test_reference_fallback_merges_cjk_entries_when_latin_entries_exist(tmp_path):
    import json

    doc = tmp_path / "sample"
    unified = doc / "unified"
    unified.mkdir(parents=True)
    units = [
        block("head", 1, "Section-header", "참고문헌", 100, 130,
              review=False, confidence={"level": "high"}),
        block("ko1", 1, "Text", "김사영(1996), 거점관광개발 모형설정 연구, 관광학연구 20(1), 221-241.", 160, 190,
              review=False, confidence={"level": "high"}),
        block("ko2", 1, "Text", "김향자·유지윤(2000), 도시관광진흥방안연구.", 210, 240,
              review=False, confidence={"level": "high"}),
        block("source", 1, "Text", "<경향신문>", 250, 275,
              review=False, confidence={"level": "high"}),
        block("en1", 1, "Text", "Smith, S. L. (1983), *Recreation geography*, Longman Group Limited.", 300, 330,
              review=False, confidence={"level": "high"}),
    ]
    for unit in units:
        unit["readings"] = []
    (unified / "page_0.json").write_text(json.dumps(
        dict(page(*units), page=1, in_ref=True)), encoding="utf-8")
    (doc / "metadata.json").write_text("{}", encoding="utf-8")

    refs, validation = references.extract_references("sample", str(tmp_path))
    assert [ref["raw"] for ref in refs] == [unit["main_text"] for unit in units[1:]]
    assert validation["candidate_entries"] == 4


def test_reference_extraction_trims_submission_dates_before_dedup(tmp_path, monkeypatch):
    import json

    doc = tmp_path / "sample"
    unified = doc / "unified"
    unified.mkdir(parents=True)
    unit = block("ref", 1, "Text", "", 170, 250, review=False, readings=[], confidence={"level": "high"})
    head = block("head", 1, "Section-header", "참고문헌", 100, 130)
    (unified / "page_0.json").write_text(json.dumps(dict(page(head, unit), page=1)), encoding="utf-8")
    (doc / "metadata.json").write_text("{}", encoding="utf-8")
    citation = "XUCHUNHUA. 2018. “시간 관계 연결 어미의 의미 확장에 대한 연구.”"
    record = {"num": None, "text": citation, "page": 1, "uid": "ref", "box": unit["box"],
              "col": 0, "block_review": False, "block_level": "high"}
    joined = dict(record, text=citation + "\n아주대학교 박사학위논문SEPSEP 투고일 : 2024년 1월 2일")
    marker = (0, head["uid"], head["box"][1], head["box"][3])
    monkeypatch.setattr(references, "reference_region", lambda *_, audit=None: ({0}, marker))
    monkeypatch.setattr(references, "_reference_blocks",
                        lambda *_, events=None: [{"u": unit, "p": 0, "t": "", "col": 0}])
    monkeypatch.setattr(references, "_cross_column_first_entry", lambda *_: None)
    monkeypatch.setattr(references.grammar, "_blocks_to_entries", lambda *_: [joined])
    monkeypatch.setattr(references, "_latin_entries", lambda *_: [record])

    records, _ = references.extract_references("sample", str(tmp_path))
    assert [item["raw"] for item in records] == [citation + "\n아주대학교 박사학위논문"]
    joined["text"] = citation + " 원고접수일 : 2025. 06. 06.\n수정원고접수일 : 2025. 08. 01."
    records, _ = references.extract_references("sample", str(tmp_path))
    assert [item["raw"] for item in records] == [citation]
    joined["text"] = citation + " 유득규(俞得奎): 대구가톨릭대학교 박사과정을 수료하였다.\n김춘수(金春洙): 연구교수로 재직 중이다."
    records, _ = references.extract_references("sample", str(tmp_path))
    assert [item["raw"] for item in records] == [citation]


def test_reference_region_stops_at_bracketed_abstract_below_last_citation():
    citation = "김사영(1996). 거점관광개발 모형설정 연구. 관광학연구, 221-241."
    heading = block("refs", 1, "Section-header", "참고문헌", 100, 130)
    entry = block("citation", 1, "Text", citation, 150, 220, review=False, confidence={"level": "high"})
    abstract_heading = block("abs", 1, "Text", "<Abstract>", 260, 285)
    prose = block("prose", 1, "Text", "Ingressive aspect acts as an Imperfective throughout this discussion.", 300, 375)
    refs = references._reference_blocks({0: page(heading, entry, abstract_heading, prose)}, {0},
                                        (0, "refs", 100, 130))
    assert [item["uid"] for item in refs] == ["citation"]
    assert not references.is_valid_reference({"text": "<Abstract>"})
    assert not references.is_valid_reference({"text": "황성은(배재대학교)"})
    assert references.is_valid_reference({"text": "<경향신문>"})


def test_printed_byline_fallback_requires_two_channels_and_keeps_author_identity(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(extract, "ROOT", str(tmp_path))
    title = "A study of the practice of multilingual archival description"
    merged = tmp_path / "sample" / "merged"
    merged.mkdir(parents=True)

    def write_page(readings):
        channels = {}
        for channel, row in readings.items():
            channels[channel] = [
                {"text": title, "cat": "Section-header", "box": [100, 150, 850, 240]},
                {"text": row, "cat": "Text", "box": [150, 280, 800, 315]},
                {"text": "1) Institute for Archival Studies", "cat": "Text",
                 "box": [150, 340, 800, 365]},
                {"text": "Abstract", "cat": "Section-header", "box": [150, 380, 800, 405]},
            ]
        (merged / "page_0.json").write_text(json.dumps({"h": 1000, "channels": channels}),
                                          encoding="utf-8")

    dots = "Min-Kyo Seo¹) · Tae-Hee Kim²)"
    paddle = "Min-Kyo Seo<sup>1)</sup> Tae-Hee Kim<sup>2)</sup>"
    authors = [{"name": "서민교", "role": "first"}, {"name": "김태희", "affiliation": "기관"}]

    write_page({"dots": dots})
    extract.fill_printed_english_byline("sample", [], {"value": title}, authors)
    assert [a.get("roman") for a in authors] == [None, None]

    write_page({"dots": dots, "paddle": paddle})
    reversed_authors = list(reversed([dict(a) for a in authors]))
    extract.fill_printed_english_byline("sample", [], {"value": title}, reversed_authors)
    assert [a.get("roman") for a in reversed_authors] == [None, None]

    extract.fill_printed_english_byline("sample", [], {"value": title}, authors)
    assert [a["roman"] for a in authors] == ["Min-Kyo Seo", "Tae-Hee Kim"]
    assert [(a["name"], a.get("role"), a.get("affiliation")) for a in authors] == [
        ("서민교", "first", None), ("김태희", None, "기관")]
    assert authors[0]["evidence"]["printed_byline"]["channels"] == ["dots", "paddle"]

    authors[0]["roman"] = "Min Kyo Seo"
    extract.fill_printed_english_byline("sample", [], {"value": title}, authors)
    assert [a["roman"] for a in authors] == ["Min Kyo Seo", "Tae-Hee Kim"]


def test_front_fallback_keeps_complete_corroborated_bilingual_authors(tmp_path, monkeypatch):
    import json
    from layoutx import extended

    page = tmp_path / "unified" / "page_0.json"
    page.parent.mkdir()
    page.write_text(json.dumps({"unified": [
        {"type": "Text", "main_text": "La recherche sur les politiques de santé"},
    ]}), encoding="utf-8")
    proof = {"source": "printed_english_title", "channels": ["dots", "paddle"]}
    authors = [
        {"name": "서민교", "roman": "Min-Kyo Seo", "evidence": {"printed_byline": proof}},
        {"name": "김태희", "roman": "Tae-Hee Kim", "evidence": {"printed_byline": proof}},
    ]
    affiliation = [{"value": "Université de Paris"}]
    legacy = [{"name": "Marie Dupont"},
              {"name": "Tae-Hee Kim", "affiliation": "기관", "role": "교신저자"}]
    monkeypatch.setattr(extended.front, "front_doc",
                        lambda *_: {"authors": legacy, "affiliations": affiliation})
    monkeypatch.setattr(extended, "load_audit", lambda *_: {})
    monkeypatch.setattr(extended, "save_audit", lambda *args: None)
    meta = {"title": {"value": "연구 제목"}, "title_en": {"value": "An archival study"},
            "authors": authors}

    result = extended._recover_front_fields("sample", tmp_path, tmp_path, meta, {})
    assert result["authors"] == [authors[0], dict(authors[1], affiliation="기관", role="교신저자")]
    assert result["affiliations"] == affiliation

    for incomplete in (
        [dict(a, evidence={}) for a in authors],
        [authors[0], dict(authors[1], roman=None)],
    ):
        result = extended._recover_front_fields(
            "sample", tmp_path, tmp_path, dict(meta, authors=incomplete), {})
        assert result["authors"] == legacy


def test_keyword_tie_uses_an_unlabelled_reading_in_the_same_row(monkeypatch):
    correct = "현대 문학, 땅거미, 폭력, 애도"
    romanized = "현대 문학, Dang-gu-mi, 폭력, 애도"
    reading = {"w": 1000, "h": 1500, "channels": {
        "dots": [{"box": [80, 500, 640, 524], "text": "핵심어 " + romanized}],
        "mineru": [{"box": [80, 500, 640, 524], "text": "핵심어 " + correct}],
        "paddle": [{"box": [155, 501, 640, 526], "text": correct},
                   {"box": [80, 650, 640, 674], "text": romanized}],
    }}
    monkeypatch.setattr(extract, "_keyword_pages", lambda doc: [reading])
    monkeypatch.setattr(extract, "_printed_keyword_key", lambda *args: None)

    assert extract.channel_keywords("sample") == correct.split(", ")


def test_keywords_ignore_inline_mentions_in_prose(monkeypatch):
    keywords = ["AI리터러시", "팀프로젝트 학습", "간호교육", "의미연결망분석"]
    prose = ("연결중심성과 근접중심성 및 매개중심성에서 ‘질문’, ‘정보’, ‘답변’, "
             "‘생각’, ‘내용’이 핵심적인 역할을 하는 주제어로 확인되었다.")
    other_prose = "‘개인명, 조직명, 장소명에 대한 규칙’을 따른다. 검색에는 주제어 및 장소명을 사용한다."
    cover = {"channels": {ch: [{"text": "주제어 : " + ", ".join(keywords)}]
                          for ch in ("dots", "paddle", "mineru")}}
    body = {"channels": {ch: [{"text": prose}, {"text": other_prose}]
                         for ch in ("dots", "paddle", "mineru")}}
    monkeypatch.setattr(extract, "_keyword_pages", lambda doc: [cover, body])

    assert extract.channel_keywords("sample") == keywords
    assert extract._channel_keyword_candidates("sample", pages=[body]) == []


def test_keywords_keep_a_standalone_trailing_label():
    reading = {"channels": {"dots": [{"text": "기록, 국가 주제어"}]}}
    assert extract._channel_keyword_candidates("sample", pages=[reading]) == [(["기록", "국가"], "dots")]


def test_keyword_pdf_verification_requires_a_whole_labelled_list(tmp_path, monkeypatch):
    import pypdfium2

    complete = "현대 문학, 땅거미, 폭력, 애도"
    document = tmp_path / "uploads" / "sample.pdf"
    document.parent.mkdir()
    document.touch()
    monkeypatch.setattr(extract, "ROOT", str(tmp_path / "out"))

    class PdfPage:
        def get_size(self):
            return 500, 750

        def get_textpage(self):
            return self

        def get_text_bounded(self, **bounds):
            assert bounds["top"] > bounds["bottom"]
            return self.text

        def close(self):
            pass

    class Pdf(list):
        def close(self):
            pass

    original = PdfPage()
    monkeypatch.setattr(pypdfium2, "PdfDocument", lambda filename: Pdf([original]))
    finalists = [(complete.split(", "), "mineru", 0, [80, 500, 640, 524]),
                 (["현대 문학", "Dang-gu-mi", "폭력", "애도"], "dots", 0, [80, 500, 640, 524])]
    label = extract.keyword_label()
    for text in (complete, "핵심어 현대 문학, 땅거미"):
        original.text = text
        assert extract._printed_keyword_key("sample", finalists, [page()], label) is None
    original.text = "핵심어 " + complete
    assert extract._printed_keyword_key("sample", finalists, [page()], label) == extract._keyword_key(finalists[0][0])


def test_english_abstract_excludes_opposite_column_even_when_stitched():
    head = block("head", 1, "Text", "Abstract", 110, 135, left=715, right=795)
    first = "This study compares the results of several experiments on sentence structure."
    second = "The findings show how verb placement changes the meaning of each example."
    continuation = {"role": "head", "pages": [0, 1]}
    reading = {0: page(head, block("first", 1, "Text", first, 200, 340, left=510, right=940),
                       block("refs", 1, "Text", PARA, 250, 300, left=55, right=470,
                             cross_page=continuation),
                       block("second", 1, "Text", second, 345, 465, left=510, right=940,
                             cross_page=continuation))}

    filtered, pages = abstracts._isolate_opposite_column(reading, [0], head)
    text, _ = abstracts._collect_abstract(filtered, pages, head)

    assert text == f"{first}\n{second}"
    assert [b["uid"] for b in reading[0]["unified"]] == ["head", "first", "refs", "second"]


def test_reference_column_keeps_a_publisher_name_split_across_pages():
    refs = "\n".join(f"{author}, 「고전문학 연구」, 『문학연구』14, 학회, 2001."
                     for author in ("장경남", "정병헌", "조현우", "차옥덕"))
    tail = "______, 「주체와 타자의 시각에서 바라본 여성영웅소설」, 『국문학연구』16, 국문학"
    start = block("pre", 1, "Text", tail, 1350, 1420, left=525, right=940)
    left = block("left", 2, "Text", "회, 2007.\n" + refs, 100, 1000, left=70, right=470)
    heading = block("abstract", 2, "Text", "Abstract", 120, 150, left=710, right=810)
    body = block("english", 2, "Text", "This study compares regional literature and explains its contribution to language education.",
                 210, 400, left=510, right=940)
    for unit in (start, left, heading, body):
        unit.update(review=False, confidence={"level": "high"})
    reading = {0: page(start), 1: page(left, heading, body)}

    blocks = references._reference_blocks(reading, {0, 1}, None)

    assert [(b["uid"], b["t"]) for b in blocks] == [("pre", tail + "회, 2007."), ("left", refs)]


def test_title_matched_korean_summary_stops_at_keywords_in_the_same_block():
    reading = {0: page(), 1: page(
        block("head", 2, "Section-header", f"■ 초록 “{TITLE}”", 140, 170),
        block("first", 2, "Text", PARA, 210, 300),
        block("second", 2, "Text", f"{SECOND}\n핵심어: 연구, 제도\n{PARA}", 320, 465))}
    result = abstracts._quoted_korean_tail_abstract(reading, [0, 1], TITLE)
    assert result["value"] == f"{PARA}\n{SECOND}"
    assert result["confidence"]["body_uids"] == ["first", "second"]
    assert abstracts._quoted_korean_tail_abstract(reading, [0, 1], "서로 다른 논문의 새로운 제목입니다") is None


def test_stitched_korean_tail_uses_original_position_and_includes_following_paragraphs():
    start = block("tail", 3, "Text", SECOND, 150, 1390,
                  cross_page={"role": "tail", "pages": [3, 4], "joined": ["tail", "linked"]},
                  members={ch: [{"text": SECOND[:32], "box": [120, 1235, 880, 1390]}]
                           for ch in ("dots", "paddle")})
    reading = {0: page(), 1: page(), 2: page(
        block("head", 3, "Section-header", f'■ 초록 "{TITLE}"', 150, 180),
        block("first", 3, "Text", PARA, 220, 1200), start),
        3: page(block("linked", 4, "Text", SECOND[32:], 150, 220, cross_page={"role": "head"}),
                block("final", 4, "Text", PARA, 240, 330)),
        4: page(block("english", 5, "Page-header", "[ABSTRACT]", 150, 180))}
    result = abstracts._quoted_korean_tail_abstract(reading, list(reading), TITLE)
    assert result["value"] == f"{PARA}\n{SECOND}\n{PARA}"
    assert result["end_page"] == 4
    reading[4] = page()
    assert abstracts._quoted_korean_tail_abstract(reading, list(reading), TITLE) is None


def test_english_summary_reads_final_continuation_and_votes_on_title_words():
    full = "Policy Change and Long-Term Support for Regional Research Projects"
    short = full.replace("Regional ", "")
    author = "Jane Doe *"
    english = (
        "The authors reviewed studies written in several districts and documented the effects "
        "of a recent change in funding rules on regional programmes in their final report."
    )
    last = english.replace("funding rules", "reporting requirements")
    title = block("title", 3, "Text", f"{short}\n{author}", 220, 300,
                  members={"dots": [{"text": full}], "paddle": [{"text": f"{full}\n{author}"}]})
    reading = {0: page(), 1: page(), 2: page(
        block("english", 3, "Page-header", "【ABSTRACT】", 145, 180), title,
        block("opening", 3, "Text", f"{author}\n{english}", 380, 510),
        block("notes", 3, "Text", "* Example University, department of research.", 540, 570)),
        3: page(block("last", 4, "Text", last, 175, 335))}
    result = abstracts.paired_tail_english_region(reading, list(reading), {"end_page": 2})
    assert result[0] == full
    assert result[2]["value"] == f"{english}\n{last}"
    assert result[2]["end_page"] == 4


def test_bilingual_subtitle_and_keyword_repair_need_independent_evidence(monkeypatch):
    subtitle = "주요 연구 제도의 개선을 중심으로"
    english = "A Comparative Study of the Main Research Policies"
    main = block("title", 1, "Section-header", TITLE, 145, 190)
    candidate = block("sub", 1, "Text", f"{subtitle}\n{english}", 195, 260,
                      cross_page={"role": "head", "pages": [1, 1]},
                      members={"dots": [{"text": subtitle}], "paddle": [{"text": subtitle}]})
    p0 = page(main, candidate)
    assert extract._bilingual_korean_subtitle(p0, main, TITLE) == (subtitle, candidate)
    candidate["members"].pop("paddle")
    assert extract._bilingual_korean_subtitle(p0, main, TITLE) is None

    dirty = ["학술 정책", "지역 지원" + subtitle]
    clean = ["학술 정책", "지역 지원"]
    votes = [(clean, "dots")]
    monkeypatch.setattr(extract, "_channel_keyword_candidates", lambda _doc: votes)
    assert extract._drop_keyword_subtitle("sample", dirty, subtitle) == dirty
    votes.append((["학술정책", "지역지원"], "paddle"))
    assert extract._drop_keyword_subtitle("sample", dirty, subtitle) == clean



def test_front_korean_region_keeps_later_prose_with_a_printed_keyword_boundary():
    head = block("head", 1, "Section-header", "국문요약", 150, 180)
    first_text = PARA.replace("학술 연구", "KCI 학술 연구")
    second_text = SECOND.replace("여러 연구", "여러 KCI 연구")
    first = block("first", 1, "Text", first_text, 210, 330)
    second = block("second", 1, "Text", second_text, 360, 480)
    terms = block("terms", 1, "Text", "핵심어: 학술 정책, 지역, 연구 방법", 495, 525)
    pdata = {0: page(head, first, second, terms)}
    assert abstracts._extend_keyword_bounded_front_abstract(pdata, head, first_text, ["first"])[0] == f"{first_text}\n{second_text}"
    pdata[0]["unified"].remove(terms)
    assert abstracts._extend_keyword_bounded_front_abstract(pdata, head, first_text, ["first"])[0] == first_text



def test_english_tail_removes_printed_title_and_byline_from_body():
    title = "A Comparative Review of Public Information and Regional Programmes"
    credit = "Jane Smith (West College) Min-Jun Kim (North University)"
    body = ("This study examines the long-term changes in access to information across districts "
            "and identifies factors associated with successful regional programmes.")
    pdata = {4: page(
        block("label", 5, "Text", f"<Abstract>\n{title}", 140, 205),
        block("byline", 5, "Text", credit, 240, 300, left=515),
        block("paragraph", 5, "Text", body, 330, 460))}
    value = {"page": 5, "from_tail": True, "value": f"{title}\n{credit}\n{body}"}
    result = abstracts._trim_printed_english_tail_lead(pdata, value, "")
    assert result["value"] == body
    assert result["confidence"]["uid_body_start"] == "paragraph"


def test_english_tail_title_and_keywords_can_bound_an_unlabelled_summary():
    title = "A Comparative Review of Public Information and Regional Programmes"
    credit = "Lee, Yujin $ ^{1)} $ · Choi, Jeong-Min $ ^{2)} $"
    body = ("This study examines the long-term changes in access to information across districts "
            "and identifies factors associated with successful regional programmes.")
    terms = block("terms", 5, "Text", "Key Words: policy change, public records", 600, 630)
    pdata = {4: page(
        block("title", 5, "Section-header", title, 140, 205),
        block("byline", 5, "Text", credit, 240, 300),
        block("paragraph", 5, "Text", body, 330, 460), terms)}
    value = {"page": 5, "from_tail": True, "value": f"{credit}\n{body}"}
    result = abstracts._trim_printed_english_tail_lead(pdata, value, title)
    assert result["value"] == body
    pdata[4]["unified"].remove(terms)
    assert abstracts._trim_printed_english_tail_lead(pdata, value, title) is value


def test_english_tail_keeps_real_prose_opening_with_an_institution():
    first = "A university in this region launched several programmes."
    second = ("This study examines the long-term changes in access to information across districts "
              "and identifies factors associated with successful regional programmes.")
    pdata = {4: page(
        block("label", 5, "Text", "<Abstract>", 140, 200),
        block("paragraphs", 5, "Text", f"{first}\n{second}", 240, 460))}
    value = {"page": 5, "from_tail": True, "value": f"{first}\n{second}"}
    assert abstracts._trim_printed_english_tail_lead(pdata, value, None) is value



def test_pdf_verified_korean_affix_repairs_only_the_selected_abstract_block(tmp_path, monkeypatch):
    import pypdfium2
    from types import SimpleNamespace

    opening = "This study investigates a set of grammatical endings such as "
    ending = ". The article analyzes usage in contemporary Korean text."
    wrong = opening + r"\dot{\mathbf{\theta}}-\frac{\alpha}{2}" + ending
    correct = opening + "‘-어지-’" + ending
    area = [80, 130, 880, 600]
    body = dict(uid="body", type="Text", box=area, main_text=wrong,
                readings=[dict(ch="dots", text=correct)])
    pdata = {0: dict(w=1000, h=1200, unified=[body])}
    abstract = dict(value=wrong, confidence={"body_uids": ["body"]})
    path = tmp_path / "paper.pdf"
    path.touch()
    seen = []
    printed = correct

    def text_in_bounds(**bounds):
        seen.append(bounds)
        return printed

    class Pdf:
        def __len__(self):
            return 1

        def __getitem__(self, index):
            text = SimpleNamespace(get_text_bounded=text_in_bounds, close=lambda: None)
            return SimpleNamespace(get_size=lambda: (500, 600), get_textpage=lambda: text,
                                   close=lambda: None)

        def close(self):
            pass

    monkeypatch.setattr(pypdfium2, "PdfDocument", lambda path: Pdf())
    repaired = abstracts._repair_printed_english_affixes(pdata, abstract, path)
    assert repaired["value"] == correct
    assert repaired["confidence"]["ocr_corrections"] == [
        dict(rule="pdf_verified_hangul_affix", page=1, uid="body", box=area, channel="dots")]
    assert seen == [dict(left=38, right=442, bottom=298, top=537)]
    assert abstract["value"] == wrong and body["main_text"] == wrong

    printed = printed.replace("어지", "리")
    assert abstracts._repair_printed_english_affixes(pdata, abstract, path) is abstract
    assert abstracts._repair_printed_english_affixes(pdata, abstract, None) is abstract


def test_real_formula_and_other_edits_are_ineligible_for_ocr_affix_repair():
    key = abstracts._printed_abstract_key
    intro = "This paper explains the formula that is written as "
    end = " and derives practical properties and physical results."
    tex = r"\frac{\alpha}{2}+\dot{\beta}"
    assert not abstracts._only_affixes_replace_math(key(intro + tex + end), key(intro + "α/2+β" + end))
    assert not abstracts._only_affixes_replace_math(
        key(intro + tex + end), key(intro + "‘-어지-’" + end.replace("physical results", "other conclusions")))
