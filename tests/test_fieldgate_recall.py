"""Synthetic document-level evidence and task-budget regression checks."""

import unittest
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import patch

from localblocks.fieldgate import conflicts, policy, refocus
from localblocks.fieldgate.candidates import core


def choice(value, *methods, **features):
    return NS(methods=methods, features=dict(page=1) | features, value=lambda: value)


class ConflictTest(unittest.TestCase):
    def setUp(self):
        v = {f: [] if f in core.LISTS else None for f in core.FIELDS}
        self.b = NS(
            original=v, groups={f: NS(choices=[]) for f in v}, local=[], info={"observed": [1, 2, 3, 4]}
        )
        self.ix = NS(n=4, front=(1, 2), by_page={p: [] for p in range(1, 5)}, votes={}, rows={})
        self.r = {f: dict(send=f == "YEAR", score=0.01, eligible=True, signals=[], pages=[1]) for f in v}
        for p in range(1, 5):
            self.block("Header", 0.05, page=p, role="Page-header")

    def block(
        self, text, y, *, page=1, x=0.12, right=0.83, height=0.02, role="Text", votes=None, line=False
    ):
        uid = f"b{len(self.ix.votes)}"
        t = NS(text=text, key=core.norm(text), box=(x, y, right, y + height), y=y, role=role, uid=uid)
        if line:
            self.ix.rows.setdefault(page, []).append(t)
        else:
            self.ix.by_page[page].append(t)
            self.ix.votes[uid] = {ch: NS(text=s) for ch, s in zip(core.CHANNELS, votes or [text] * 3)}
        return t

    def route(self, old=None, **kw):
        v = deepcopy(self.b.original)
        risk = [r["score"] for r in self.r.values()]
        prior = {f: set(r["pages"]) for f, r in self.r.items() if r["send"]}
        start = {p for ps in prior.values() for p in ps} if old is None else old
        approved = conflicts.extend(self.b, self.ix, self.r, start, cap=6, limits=policy.Limits(**kw))
        self.assertEqual(v, self.b.original)
        self.assertEqual(risk, [r["score"] for r in self.r.values()])
        for f, ps in prior.items():
            self.assertTrue(self.r[f]["send"] and ps <= set(self.r[f]["pages"]))
        return approved

    def test_reorder_needs_the_same_author_multiset(self):
        self.b.original["AUTHOR"] = ["김바다", "이하늘"]
        group = self.b.groups["AUTHOR"]
        group.choices = [choice(["이하늘", "박하늘"], "printed_byline")]
        self.assertFalse(self.route())
        group.choices = [choice(["이하늘", "김바다"], "printed_byline")]
        self.assertEqual(self.route(), {"AUTHOR": "byline_order"})

    def test_extra_byline_requires_two_independent_readings(self):
        self.b.original.update(AUTHOR=["가은빛"], AFFILIATION=["파도대학교"])
        s = "가은빛(파도대학교) · 노별빛(나무연구소)"
        t = self.block(s, 0.24, votes=[s, "가은빛(파도대학교)"])
        self.assertFalse(self.route())
        self.ix.votes[t.uid]["paddle"] = NS(text=s)
        self.assertEqual(set(self.route()), {"AUTHOR", "AFFILIATION"})

    def test_disagreeing_alternative_organization_needs_corresponding_footnote(self):
        self.b.original.update(AUTHOR=["김하나", "이하늘"], AFFILIATION=["하늘대학교"])
        self.b.groups["AFFILIATION"].choices = [choice(["바다연구소"], "marked_unit", ocr_count=2)]
        self.block("하늘대학교 연구는 바다연구소 사례를 참고했다.", 0.75)
        self.assertFalse(self.route())
        self.block("1. 하늘대학교 a@b.edu\n2. 바다연구소 c@d.edu", 0.82)
        self.assertIn("AFFILIATION", self.route())

    def test_bilingual_names_are_not_alone_a_disagreement(self):
        self.b.original.update(AUTHOR=["김하나"], AFFILIATION=["Ocean University"])
        self.block("김하나**\n바다대학교", 0.18, page=2)
        self.block("김하나**", 0.18, page=2, line=True)
        self.block("바다대학교", 0.20, page=2, line=True)
        self.assertFalse(self.route())

    def test_two_units_should_preserve_reading_order(self):
        self.b.original["AFFILIATION"] = ["바다대학교·언덕대학교"]
        group = self.b.groups["AFFILIATION"]
        group.choices = [choice(["언덕대학교", "바다대학교"], "parallel_units")]
        self.assertFalse(self.route())
        group.choices = [choice(["바다대학교", "언덕대학교"], "parallel_units")]
        self.assertEqual(self.route(), {"AFFILIATION": "joined_units"})

    def test_edition_requires_both_ocr_and_printed_label(self):
        self.b.original["ISSUE"] = "7"
        group = self.b.groups["ISSUE"]
        group.choices = [choice("8", "issue_label", "rule_band", native=0, ocr_count=3)]
        self.assertFalse(self.route())
        group.choices[0].features["native"] = 1
        self.assertIn("ISSUE", self.route())

    def test_doi_is_not_a_page_number(self):
        self.b.original["PAGES"] = "22-25"
        self.block("https://doi.org/10.12345/xyz.2026.67", 0.07)
        self.block("67", 0.91, role="Page-number")
        self.assertFalse(self.route())
        self.block("70", 0.92, role="Page-number", page=4)
        self.assertIn("PAGES", self.route())
        self.assertEqual(self.r["PAGES"]["pages"], [1, 4])

    def test_missing_subtitle_before_translation(self):
        self.b.original.update(
            TITLE="금속 부품의 변형 연구", TITLE_EN="Mechanical Deformation of Metal Parts"
        )
        self.block(self.b.original["TITLE"], 0.18, role="Title")
        self.block("복합 응력에 관한 실험\nMechanical Deformation of Metal Parts", 0.22)
        self.assertIn("TITLE", self.route())

    def test_no_unsupported_new_fields(self):
        with patch.object(
            conflicts,
            "offer",
            return_value=[
                ("ABSTRACT", "unseen", [8]),
                ("TITLE", "absent", []),
                ("KEYWORD", "blocked", [1]),
            ],
        ):
            self.r["KEYWORD"]["eligible"] = False
            self.assertEqual(self.route(), {})

    def test_no_spurious_call_for_low_priority_signals(self):
        self.r["YEAR"]["send"] = False
        self.b.original["ABSTRACT"] = (
            "서로 다른 경계의 확인을 위하여 문장을 길게 기록한다. " * 5 + "단어, , , 오류"
        )
        self.assertEqual(self.route(), {})
        self.assertFalse(any(t["send"] for t in self.r.values()))

    def test_exact_remaining_page_budget_and_slot(self):
        for f in core.FIELDS[:6]:
            self.r[f]["send"] = True
        self.r["YEAR"]["pages"] = [1, 2]
        self.r["AUTHOR"]["score"] = 0.15
        with patch.object(
            conflicts,
            "offer",
            return_value=[
                ("TITLE", "two_pages", [3, 4]),
                ("AUTHOR", "one_page", [3]),
                ("ISSUE", "not_a_superset", [4]),
            ],
        ):
            self.assertFalse(self.route(old={1}, bonus=0, page_budget=1))
            self.assertEqual(self.route(old={1}), {"AUTHOR": "one_page"})
            self.assertEqual(sum(r["send"] for r in self.r.values()), 7)

    def test_no_review_on_abstention_or_missing_page(self):
        for abstain in ("missing", "upstream_abstain"):
            self.b.info[abstain] = True
            with patch.object(conflicts, "offer", side_effect=AssertionError):
                self.assertFalse(self.route())
            self.b.info.pop(abstain)
        with patch.object(conflicts, "offer", side_effect=AssertionError):
            self.assertFalse(self.route(check_boundaries=False))

    def test_omitted_terms_must_retain_whole_ordered_suffix(self):
        self.b.original["KEYWORD_EN"] = ["Credit", "Debt"]
        group = self.b.groups["KEYWORD_EN"]
        group.choices = [choice(["Banking", "Debt", "Credit"], "term_label")]
        self.assertFalse(self.route())
        group.choices = [choice(["Banking", "Credit", "Debt"], "term_label")]
        self.assertEqual(self.route(), {"KEYWORD_EN": "term_head_omitted"})

    def test_term_continuation_needs_an_adjacent_line(self):
        self.b.original["KEYWORD"] = ["도시 디자인", "사회 과학"]
        self.b.groups["KEYWORD"].choices = [choice(["도시 디자인", "사회 과학 연구원"], "term_label")]
        self.block("주제어 도시 디자인, 사회 과학", 0.33, line=True)
        line = self.block("연구원", 0.35, line=True, x=0.61)
        self.assertFalse(self.route())
        line.box = (0.18, 0.35, 0.26, 0.37)
        self.assertEqual(self.route(), {"KEYWORD": "term_line_wrap"})

    def test_interrupted_heading_needs_an_uninterrupted_reading(self):
        self.b.original["KEYWORD_EN"] = ["Innovation", "Planning"]
        s = "Transport policy, Public finance Key words: Innovation, Planning"
        t = self.block(s, 0.33)
        self.assertFalse(self.route())
        self.ix.votes[t.uid][
            "dots"
        ].text = "Transport policy, Public finance Innovation, Planning\nKey words:"
        self.assertEqual(self.route(), {"KEYWORD_EN": "term_label_inside_list"})

    def test_near_margin_spelling_conflict_is_local_to_keyword_list(self):
        self.b.original["KEYWORD_EN"] = ["Longitudinal studies", "Regional planning"]
        s = "Keywords: Longitudinal studies, Regional planning"
        self.block(s, 0.45, votes=[s, s, s.replace("planning", "planing")])
        self.assertFalse(self.route())
        self.r["KEYWORD_EN"]["score"] = 0.24
        self.assertIn("KEYWORD_EN", self.route())

    def english_example(self, already=False, header="Keywords", paragraph=None):
        a = "This paper compares the use of several platforms and examines the results across regions."
        more = (
            paragraph
            or "The second finding concerns the spread of electric vehicles in urban and rural areas."
        )
        self.b.original["ABSTRACT_EN"] = a + " " + more if already else a
        self.block(a, 0.67, height=0.18)
        self.block(more, 0.10, page=2)
        self.block(header + ": travel, energy, emissions", 0.22, page=2)

    def test_missing_continuation_needs_two_pages(self):
        self.english_example()
        self.assertEqual(self.route(), {"ABSTRACT_EN": "abstract_across_pages"})
        self.assertEqual(self.r["ABSTRACT_EN"]["pages"], [1, 2])

    def test_already_selected_abstract_retains_both_pages(self):
        self.english_example()
        self.r["ABSTRACT_EN"]["send"] = True
        self.assertEqual(self.route(), {})
        self.assertEqual(self.r["ABSTRACT_EN"]["pages"], [1, 2])
        self.assertEqual(self.r["ABSTRACT_EN"]["gate_pages"], [1])
        self.assertEqual(self.r["ABSTRACT_EN"]["evidence_reason"], "abstract_across_pages")

    def test_already_in_abstract_despite_incomplete_page_metadata(self):
        self.english_example(already=True)
        self.assertFalse(self.route())

    def test_no_cross_language_body_jump(self):
        self.english_example(
            paragraph="경험과 과정을 바탕으로 설문을 진행했으며 그 결과를 분석하고 논의했다. " * 3
        )
        self.assertFalse(self.route())

    def test_no_cross_language_keyword_jump(self):
        self.english_example(header="주제어")
        self.assertFalse(self.route())

    def test_no_page_budget_no_extra_page(self):
        self.english_example()
        self.assertFalse(self.route(page_budget=0))

    def test_same_column_anchor(self):
        first = "본 연구는 주거 환경과 지역 에너지 수요의 상호작용을 분석하며 두 지역을 비교한다. " * 2
        self.b.original["ABSTRACT"] = first
        self.block(first, 0.2, height=0.12)
        nxt = self.block(
            "한편 시설이 광범위하게 확충된 곳은 통행량이 늘어나는 새로운 경향을 보였다. " * 2, 0.34, x=0.54
        )
        self.block("주제어: 주거, 에너지", 0.39)
        self.assertFalse(self.route())
        nxt.box = (0.12, 0.34, 0.83, 0.36)
        self.assertIn("ABSTRACT", self.route())

    def reference_gap(self):
        self.r["YEAR"]["send"] = False
        self.r["REFERENCE"].update(signals=["missing_number"], pages=[3])
        self.b.original["REFERENCE"] = ["[1] Source one", "[3] Source three"]
        self.b.local = [NS(kind="entry", at=j, meta={"page": 3}, choices=[]) for j in (0, 1)]

    def test_numbered_gap_can_open_one_local_review(self):
        self.reference_gap()
        self.assertEqual(self.route(), {"REFERENCE": "reference_number_gap"})
        self.assertEqual(self.r["REFERENCE"]["pages"], [3])
        self.assertFalse(self.route())

    def test_reference_must_have_visible_rows(self):
        self.reference_gap()
        self.r["REFERENCE"]["pages"] = [1]
        self.assertFalse(self.route())

    def test_reference_gap_respects_page_limits(self):
        self.reference_gap()
        self.assertFalse(self.route(page_budget=0))

    def test_markups_outside_allowed_page_are_not_triggers(self):
        self.reference_gap()
        self.r["REFERENCE"]["signals"] = ["entry_variants"]
        self.b.original["REFERENCE"][0] = "pages 13–2<sup>1</sup>"
        self.b.local[0].meta["page"] = 4
        self.assertFalse(self.route())
        self.b.local[0].meta["page"] = 3
        self.assertEqual(self.route(), {"REFERENCE": "reference_embedded_markup"})

    def test_prior_field_evidence_precedes_extra_candidates(self):
        self.r["YEAR"]["pages"] = [1, 2]
        with patch.object(
            conflicts,
            "offer",
            return_value=[
                ("TITLE", "new_task", [3]),
                ("ISSUE", "shared", [1]),
                ("YEAR", "extra", [1, 2, 4]),
            ],
        ):
            self.assertEqual(self.route(old={1}), {"ISSUE": "shared"})
            self.assertEqual(self.r["YEAR"]["pages"], [1, 2, 4])

    def test_parallel_roster_rooted_in_title_and_original_author(self):
        self.b.original.update(
            TITLE="농업 농촌 교류에 관한 연구", AUTHOR=["李小明"], AFFILIATION=["별빛대학교"]
        )
        self.r["AUTHOR"]["send"] = True
        title = self.block("농업 농촌 교류에 관한 연구", 0.12, page=2, role="Title")
        self.block("李小明\n(東海大学)", 0.21, page=2)
        self.block("이하늘\n(별빛대학교)", 0.25, page=2)
        key = title.key
        title.key = "다른논문제목"
        self.assertFalse(self.route())
        title.key = key
        self.assertEqual(self.route(), {"AFFILIATION": "parallel_roster_units"})
        for f in ("AUTHOR", "AFFILIATION"):
            self.assertEqual(self.r[f]["pages"], [1, 2])

    def test_selected_wrong_language_follows_heading_and_body(self):
        self.b.original["ABSTRACT"] = (
            "This study examines the cost of public transport for senior citizens in rural areas."
        )
        self.r["ABSTRACT"]["send"] = True
        self.block("국문초록", 0.15, page=2, role="Section-header")
        self.route()
        self.assertEqual(self.r["ABSTRACT"]["pages"], [1])
        self.block(
            "본 연구는 농촌 지역에 거주하는 노인의 이동 비용을 조사하고 교통 서비스의 변화를 평가하였다. "
            * 3,
            0.21,
            page=2,
        )
        self.route()
        self.assertEqual(self.r["ABSTRACT"]["pages"], [1, 2])
        self.assertEqual(self.r["ABSTRACT"]["evidence_reason"], "abstract_language_page")

    def test_english_summary_requires_matching_role(self):
        self.b.original["ABSTRACT_EN"] = (
            "본 논문에서는 신재생 에너지의 생산 방식에 관해 여러 지역의 데이터를 비교 분석한다. " * 3
        )
        self.r["ABSTRACT_EN"]["send"] = True
        self.block("Keywords", 0.07, page=2, role="Section-header")
        self.block(
            "This article evaluates several methods of producing clean energy across different regions.",
            0.2,
            page=2,
        )
        self.route()
        self.assertEqual(self.r["ABSTRACT_EN"]["pages"], [1])
        self.block("Abstract", 0.33, page=2, role="Section-header")
        self.block(
            "This paper explores the topic with data from several previously undocumented regions.",
            0.43,
            page=2,
        )
        self.route()
        self.assertEqual(self.r["ABSTRACT_EN"]["pages"], [1, 2])


class BibliographyBridgeTest(unittest.TestCase):
    def setUp(self):
        self.abstract = (
            "An extensive survey of sediment carried downstream by rivers. "
            "More than fifty samples were taken in summer alone. "
            "Analysis of chemical concentrations reveals seasonal variation. "
            "The greatest changes coincide with spring floods."
        )
        self.citation = "Lee, J. (2013). Stream Hydrology. Water Research 42, 101-132."
        self.b = NS(
            original={
                "REFERENCE": [self.citation + " " + self.abstract],
                "ABSTRACT_EN": self.abstract,
                "ABSTRACT": "",
            },
            local=[NS(kind="entry", at=0, meta=dict(page=2, uid="bib"))],
            info={"observed": [1, 2, 3, 4]},
        )
        self.ix = NS(
            page_text={
                2: {"dots": core.norm(self.citation)},
                3: {"dots": core.norm(self.abstract), "mineru": core.norm(self.abstract)},
            },
            by_uid={"bib": None},
        )
        self.rows = {"REFERENCE": dict(send=True, pages=[2])}

    def test_extra_page_without_own_reference_is_evidence(self):
        refocus.extend(self.b, self.ix, self.rows, {2}, budget=1)
        r = self.rows["REFERENCE"]
        self.assertEqual(r["gate_pages"], [2])
        self.assertEqual(r["pages"], [2, 3])
        self.assertEqual(r["added_pages"], [dict(page=3, reason="reference_abstract_bridge")])

    def test_weak_reading_cannot_establish_a_page_break(self):
        self.ix.page_text[3].pop("mineru")
        self.ix.page_text[3]["pdf"] = core.norm(self.abstract)
        self.assertIsNone(refocus.abstract_bridge(self.b, self.ix, [2]))

    def test_adjacent_repeat_is_already_supported(self):
        self.ix.page_text[2]["dots"] += core.norm(self.abstract)
        self.assertIsNone(refocus.abstract_bridge(self.b, self.ix, [2]))

    def test_changing_an_unrelated_abstract_does_not_open_a_page(self):
        self.b.original["ABSTRACT_EN"] = "A separate experiment with unrelated findings. " * 8
        self.assertIsNone(refocus.abstract_bridge(self.b, self.ix, [2]))

    def test_page_budget_applies_even_to_high_confidence_extensions(self):
        refocus.extend(self.b, self.ix, self.rows, {2}, budget=0)
        self.assertEqual(self.rows["REFERENCE"]["pages"], [2])
        self.rows["YEAR"] = dict(send=True, pages=[3])
        refocus.extend(self.b, self.ix, self.rows, {2, 3}, budget=0)
        self.assertEqual(self.rows["REFERENCE"]["pages"], [2, 3])

    def test_limit_keeps_existing_bibliography_pages(self):
        self.rows["REFERENCE"]["pages"] = [1, 2, 4]
        refocus.extend(self.b, self.ix, self.rows, {1, 2, 4}, budget=2)
        self.assertEqual(self.rows["REFERENCE"]["pages"], [1, 2, 4])
