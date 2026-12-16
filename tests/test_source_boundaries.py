"""Synthetic tests use only printed source data, no ODPS records."""

import copy
import tempfile
import unittest
from pathlib import Path

from layoutx import compare as _layout_setup  # noqa: F401 - set up direct-script dependencies
from layoutx import source_boundaries as sb
from layoutx.references import _split_printed_citations


class PrintedFields(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.sentence = "이 논문에서는 한국 지역의 문화와 역사를 함께 살펴보고 두 도시의 차이를 조사하였다. "
        self.text = self.sentence * 4 + "이러한 관점에서 논의를 마무리한다."
        self.front = "국문초록\n" + self.text + "\n주제어 : 하나, 둘, 셋"
        self.body = "This study examines the relationship between regional arts and education. " * 7
        self.tail = (
            "<Abstract>\nA Long Study of Regional Arts\nJin Kim\n(Example University)\n"
            + self.body
            + "\nKeywords : art, education"
        )
        self.meta = {
            "authors": [{"name": "김진", "page": 1}],
            "keywords": ["하나", "둘", "셋"],
            "title_en": {"value": ""},
            "abstract_en": {"value": None},
            "abstract": {"value": self.sentence},
            "pages": {"value": "17-18"},
        }

    def apply(self, pages, disabled=()):
        return sb.reconcile(self.meta, self.folder, "", disabled=disabled, printed=(10, pages, "text"))

    def test_all_disabled(self):
        old = copy.deepcopy(self.meta)
        self.assertFalse(self.apply({1: self.front, 10: self.tail}, sb.RULES)["changes"])
        self.assertEqual(self.meta, old)

    def test_bounded_summary_and_name(self):
        self.apply({1: self.front, 10: self.tail})
        self.assertEqual(self.meta["abstract"]["value"], self.text)
        self.assertEqual(self.meta["authors"][0]["roman"], "Jin Kim")
        self.assertEqual(self.meta["title_en"]["value"], "A Long Study of Regional Arts")
        self.assertEqual(self.meta["abstract_en"]["value"], self.body.strip())
        self.assertFalse(self.apply({1: self.front, 10: self.tail})["changes"])

    def test_bad_reading_order_or_ambiguous_label(self):
        for text in (
            self.front.replace("하나", ","),
            self.front + "\n주제어 : 또",
            self.front.replace("논문", "교신저자"),
            self.front.replace("지역", "지\ufffd역"),
            self.front.replace("한국 지역", "한국 , , , , 지역"),
        ):
            self.assertIsNone(sb._summary(text))

    def test_no_overwrite_manual(self):
        self.meta["abstract"]["confidence"] = {"source": "odps_manual"}
        self.apply({1: self.front})
        self.assertEqual(self.meta["abstract"]["value"], self.sentence)

    def test_repeated_title_is_not_abstract_content(self):
        title = "지역 문화의 변화에 관한 연구"
        self.meta["title"] = {"value": title}
        self.meta["abstract"]["value"] = self.text
        front = "국문초록\n" + title + "\n" + self.text + "\n주제어 : 하나, 둘, 셋"
        self.apply({1: front})
        self.assertEqual(self.meta["abstract"]["value"], self.text)
        self.meta["abstract"]["value"] = "다른 문장으로만 구성된 짧은 요약이다."
        self.apply({1: front})
        self.assertEqual(self.meta["abstract"]["value"], "다른 문장으로만 구성된 짧은 요약이다.")

    def test_matching_front_and_tail_title_reject_prose_title(self):
        self.meta["title"] = {"value": "A Long Study of Regional Arts"}
        self.meta["title_en"] = {
            "value": "Earlier results explain another section in detail. " * 2,
            "page": 3,
        }
        self.apply({1: self.front, 10: self.tail})
        self.assertEqual(self.meta["title_en"]["value"], "A Long Study of Regional Arts")
        self.meta["title"]["value"] = "A Different Printed Title"
        self.meta["title_en"] = {
            "value": "Earlier results explain another section in detail. " * 2,
            "page": 3,
        }
        self.apply({1: self.front, 10: self.tail})
        self.assertTrue(self.meta["title_en"]["value"].startswith("Earlier results"))

    def test_two_page_summary(self):
        pages = {
            1: "국문요약\n" + self.sentence * 3 + "\n* 소속 name@example.com",
            2: "32 14호\n" + self.sentence + "\n주제어 하나, 둘",
        }
        self.apply(pages)
        self.assertEqual(self.meta["abstract"]["value"].strip(), (self.sentence * 4).strip())
        pages[2] = pages[2].replace("32 14호", "Unrelated text")
        self.assertIsNone(sb._continued(pages))

    def test_ambiguous_name_groups(self):
        for name in ["Lee, James\n(Example Foundation\nJin Kim", "Sam Lee·Jae Park\nJin Kim"]:
            self.assertIsNone(sb._tail(self.tail.replace("Jin Kim", name)))
        self.meta["authors"] = [{"name": "박진"}]
        self.apply({10: self.tail})
        self.assertNotIn("roman", self.meta["authors"][0])

    def test_partial_english_paragraph_is_not_an_abstract(self):
        old = "Regional activities have a long local history. " + self.body
        self.assertFalse(
            list(sb._bounded_english({1: "John Doe*\nAbstract\n" + old + "\nKeywords: one,two"}, old))
        )

    def test_front_terms_never_shorten_real_institution(self):
        self.assertIsNone(sb._terms(" : 하나, 둘, 지역", ["하나", "둘", "지역대학교"]))
        self.assertEqual(sb._terms(" : 하나, 둘, 교육", ["하나", "둘", "교욕"]), ["하나", "둘", "교육"])

    def test_folio_requires_body_and_both_ends(self):
        pages = {i: f"{i + 35} 14호\n" + self.text for i in (2, 3, 4, 8, 9, 10)}
        self.apply(pages)
        self.assertEqual(self.meta["pages"]["value"], "36-45")
        pages[10] = "45 14호"
        self.assertIsNone(sb._folio(10, pages, lambda _: [], "36-44"))
        pages.pop(10)
        self.assertIsNone(sb._folio(10, pages, lambda _: [], "36-44"))

    def test_roster_requires_repetition_and_order(self):
        front = "김진* 하나대학교\n이봄** 둘대학교\n논문요약"
        pages = {3: "초록 ㅁ 김진·이봄 100", 10: "논문 ㅁ 김진·이봄 107"}
        args = [self.meta["authors"], ["하나대학교", "둘대학교"]]
        self.assertEqual(len(sb._roster(front, pages, *args)[0]), 2)
        pages.pop(10)
        self.assertIsNone(sb._roster(front, pages, *args))

    def test_missing_pdf(self):
        self.assertEqual(sb.read_pdf(self.folder / "missing.pdf")[2], "missing_pdf")
        self.assertFalse(sb.reconcile(self.meta, self.folder, self.folder / "missing.pdf")["changes"])

    def test_references_require_two_complete_entries(self):
        a = "홍길동, 『현대 국어 문학 연구』, 학술출판사, 2018."
        b = "김철수, 「교실 속 문학의 활용」, 『교육학연구』, 2021."
        e = {"uid": "u8_9", "page": 9, "text": a + "\n" + b}
        parts, proof = _split_printed_citations([e])
        self.assertEqual([p["text"] for p in parts], [a, b])
        self.assertEqual(proof[0]["uid"], "u8_9")
        for item in [dict(e, num=1), dict(e, text=a + "\n" + b[:-6])]:
            self.assertEqual(_split_printed_citations([item]), ([item], []))

    def test_footnote_marker_and_subtitle_must_meet_byline(self):
        title = "한국 현대 문화의 역사와 논의"
        head = title + "*·** 김진 대학교"
        authors = self.meta["authors"]
        self.assertEqual(sb._printed_front_title(title + "*·", authors, head, self.folder)[0], title)
        self.assertIsNone(
            sb._printed_front_title(title + "*·", authors, head.replace("김진", "김현"), self.folder)
        )
        s = "https://doi.org/10.1000/journal\n한국 현대 문화\n– 역사와 논의\n1)\n김진*"
        self.assertEqual(
            sb._printed_front_title("- 역사와 논의", authors, s, self.folder)[0],
            "한국 현대 문화 – 역사와 논의",
        )

    def test_english_terms_only_drop_exact_byline(self):
        raw = self.tail.replace("Jin Kim", "Kim, Jin").replace("art, education", "art, regional education")
        terms = ["art", "regional education Kim", "Jin (Example University)"]
        self.assertEqual(sb._english_terms(raw, terms)[0], ["art", "regional education"])
        self.assertIsNone(sb._english_terms(raw, ["art", "regional education (Example University)"]))
        self.assertIsNone(sb._english_terms(raw.replace("Kim, Jin", "Kim, Han"), terms))

    def test_bad_pdf_brackets_need_readable_ocr(self):
        path = self.folder / "merged"
        path.mkdir()
        first = "\x02이야기\x03와 문화"
        self.assertIsNone(
            sb._printed_front_title("-이야기\x03와 문화", self.meta["authors"], first, self.folder)
        )
        (path / "page_0.json").write_text(
            '{"channels":{"dots":[{"text":"『이야기』와 문화"}]}}', encoding="utf8"
        )
        result = sb._printed_front_title("-이야기\x03와 문화", self.meta["authors"], first, self.folder)
        self.assertEqual(result[0], "『이야기』와 문화")

    def test_numbered_verso_and_malformed_source(self):
        path = self.folder / "unified"
        path.mkdir()
        (path / "page_0.json").write_text("{}", encoding="utf8")
        self.assertFalse(self.apply({})["changes"])

    def test_similar_title_does_not_select_two_byline_rows(self):
        wrapped = self.tail.replace("Jin Kim", "Yun Lee·Eun Park\nJin Kim")
        self.assertIsNone(sb._tail(wrapped))


class PrintedTitleSuffix(unittest.TestCase):
    def setUp(self):
        self.title = "A Long Study of Regional Arts"
        self.value = self.title + " Jin Kim, Bom Lee"
        self.text = (
            "A Long Study of\nRegional Arts\nJin Kim, Bom Lee\n"
            "Department of Regional Studies, Example University\n"
        )
        self.meta = {"title_en": {"value": self.value, "page": 1}, "affiliations": []}

    def apply(self, disabled=()):
        with tempfile.TemporaryDirectory() as folder:
            return sb.reconcile(self.meta, folder, "", disabled=disabled, printed=(1, {1: self.text}, "text"))

    def test_complete_title_and_independent_byline(self):
        self.assertEqual(sb._printed_title_suffix(self.value, self.text, [])[0], self.title)
        self.apply()
        self.assertEqual(self.meta["title_en"]["value"], self.title)
        self.assertFalse(self.apply()["changes"])

    def test_organization_after_author(self):
        title = "Policy direction for regional emergency care"
        suffix = "Division of Emergency Healthcare, Bureau of Public Health Policy"
        self.meta["title_en"]["value"] = title + " " + suffix
        self.text = title + "\nEun Young Kim\n" + suffix + "\n"
        self.apply()
        self.assertEqual(self.meta["title_en"]["value"], title)

    def test_title_words_and_partial_byline_are_rejected(self):
        for value, text in [
            ("A Study on University Innovation for the Shared Growth of University and Community",
             "A Study on University Innovation for the Shared Growth of University and Community"),
            (self.value, "A Long Study of\nRegional Arts\n"),
            (self.title + " Instructional Leadership and Teacher Efficacy", self.text),
        ]:
            with self.subTest(value=value):
                self.text = text
                self.meta["title_en"]["value"] = value
                old = copy.deepcopy(self.meta)
                self.apply()
                self.assertEqual(self.meta, old)
        self.text = "A Long Study of\nRegional Arts\nJin Kim, Bom Lee\nDepartment of Regional Studies, Example University\n"
        self.meta["title_en"]["value"] = self.value
        old = copy.deepcopy(self.meta)
        self.apply(["printed_title_suffix"])
        self.assertEqual(self.meta, old)


class OrderedNameComparison(unittest.TestCase):
    def test_exact_surname_rotation(self):
        from odps.build_report import compare

        meta = {
            "authors": [
                {"name": "김민수", "roman": "Kim, Min-Soo"},
                {"name": "이정희", "roman": "Junghee Lee"},
            ]
        }
        left = ["Kim, Min-Soo", "Junghee Lee"]
        right = ["Minsoo Kim", "Lee Jung Hee"]
        cell = compare("authors_en", left, right, meta)
        self.assertEqual(cell[0], "format")
        self.assertEqual(cell[6]["kind"], "printed_name_order_v1")
        self.assertEqual(cell[3:5], ["\n".join(left), "\n".join(right)])
        for alternative in (
            right[::-1],
            ["Minsu Kim", right[1]],
            ["Minsoo Gim", right[1]],
            right[:1],
            ["M. Kim", right[1]],
        ):
            self.assertEqual(compare("authors_en", left, alternative, meta)[0], "diff")
        self.assertEqual(compare("authors_en", left, right, {})[0], "diff")

    def test_ambiguous_surname_and_partial_byline(self):
        from odps.build_report import printed_name_order

        for name, roman, other in [
            ("김하늘", "Kim Gim", "Gim Kim"),
            ("최한솔", "Kim Hansol", "Hansol Kim"),
            ("박영", "Young Park", "Park Yung"),
            ("박서진", "Park Seo-Jin", "Jin Seo Park"),
        ]:
            self.assertFalse(
                printed_name_order([roman], [other], {"authors": [{"name": name, "roman": roman}]})
            )
        self.assertFalse(
            printed_name_order(
                ["Min Kim"],
                ["Kim Min"],
                {"authors": [{"name": "김민", "roman": "Min Kim"}, {"name": "이성"}]},
            )
        )

    def test_incremental_comparison_keeps_reviewer_context(self):
        from odps.workbench_sync import _refresh_cell

        old = [
            "diff",
            "author_reordered",
            [],
            "Kim, Min-Soo",
            "Minsoo Kim",
            None,
            {"sourceAudit": {"review": "locked"}},
        ]
        left = {"authors_en": ["Kim, Min-Soo"]}
        right = {"authors_en": ["Minsoo Kim"], "year": 2025}
        meta = {"authors": [{"name": "김민수", "roman": "Kim, Min-Soo"}]}
        self.assertEqual(_refresh_cell("authors_en", old, left, right, meta, {"same", "diff"})[6], old[6])
        unlocked = old[:6]
        updated = _refresh_cell("authors_en", unlocked, left, right, meta, {"same", "diff"})
        self.assertEqual(updated[0], "same")
        self.assertEqual(_refresh_cell("authors_en", updated, left, right, {}, {"same", "diff"})[0], "diff")
        self.assertEqual(
            _refresh_cell("authors_en", unlocked, left, right, {}, {"same", "diff"})[1], "author_reordered"
        )


class BilingualRows(unittest.TestCase):
    def setUp(self):
        self.front = (
            "† Corresponding Author : Jin Kim\n"
            "김진†, Jin Kim\n예시대학교, 미술학과, 교수\nFaculty, Art Department\n"
            "이봄, Bom Lee\n예시대학교, 음악학과, 교수\nFaculty, Music Department\n"
        )
        self.authors = [{"name": "Art Department"}, {"name": "김진"}]

    def test_one_row_one_person(self):
        authors, _ = sb._paired_roster(self.front, self.authors)
        self.assertEqual(
            [(a["name"], a["roman"]) for a in authors], [("김진", "Jin Kim"), ("이봄", "Bom Lee")]
        )
        self.assertIsNone(sb._paired_roster(self.front, authors))
        self.assertEqual(self.authors[0]["name"], "Art Department")

    def test_do_not_drop_unexplained_author(self):
        for name in ("박현", "Jenny Smith"):
            self.assertIsNone(sb._paired_roster(self.front, self.authors + [{"name": name}]))

    def test_disagreement_and_incomplete_rows(self):
        for bad in (
            self.front.replace(" : Jin Kim", " : Jim Kim"),
            self.front.replace("이봄,", "이봄†,"),
            self.front.replace("이봄,", "김진,"),
            self.front.replace("예시대학교, 음악학과, 교수", "Faculty"),
            self.front.replace("†", ""),
        ):
            self.assertIsNone(sb._paired_roster(bad, self.authors))

    def test_contact_block_affiliation(self):
        front = "이봄, 주저자\n㈜도서연구 대표\n(bom@example.net)"
        self.assertEqual(sb._single_organization(front, "", "이봄"), ("㈜도서연구", 1))
        self.assertIsNone(sb._single_organization(front, "", "박현"))
        self.assertIsNone(sb._single_organization(front.replace("@", "."), "", "이봄"))

    def test_affiliation_requires_concordant_full_form(self):
        front = "이봄\n(예시대)\n"
        self.assertEqual(
            sb._single_organization(front, "이봄(교수)\n예시대학교 음악학과\n", "이봄"),
            ("예시대학교 음악학과", -1),
        )
        self.assertIsNone(sb._single_organization(front, "이봄(교수)\n다른대학교 음악학과\n", "이봄"))

    def test_latin_terms_need_their_own_english_section(self):
        for tail, want in [
            ("Abstract\n핵심어 : Music, Arts, Literature", True),
            ("핵심어 : Music, Arts, Literature", False),
            ("Abstract\n핵심어 : Music, Arts, Literature, Theatre", False),
        ]:
            data = {"keywords": ["Music", "Arts", "Literature"], "keywords_en": []}
            with tempfile.TemporaryDirectory() as folder:
                sb.reconcile(data, folder, "", printed=(7, {7: tail}, "text"))
            self.assertEqual(bool(data["keywords_en"]), want)


class AdditionalPrintedBlocks(unittest.TestCase):
    def test_summary_needs_publication_structure_and_old_contamination(self):
        body = "This paper studies the role of reading in early childhood education. " * 8
        front = (
            "ISSN 1234-5678\nReceived April, 2022 Accepted May, 2022 Published June 30, 2022\n"
            "Abstract\n" + body + "\nKey words : reading, children, growth\n정다은, Da Eun Jeong"
        )
        self.assertEqual(sb._published_summary(front, "정다은, University")[0], body.strip())
        self.assertIsNone(sb._published_summary(front, body))
        for wrong in [
            front.replace("ISSN", "Serial"),
            front.replace("Published", "Edited"),
            front.replace("Abstract", "Abstract\nAnother\nAbstract"),
            front.replace("reading", "독서"),
            front.replace("Key words", "Terms"),
            front.replace("reading, children, growth", "reading"),
        ]:
            self.assertIsNone(sb._published_summary(wrong, "정다은, University"))
        with tempfile.TemporaryDirectory() as tmp:
            data = {"abstract_en": {"value": "김진, University"}}
            result = sb.reconcile(
                data, tmp, "", printed=(8, {1: front}, "text"), disabled={"published_summary"}
            )
            self.assertFalse(result["changes"])

    def test_repeated_title_before_contents(self):
        name = "지역 독서 문화의 변화"
        contents = "Ⅰ. 서론\nⅡ. 전통\nⅢ. 결론"
        front = f"가상 학술지\n20\n{name}\n박진*, 김봄**\n{contents}\n요약\n문장"
        old = "I. 서론 II. 전통 III. 결론"
        data = {1: front, 2: name + "\n21", 4: name + "\n23"}
        authors = [{"name": "박진"}]
        self.assertEqual(sb._printed_title_block(old, authors, data)[0], name)
        self.assertIsNone(sb._printed_title_block(old, [{"name": "김봄"}], data))
        self.assertIsNone(sb._printed_title_block(old, authors, {1: front, 2: name}))

    def test_issn_only_when_separate_and_exactly_repeated(self):
        old = "문학 비평 연구를 위한 ISSN 독서 문화 조사"
        front = "문학 비평 연구를 위한\n독서 문화 조사\nISSN 1234-5678\nISSN 9876-5432"
        authors = [{"name": "박진"}]
        good = "문학 비평 연구를 위한 독서 문화 조사"
        self.assertEqual(sb._printed_title_block(old, authors, {1: front, 3: "박진 외, " + good})[0], good)
        self.assertIsNone(sb._printed_title_block(old, authors, {1: front}))
        self.assertIsNone(sb._printed_title_block(old, authors, {1: front, 3: "박진 외, " + old}))

    def test_section_marker_requires_main_and_subtitle(self):
        main = "지역 문화의 변화에 관한 연구"
        sub = "-독서 모임을 중심으로-"
        front = main + "\n" + sub + "\n김봄, 주저자\n예시기관"
        old = "I. 서 론 " + main + sub
        authors = [{"name": "김봄"}]
        self.assertEqual(
            sb._printed_title_block(old, authors, {1: front, 2: "42 " + main})[0], main + " " + sub
        )
        self.assertIsNone(sb._printed_title_block(old, authors, {1: front}))

    def test_one_syllable_fix_never_rewrites_body_or_two_characters(self):
        original = "지역 공공도서관 독서 활동에 관한 연구"
        bad = original.replace("독서", "등서")
        page = original + "*\n김봄**\n논문요약\n내용"
        authors = [{"name": "김봄"}]
        self.assertEqual(sb._printed_title_block(bad, authors, {1: page})[0], original)
        self.assertIsNone(sb._printed_title_block(bad.replace("활동", "활둥"), authors, {1: page}))
        self.assertIsNone(sb._printed_title_block(bad, authors, {1: page.replace("논문요약", "본문")}))
        self.assertIsNone(sb._printed_title_block(bad, authors, {1: page.replace("김봄", "최봄")}))

    def test_two_page_institution_false_positive(self):
        title = "A History of Regional Public Libraries"
        native = "지역 공공도서관 역사"
        org = "(Example Univ.)"
        first = (
            f"<Abstract>\n{title}\nJin Kim\n{org}\n" + "Books and culture are related. " * 10 + "There is a"
        )
        second = (
            native + " / 김진 ║ 31\n" + "connection in the history of libraries. " * 5 + "\nKey Words: a,b,c"
        )

        def get(page, prior=org):
            return sb._tail_continuation({9: first, 10: page}, 10, prior, title, native)

        result = get(second)
        self.assertIn("There is a connection", result[0])
        self.assertNotIn(org, result[0])
        self.assertIsNone(get(second.replace(native, "다른 논문")))
        self.assertIsNone(get(second.replace("Key Words", "Topics")))
        self.assertIsNone(get(second, "A real paragraph."))


class RunningBylineTest(unittest.TestCase):
    def setUp(self):
        self.authors = [{"name": "김가온", "roman": None, "role": "lead"}]
        self.first = "독서 조사* 김가온** 처음대학교\n박봄*** 다음대학교\n논문요약\n내용"
        self.head = "독서 조사 ㅁ 김가온·박봄 "
        self.title = "A Study of Library Use in Spring"
        self.tail = (
            "<Abstract>\n"
            + self.title
            + "\nGaon Kim\n(First University)\nBom Park\n(Second University)\n"
            + "The paper examines library use in local schools. " * 7
        )
        self.pages = {1: self.first, 3: self.head + "13", 7: self.head + "17", 8: self.tail}

    def reconcile(self, disabled=()):
        meta = {
            "authors": copy.deepcopy(self.authors),
            "affiliations": ["처음대학교"],
            "title_en": {"value": self.title},
        }
        with tempfile.TemporaryDirectory() as root:
            audit = sb.reconcile(meta, root, "", printed=(8, self.pages, "text"), disabled=disabled)
        return meta, audit

    def test_add_only_confirmed_rows(self):
        meta, audit = self.reconcile()
        self.assertEqual([a["name"] for a in meta["authors"]], ["김가온", "박봄"])
        self.assertEqual([a["roman"] for a in meta["authors"]], ["Gaon Kim", "Bom Park"])
        self.assertEqual(meta["authors"][0]["role"], "lead")
        self.assertEqual(meta["affiliations"], ["처음대학교", "다음대학교"])
        self.assertEqual(audit["changes"]["authors"]["evidence"]["head_pages"], [3, 7])
        with tempfile.TemporaryDirectory() as root:
            second = sb.reconcile(meta, root, "", printed=(8, self.pages, "text"))
        self.assertFalse(second["changes"])

    def test_missing_or_conflicting_head_is_rejected(self):
        for other in ["다른 내용", self.head + "18", self.head.replace("박봄", "최봄") + "17"]:
            p = dict(self.pages)
            p[7] = other
            self.assertIsNone(sb._running_roster(self.first, p, self.authors))

    def test_markers_and_order_are_mandatory(self):
        for wrong in [
            self.first.replace("***", "**"),
            self.first.replace("박봄", "박여름"),
            self.first.replace("박봄***", "박봄*** 박봄***"),
            self.first.replace("김가온**", "김가온"),
        ]:
            self.assertIsNone(sb._running_roster(wrong, self.pages, self.authors))
        self.assertIsNone(sb._running_roster(self.first, self.pages, [{"name": "최예진"}]))

    def test_named_switches_leave_unrelated_fields_alone(self):
        meta, _ = self.reconcile(["running_names"])
        self.assertEqual([u.get("roman") for u in meta["authors"]], [None, None])
        meta, _ = self.reconcile(["marked_organizations"])
        self.assertEqual(meta["affiliations"], ["처음대학교"])
        meta, _ = self.reconcile(["running_roster", "english_names"])
        self.assertEqual(meta["authors"], self.authors)

    def test_ambiguous_english_roster(self):
        people = self.authors + [{"name": "박봄"}]
        for malformed in [
            self.tail.replace("Bom Park", "Bom Lee"),
            self.tail.replace("Bom Park\n(Second University)", ""),
            self.tail.replace(self.title, "Another Study"),
            self.tail.replace("Bom Park", "Gaon Kim"),
        ]:
            self.assertIsNone(sb._running_names(malformed, self.title, people))
        people[0]["roman"] = "Min Kim"
        self.assertIsNone(sb._running_names(self.tail, self.title, people))

    def test_complete_affiliation_set_must_preserve_existing(self):
        _, proof = sb._running_roster(self.first, self.pages, self.authors)
        self.assertIsNone(sb._marked_organizations(proof["rows"], ["별도학교"]))
        self.assertIsNone(
            sb._marked_organizations(
                [{"following": "처음대학교"}, {"following": "수정할 내용"}], ["처음대학교"]
            )
        )
