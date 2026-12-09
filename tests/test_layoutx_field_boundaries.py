from layoutx import abstracts, compare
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
