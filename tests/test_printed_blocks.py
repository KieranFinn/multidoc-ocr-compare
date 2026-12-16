"""Counterexamples and whole-rule switches for publication bands."""

import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from layoutx import printed_blocks as pb
from layoutx import source_boundaries as sb
from odps import build_report as br
from odps.workbench_sync import _refresh_cell


def base(**fields):
    meta = {
        k: {"value": None}
        for k in (
            "journal",
            "journal_en",
            "title",
            "title_en",
            "year",
            "volume",
            "issue",
            "pages",
            "abstract",
            "abstract_en",
        )
    }
    meta.update(authors=[], affiliations=[], keywords=[], keywords_en=[], abstain=False)
    for k, v in fields.items():
        meta[k] = {"value": v} if isinstance(meta.get(k), dict) and not isinstance(v, dict) else v
    return meta


def apply(meta, pages, disabled=(), count=8):
    with tempfile.TemporaryDirectory() as root:
        return sb.reconcile(meta, root, "", printed=(count, pages, "text"), disabled=disabled)


def printed_only(meta, pages, units=None, disabled=(), count=8):
    changes = {}

    def change(rule, field, new, page, proof, unit=None):
        if pb.value(meta, field) == new:
            return
        changes[field] = (rule, page, proof)
        meta[field] = {"value": new} if isinstance(meta[field], dict) else new

    pb.reconcile(meta, pages, count, change, changes, set(disabled), units=lambda n: units or [])
    return changes


class PrintedBands(unittest.TestCase):
    def setUp(self):
        self.journal = "학술연구"
        self.interval = "학술연구\n제 9 권 제 2 호 2024년 06월. pp. 125∼132"
        self.local = base(journal=self.journal, volume=9, issue=2, year=2024, pages="1-8")

    def test_printed_range_requires_full_issue_and_length(self):
        for bad in ["제 9", "제 2", "2024", "132", "학술연구"]:
            with self.subTest(token=bad):
                self.assertFalse(
                    apply(
                        copy.deepcopy(self.local),
                        {1: self.interval.replace(bad, bad + "9")},
                    )["changes"]
                )
        self.assertFalse(
            apply(copy.deepcopy(self.local), {1: self.interval}, ["periodical_span"])["changes"]
        )
        self.assertEqual(
            apply(self.local, {1: self.interval})["changes"]["pages"]["rule"],
            "periodical_span",
        )
        self.assertEqual(self.local["pages"]["value"], "125-132")
        self.assertFalse(apply(self.local, {1: self.interval})["changes"])

    def test_seasonal_band_needs_same_acceptance_year(self):
        meta = base(
            journal=self.journal,
            year={"value": 2010, "confidence": {"source": "regex"}},
        )
        pages = {1: "게재확정일: 2025년 8월 9일", 4: "38 ∙ 학술연구(2025년 여름호)"}
        for problem in [
            {1: ""},
            {4: "38 ∙ 학술연구(2024년 여름호)"},
            {6: "40 ∙ 학술연구(2025년 겨울호)"},
        ]:
            self.assertFalse(printed_only(copy.deepcopy(meta), pages | problem))
        self.assertIn("year", printed_only(meta, pages))
        self.assertEqual(meta["year"]["value"], 2025)

    def test_dual_imprint_needs_repeated_issue_and_correct_offset(self):
        journal = "JOURNAL OF REGIONAL ART"
        text = journal + " ISSN: 1234-5678 / 34\nVol. 6, No. 1. JUNE 2020 ⓒ Press 2020"
        pages = {
            1: text,
            2: "48 " + journal + ", JUNE 2020",
            4: "50 " + journal + ", JUNE 2020",
        }
        meta = base(journal=journal, pages="47-54", year=2014)
        self.assertFalse(printed_only(copy.deepcopy(meta), {1: text, 2: pages[2]}))
        self.assertFalse(printed_only(copy.deepcopy(meta), pages | {4: "51 " + journal + ", JUNE 2020"}))
        self.assertEqual(set(printed_only(meta, pages)), {"year", "volume", "issue"})

    def test_doi_alignment_and_leading_zero_folio(self):
        journal = "Journal of the Arts"
        first = (
            journal + " https://doi.org/10.55555/ABC.2020.10.1.009\n2020, Vol. 10, No. 1, 009-016.\n- 9 -"
        )
        meta = base(journal=journal, year=2020, volume=10, issue=1, pages="9-16")
        for mismatch in [
            first.replace("009-", "019-"),
            first.replace("- 9", "- 99"),
            first.replace("2020,", "2024,"),
        ]:
            self.assertFalse(printed_only(copy.deepcopy(meta), {1: mismatch}))
        self.assertIn("journal_en", printed_only(meta, {1: first}))
        self.assertEqual(meta["journal_en"]["value"], journal)

    def test_manual_value_is_not_overwritten(self):
        self.local["pages"]["confidence"] = {"source": "odps_manual"}
        result = apply(self.local, {1: self.interval})
        self.assertEqual(result["rules"]["periodical_span"], "curated")
        self.assertEqual(self.local["pages"]["value"], "1-8")


class ColumnCases(unittest.TestCase):
    def setUp(self):
        self.ko = "문화 자료 분석에 관한 연구"
        self.en = "A Study of Public Cultural Archives"
        self.body = (
            "이 연구에서는 문화 자료를 수집하고 여러 형태의 지역 사회의 역사적 자료를 분석하였다. " * 7
        )
        self.english = "This research studies public records and the history of cultural archives. " * 6
        self.first = (
            self.ko
            + "*\n김 하 나 이 두 리†\n예시대학교 예시대학교\n자료학과 자료학과\n석사과정 교수\n"
            + self.body.strip()
            + "\n주요어 : 자료, 지역문화, 역사학\n†교신저자 : 이두리 / 예시대학교"
        )
        self.tail = (
            self.en + "\nHana Kim\n1) Duri Lee2)†\n1)Department of Arts, Sample University\n"
            "2)Department of Sociology, Sample University\n"
            + self.english.strip()
            + "\nKeywords : culture, history, study"
        )
        self.pages = {1: self.first, 3: "김하나․이두리 / " + self.ko, 8: self.tail}
        self.meta = base(
            title=self.ko,
            title_en=self.en,
            authors=[{"name": "김하나이두리", "roman": None}],
            affiliations=["예시대학교 예시대학교"],
            abstract_en="Hana Kim, Duri Lee " + self.english.strip(),
            keywords=["culture", "history", "study"],
            keywords_en=["culture", "history", "study"],
        )

    def test_bilingual_tables_and_body_boundaries(self):
        result = printed_only(self.meta, self.pages)
        self.assertEqual([a["name"] for a in self.meta["authors"]], ["김하나", "이두리"])
        self.assertEqual([a["roman"] for a in self.meta["authors"]], ["Hana Kim", "Duri Lee"])
        self.assertEqual(self.meta["keywords"], ["자료", "지역문화", "역사학"])
        self.assertEqual(self.meta["keywords_en"], ["culture", "history", "study"])
        self.assertEqual(self.meta["affiliations"], ["예시대학교 자료학과"])
        self.assertEqual(self.meta["abstract"]["value"], self.body.strip())
        self.assertEqual(self.meta["abstract_en"]["value"], self.english.strip())
        self.assertIn("authors", result)
        self.assertFalse(printed_only(self.meta, self.pages))

    def test_wrong_name_order_unknown_contact_or_competing_head_is_held(self):
        for changes in [
            {3: "이두리․김하나 / " + self.ko},
            {1: self.first.replace("교신저자", "검토위원")},
            {3: "김하나 등 / " + self.ko},
            {5: "김하나․이누리 / " + self.ko},
            {3: "김하나․이두리 / 다른 제목에 관한 연구"},
        ]:
            with self.subTest(case=repr(changes)[:30]):
                self.assertFalse(printed_only(copy.deepcopy(self.meta), self.pages | changes))
        self.assertFalse(printed_only(copy.deepcopy(self.meta), self.pages, disabled=pb.RULES))

    def test_missing_department_and_duplicate_english_name_do_not_bind(self):
        for bad in [
            self.tail.replace("Duri Lee", "Hana Kim"),
            self.tail.replace("2)Department", "3)Department"),
        ]:
            m = copy.deepcopy(self.meta)
            printed_only(m, self.pages | {8: bad})
            self.assertTrue(all(not a.get("roman") for a in m["authors"]))
        m = copy.deepcopy(self.meta)
        printed_only(m, self.pages, disabled=["column_names"])
        self.assertTrue(all(not a.get("roman") for a in m["authors"]))

    def test_framed_abstract_rejects_noisy_and_unbounded_reading(self):
        text = "< 요 약 >\n" + self.body.strip() + "\n<주제어> 춤과 음악, 생활사, 지역문화\n* 교신저자"
        for t in [
            text.replace("주제어", "발표일"),
            text.replace("문화 자료", "문화 , , , 자료"),
            text.replace("요 약 >", "요 약 >>"),
        ]:
            self.assertFalse(printed_only(copy.deepcopy(self.meta), {1: t}))
        self.assertEqual(set(printed_only(self.meta, {1: text})), {"abstract", "keywords"})
        self.assertEqual(self.meta["keywords"], ["춤과 음악", "생활사", "지역문화"])

    def test_third_page_requires_blank_verso(self):
        text = "요 약\n" + self.body.strip() + "\n핵심용어 : 문화, 지역사회,\n자료, 역사"
        self.assertFalse(printed_only(copy.deepcopy(self.meta), {2: "正文", 3: text}))
        self.assertEqual(
            set(printed_only(self.meta, {1: "Intro", 2: "", 3: text})),
            {"abstract", "keywords"},
        )

    def test_suffix_rejects_truncated_or_extra_commentary(self):
        text = self.en + "\nHana Kim, Duri Lee\nOther statement\n"
        self.assertIsNone(
            sb._printed_title_suffix(self.en + " Hana Kim, Duri Lee Other statement", text, [])
        )
        self.assertIsNone(sb._printed_title_suffix(self.en + " Hana Kim", text, []))

    def test_article_heading_has_two_independent_readings(self):
        block = {
            "type": "Section-header",
            "main_text": self.en,
            "uid": "u0_5",
            "readings": [{"ch": "one", "text": self.en}],
        }
        front = self.en + "\nINTRODUCTION\nThis paper"
        m = base(title={"value": self.en, "uid": "u0_5", "page": 1}, title_en="INTRODUCTION")
        self.assertFalse(printed_only(m, {1: front}, [block]))
        block["readings"].append({"ch": "one", "text": self.en})
        self.assertFalse(printed_only(m, {1: front}, [block]))
        block["readings"].append({"ch": "two", "text": self.en})
        self.assertIn("title_en", printed_only(m, {1: front}, [block]))

    def test_byline_does_not_consume_unrelated_orcid_list(self):
        old = [{"name": "Check for updates"}]
        text = "ORCID iDs\nHana Kim\nhttps://orcid.org/0000-0000-0000-0001\nDuri Lee\nhttps://orcid.org/0000-0000-0000-0002"
        row = "Hana Kim1, Duri Lee2 Department of Fine Arts"
        u = {
            "uid": "u0_1",
            "main_text": row,
            "readings": [{"ch": c, "text": row} for c in ("first", "second")],
        }
        self.assertFalse(printed_only(base(authors=old), {1: text.replace("Duri Lee", "Dure Lee")}, [u]))
        self.assertFalse(printed_only(base(authors=old), {1: text.split("Duri Lee")[0]}, [u]))
        m = base(authors=old)
        self.assertIn("authors", printed_only(m, {1: text}, [u]))
        self.assertEqual([a["name"] for a in m["authors"]], ["Hana Kim", "Duri Lee"])


class MatchedMarkers(unittest.TestCase):
    def setUp(self):
        self.korean = "도시 문화 분석을 위한 새로운 연구"
        self.title = "A Study of Regional Culture and Cities"
        self.rows = (
            self.korean
            + "\n김하나1, 이두리2*\n1\n예시대학교 문화학과 학생, 2예시대학교 문화학과 교수\n"
            + self.title
            + "\nHana Kim1, Duri Lee2*\n1\nStudent, Department of Art, Sample University\n"
            "2\nProfessor, Department of Art, Sample University\n요 약 본 연구는 ...\nAbstract An overview.\n"
            "Key Words : Digital, Regional, Culture"
        )
        self.meta = base(
            title=self.korean,
            title_en="Key Words : Digital, Regional, Culture",
            affiliations=["¹예시대학교 문화학과 학생", "²예시대학교 문화학과"],
            authors=[
                {"name": "김하나", "roman": None},
                {"name": "이두리", "roman": None},
            ],
        )

    def test_same_printed_numbers_and_bilingual_roles(self):
        info = printed_only(self.meta, {1: self.rows})
        self.assertEqual(self.meta["title_en"]["value"], self.title)
        self.assertEqual([a["roman"] for a in self.meta["authors"]], ["Hana Kim", "Duri Lee"])
        self.assertEqual(self.meta["affiliations"], ["예시대학교 문화학과"])
        self.assertEqual(info["affiliations"][0], "numbered_roles")

    def test_role_or_order_conflict(self):
        wrong = self.rows.replace("Professor,", "Technician,")
        self.assertNotIn("affiliations", printed_only(copy.deepcopy(self.meta), {1: wrong}))
        for case in [
            self.rows.replace("Lee2*", "Lee1*"),
            self.rows.replace("Kim1", "Kim2"),
            self.rows.replace("Abstract", "Index"),
        ]:
            self.assertFalse(printed_only(copy.deepcopy(self.meta), {1: case}))
        old = copy.deepcopy(self.meta)
        old["authors"][0]["roman"] = "Existing Different Name"
        self.assertNotIn("authors", printed_only(old, {1: self.rows}))

    def test_bilingual_adjacent_row(self):
        m = copy.deepcopy(self.meta)
        m["title_en"] = {"value": self.title + " ❙ Abstract ❙"}
        row = self.title + "\n김하나**․이두리*** Hana Kim․Duri Lee\n❙ Abstract ❙\nThis study"
        for bad in [
            row.replace("***", "****"),
            row.replace("Duri Lee", "Department of Arts"),
        ]:
            self.assertFalse(printed_only(copy.deepcopy(m), {1: bad}))
        changes = printed_only(m, {1: row})
        self.assertEqual(set(changes), {"title_en", "authors"})
        self.assertEqual(m["title_en"]["value"], self.title)
        self.assertFalse(printed_only(m, {1: row}))

    def test_research_article_does_not_copy_open_access(self):
        first = (
            "OPEN ACCESS\nRESEARCH ARTICLE\n"
            + self.title
            + "\nHana Kim\nDepartment of Culture, Sample University\n"
            + self.korean
            + "\n김하나\n예시대학교\nABSTRACT\nThis study examines archives."
        )
        meta = base(
            title=self.korean,
            authors=[{"name": "OPEN ACCESS"}],
            title_en="Hana Kim Sample University",
        )
        self.assertFalse(printed_only(copy.deepcopy(meta), {1: first.replace("Hana Kim", "Hana Lee")}))
        self.assertEqual(set(printed_only(meta, {1: first})), {"title_en", "authors"})
        self.assertEqual(meta["authors"][0]["name"], "김하나")
        self.assertEqual(meta["authors"][0]["roman"], "Hana Kim")
        self.assertEqual(meta["title_en"]["value"], self.title)

    def test_ambiguous_or_reordered_name_row(self):
        m = copy.deepcopy(self.meta)
        m["title_en"] = {"value": self.title}
        front = "김하나․이두리\n"
        tail = self.title + "\nHana Kim, Duri Lee\nThe paper examines new structures."
        self.assertIn("authors", printed_only(copy.deepcopy(m), {1: front, 8: tail}))
        for bad in [
            tail.replace("Hana Kim, Duri Lee", "Duri Lee, Hana Kim"),
            tail.replace("Kim, Duri Lee", "Kim"),
            tail.replace("Hana Kim", "Faculty of Arts"),
        ]:
            self.assertNotIn("authors", printed_only(copy.deepcopy(m), {1: front, 8: bad}))

    def test_abstention_respected(self):
        self.meta["abstain"] = True
        result = printed_only(self.meta, {1: self.rows})
        self.assertNotIn("authors", result)
        self.assertNotIn("affiliations", result)


class JournalAliasRules(unittest.TestCase):
    def test_empty_parentheses_keep_format_priority(self):
        name = "Journal of Endocrine Surgery"
        row = base(journal=name, journal_en=name, year=2016, volume=16)
        self.assertEqual(br.compare("journal_en", name, name + " ( )", row, odps_year=2016)[0], "format")

    left = "IDEC Journal of Integrated Circuits and Systems"
    right = left + " (JICAS)"

    def test_english_pair_needs_same_primary_identity_and_eligible_year(self):
        meta = base(journal=self.left, journal_en=self.left, year=2024)
        cell = br.compare("journal_en", self.left, self.right, meta, odps_year=2024)
        self.assertEqual(cell[0], "alias")
        self.assertEqual(cell[3:5], [self.left, self.right])
        self.assertEqual(cell[6]["rule"], "english_registered_v1")
        self.assertTrue(cell[6]["evidence"])
        self.assertEqual(
            br.compare("journal_en", self.left, self.right, meta, allow_english_alias=False)[0],
            "diff",
        )
        for negative in [
            base(journal="Another journal", year=2024),
            base(journal=self.left, year=2010),
            base(journal=self.left),
        ]:
            self.assertEqual(br.compare("journal_en", self.left, self.right, negative)[0], "diff")
        self.assertEqual(
            br.compare("journal_en", self.left, self.right, meta, odps_year=2025)[0],
            "diff",
        )
        self.assertEqual(br.compare("journal_en", self.left, self.right + " 2", meta)[0], "diff")
        self.assertEqual(br.compare("title_en", self.left, self.right, meta)[0], "diff")

    def test_incremental_refresh_uses_same_evidence_but_keeps_manual_review(self):
        meta = base(journal=self.left, journal_en=self.left, year=2024)
        old = ["diff", "text", [], self.left, self.right, None]
        local = {"journal_en": self.left}
        remote = {"journal_en": self.right, "year": 2024, "authors_en": []}

        def refresh(cell, states=br.STATES):
            return _refresh_cell("journal_en", cell, local, remote, meta, states)

        new = refresh(old)
        self.assertEqual(new[0], "alias")
        self.assertEqual(refresh(old, {"diff", "same"})[0], "diff")
        locked = old + [{"sourceAudit": {"page": 1}}]
        self.assertEqual(refresh(locked), locked)
        meta["year"] = {"value": 2015}
        self.assertEqual(refresh(new)[0], "diff")


class AppendixByline(unittest.TestCase):
    title = "Regional Culture in Digital Records"

    def roster(self):
        return [{"name": "김하나", "roman": "Hana Kim"}, {"name": "이두리", "roman": "Duri Lee"}]

    def test_attachment_to_partial_native_list_is_blocked(self):
        m = base(authors=[{"name": "이두리", "roman": "Hana Kim"}])
        rows = ["김 하 나 이 두 리†", "예시대학교 예시대학교", "기록학과 기록학과"]
        self.assertIsNone(pb.row_names(m, ["김하나", "이두리"], rows, 0, {}, None, True))
        roster, proof = pb.row_names(
            m, ["김하나", "이두리"], rows, 0, {}, (["Hana Kim", "Duri Lee"], 8, "", {}), True
        )
        self.assertEqual([a["roman"] for a in roster], ["Hana Kim", "Duri Lee"])
        self.assertEqual(proof["english"]["page"], 8)

    def test_appended_pages_do_not_hide_numbered_byline(self):
        m = base(title_en={"value": self.title, "page": 7})
        pages = {
            7: self.title
            + "\nHana Kim\n1) Duri Lee2)†\n1)\nSchool of History, Sample University\n2)Department of Arts, Sample University\nThe study examines the ...\nKey words : archives"
        }
        self.assertEqual(pb.english_column(m, pages, 11, ["김하나", "이두리"])[0], ["Hana Kim", "Duri Lee"])
        self.assertIsNone(pb.english_column(m, pages, 14, ["김하나", "이두리"]))
        self.assertIsNone(pb.english_column(m, pages | {11: pages[7]}, 11, ["김하나", "이두리"]))

    def test_unmarked_names_need_unique_segmentation(self):
        self.assertEqual(
            pb.stacked_people("Hana Kim Duri Lee", ["김하나", "이두리"]), ["Hana Kim", "Duri Lee"]
        )
        self.assertIsNone(pb.stacked_people("Hana Kim Duri Kim", ["김하나", "김두리"]))
        self.assertIsNone(pb.stacked_people("Hana Unknown Duri Lee", ["김하나", "이두리"]))
        self.assertIsNone(pb.stacked_people("Hana Kim Duri Lee", ["이두리", "김하나"]))

    def test_scanned_or_missing_page_is_a_noop(self):
        m = base(title_en=self.title, authors=self.roster())
        original = copy.deepcopy(m)
        self.assertFalse(apply(m, {1: "", 8: ""})["changes"])
        self.assertEqual(m, original)
