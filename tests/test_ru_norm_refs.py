"""Synthetic coverage for the RU bibliography boundary and link rules."""

from copy import deepcopy
from unittest import TestCase
from layoutx.ru import bibliography as bib, reference_overlap as overlap
from layoutx.ru.source import Article


def line(text, y, size=9, block=1, x=48):
    return [x, y, 520, y + size, size, 0, block, text]


def article(*pages, profile="foresight"):
    a = Article({"sha256": "", "pages": [{"w": 580, "h": 822, "lines": q} for q in pages]}, ".")
    a.profile = profile
    a._ocr = {i: dict(h=822, w=580, unified=[]) for i in range(1, len(pages) + 1)}
    return a


def ocr(block_id, text, first, last, cat="Text"):
    return dict(
        uid=block_id,
        type=cat,
        box=[48, first, 520, last],
        main_text=text,
        readings=[],
        members={channel: [dict(cat=cat, text=text)] for channel in ("paddle", "mineru")},
    )


def fake_citation(refs, pos, text):
    return dict(
        page=1,
        sentence=text,
        citation_text=text,
        linked_refs=[overlap._target(refs[pos], pos)],
        n_candidates=1,
        confidence="high",
    )


def footer_case():
    printed = "7 https://site.example/abc, дата обращения 20.04.2022."
    other = "8 Примечание о методе расчета и дополнительных материалах."
    a = article(
        [
            line("Описание7,8", 180, 11),
            line("Библиография", 610, 13),
            line("Alpha A. (2022) First article.", 650),
            line("Beta B. (2023) Second article.", 665),
            line(printed, 730, 8),
            line(other, 741, 8),
        ],
        [line("Gamma C. (2024) Third article.", 60)],
    )
    a.pages[0]["superscripts"] = {"0": ("7, 8", "Описание")}
    a._ocr[1]["unified"] = [ocr("foot", printed + " " + other, 730, 752, "Footnote")]
    a._ocr[2]["unified"] = [ocr("last", "Gamma C. (2024) Third article.", 60, 69)]
    refs = [bib._entry(a, None, [r], r.text) for r in [*a.rows(1)[2:5], a.rows(2)[0]]]
    return (
        a,
        dict(references=refs, citation_spans=[fake_citation(refs, 3, "Gamma, 2024")], footnote_refs=[]),
        a.rows(1)[1],
    )


class Footer(TestCase):
    def test_restore_printed_notes_once_and_preserve_targets(self):
        a, m, h = footer_case()
        old = deepcopy(m)
        bib._separate_footer(a, m, h)
        self.assertEqual(len(m["references"]), 3)
        self.assertEqual([q["num"] for q in m["footnote_refs"]], ["7", "8"])
        self.assertEqual(m["footnote_refs"][0]["raw"], old["references"][2]["raw"][2:])
        self.assertEqual(m["references"][2], old["references"][3])
        self.assertEqual(m["citation_spans"][0]["linked_refs"][0]["index"], 2)
        self.assertEqual(m["footnote_ref_validation"]["per_page"], {"1": 2})
        self.assertEqual(a.evidence["bibliography_footer"]["previous"][0]["record"], old["references"][2])
        self.assertTrue(overlap._valid(m["citation_spans"], m["references"]))
        before = deepcopy(m)
        bib._separate_footer(a, m, h)
        self.assertEqual(m, before)

    def test_refuse_weak_or_conflicting_evidence(self):
        for condition in (
            "profile",
            "marker",
            "ocr",
            "raw",
            "manual",
            "linked",
            "broken",
            "candidate",
            "protected",
        ):
            with self.subTest(condition=condition):
                a, m, h = footer_case()
                if condition == "profile":
                    a.profile = "world"
                if condition == "marker":
                    del a.pages[0]["superscripts"]
                if condition == "ocr":
                    a._ocr[1]["unified"][0]["type"] = "Text"
                if condition == "raw":
                    m["references"][2]["raw"] += " other text"
                if condition == "manual":
                    m["references"][2]["manual"] = True
                if condition == "linked":
                    m["citation_spans"] = [fake_citation(m["references"], 2, "x")]
                if condition == "broken":
                    m["citation_spans"][0]["linked_refs"][0]["index"] = 50
                if condition == "candidate":
                    m["citation_spans"][0]["candidate_refs"] = [{}]
                if condition == "protected":
                    a.protected = ["footnote_refs"]
                old = deepcopy(m)
                bib._separate_footer(a, m, h)
                self.assertEqual(m, old)
                self.assertNotIn("bibliography_footer", a.evidence)

    def test_rebuild_refused_for_protected_graph(self):
        for kind in ("manual", "source_review", "protected"):
            with self.subTest(kind=kind):
                a, m, h = footer_case()
                m["citation_spans"][0][kind] = True
                old = deepcopy(m)
                bib.apply(a, m)
                self.assertEqual(m, old)
                self.assertFalse(a.changes)


class World(TestCase):
    def test_date_inside_paragraph_is_not_a_note(self):
        a = article(
            [
                line("Библиография", 500, 13),
                line("Title of a report. 2024.", 620),
                line("16 Nov. Режим доступа: https://site.example/file", 633),
                line("Another reference, 2020. A report.", 655, 9, 2),
            ],
            profile="world",
        )
        rows = a.rows(1)
        head = bib._headings(rows)[0]
        self.assertTrue(bib._begins_note(a, rows[2], rows[3]))
        self.assertTrue(bib._continuation_date(a, rows[1], rows[2]))
        self.assertEqual(len(bib._candidate(a, rows, head)), 2)
        meta = {"references": []}
        bib._recover(a, meta, rows, head)
        self.assertIn("16 Nov.", meta["references"][0]["raw"])
        self.assertIn("world_reference_boundary", a.evidence)
        self.assertEqual(a.changes["references"], "ru_world_reference_boundary")
        a.pages[0]["lines"][2][6] = 4
        rows = a.rows(1)
        self.assertFalse(bib._continuation_date(a, rows[1], rows[2]))

    def test_organisation_requires_continuous_ocr_and_printed_repetition(self):
        a = article(
            [
                line("Title of the International", 705),
                line("International Agency for Community Development", 200),
            ],
            [line("Agency for Community Development. Режим доступа: https://site.example", 76)],
            profile="world",
        )
        first = a.rows(1)[0]
        second = a.rows(2)[0]
        a._ocr[1]["unified"] = [ocr("previous", first.text, 705, 714)]
        a._ocr[2]["unified"] = [ocr("next", second.text, 76, 85)]
        self.assertFalse(bib._continued_organisation(a, [first], second))
        a._ocr[2]["unified"][0]["cross_page"] = dict(role="head", merged_into="previous")
        self.assertTrue(bib._continued_organisation(a, [first], second))
        self.assertEqual(len(bib._hanging(a, [first, second])), 1)
        a._ocr[2]["unified"][0]["cross_page"]["merged_into"] = "wrong"
        self.assertEqual(len(bib._hanging(a, [first, second])), 2)


class Overlap(TestCase):
    @staticmethod
    def overlapping_tail():
        names = ["Adams", "Gu", "Hunter", "Lowe", "Meyer", "Young"]
        raw = [
            f"{name} A. ({2020 + i}) A study of geographic variation in the supply and demand of manufactured goods. Economics, 23(1), 21–26. https://doi.org/10.1111/x{i}"
            for i, name in enumerate(names)
        ]
        raw[0] += "_1"
        a = article([line("Библиография", 55, 13)] + [line(text, 90 + 20 * i) for i, text in enumerate(raw)])
        a._ocr[1]["unified"] = [
            ocr("label", "Библиография", 55, 68, "Section-header"),
            ocr("refs", " ".join(raw), 90, 199),
        ]
        refs = [bib._entry(a, None, [r], r.text) for r in a.rows(1)[1:]]
        for v in refs:
            v["uid"] = "refs"
            v["confidence"] = {"level": "mid", "source": "layoutx_region"}
        refs[1]["num"] = 1
        refs[1]["raw"] = "1 " + " ".join(raw[1:5])
        return a, dict(references=refs, citation_spans=[fake_citation(refs, 1, "(Gu, 2021)")]), a.rows(1)[0]

    def test_unwrap_overlapping_works_only_when_tail_survives(self):
        a, m, h = self.overlapping_tail()
        before = deepcopy(m)
        bib._hanging_repetitions(a, m, h)
        self.assertEqual(m["references"][1]["raw"], a.rows(1)[2].text)
        self.assertIsNone(m["references"][1]["num"])
        self.assertEqual(m["references"][2:], before["references"][2:])
        self.assertEqual(m["citation_spans"][0]["linked_refs"][0], dict(index=1, uid="refs", num=None))
        self.assertEqual(a.evidence["repeated_reference"]["previous"][0]["record"], before["references"][1])

    def test_unrelated_number_or_missing_next_work_retains_original(self):
        for case in ("not_doi_tail", "work_missing", "unmatched_suffix", "wrong_year", "different_doi"):
            with self.subTest(case=case):
                a, m, h = self.overlapping_tail()
                if case == "not_doi_tail":
                    m["references"][0]["raw"] += "7"
                if case == "work_missing":
                    del m["references"][3]
                if case == "unmatched_suffix":
                    m["references"][1]["raw"] += " A long paragraph with no corresponding printed work."
                if case == "wrong_year":
                    m["citation_spans"][0]["citation_text"] = "Gu, 2023"
                if case == "different_doi":
                    m["references"][1]["doi"] = "10.9955/n12"
                before = deepcopy(m)
                bib._hanging_repetitions(a, m, h)
                self.assertEqual(m, before)

    @staticmethod
    def copies():
        raw = [
            "Alpha A. (2020) First work on experimental economics. Journal of Economics, 33(1), 11–42. https://doi.org/10.1111/b100",
            "Hunter B. (2022) Economic history and the origins of trade. Journal of Economics, 42(1), 11–26. https://doi.org/10.1111/c123",
            "Young A. (2024) Last work on a novel economic theory. Journal of Economics, 41(2), 11–39. https://doi.org/10.1111/d321",
        ]
        a = article([line("Библиография", 55, 13)] + [line(text, 90 + 20 * i) for i, text in enumerate(raw)])
        a._ocr[1]["unified"] = [
            ocr("label", "Библиография", 55, 68, "Section-header"),
            ocr("refs", " ".join(raw), 90, 149),
        ]
        refs = [bib._entry(a, None, [r], r.text) for r in a.rows(1)[1:]]
        refs.append(deepcopy(refs[1]))
        refs[1]["doi"] = "10.1111/cv123"
        refs[1]["raw"] = refs[1]["raw"].replace("c123", "cv123")
        for v in refs:
            v["uid"] = "refs"
            v["confidence"] = {"level": "mid", "source": "layoutx_region"}
        return a, dict(references=refs, citation_spans=[fake_citation(refs, 1, "Hunter, 2022")]), a.rows(1)[0]

    def test_retain_single_printed_doi_with_verified_author_year_link(self):
        a, m, h = self.copies()
        bib._hanging_repetitions(a, m, h)
        self.assertEqual(len(m["references"]), 3)
        self.assertEqual(m["references"][1]["doi"], "10.1111/c123")
        self.assertTrue(overlap._valid(m["citation_spans"], m["references"]))
        self.assertEqual(m["citation_spans"][0]["citation_text"], "Hunter, 2022")

    def test_no_rewrite_if_second_copy_is_also_linked_or_doi_equal(self):
        for case in ("both_linked", "doi_equal", "wrong_author", "single_channel"):
            with self.subTest(case=case):
                a, m, h = self.copies()
                if case == "both_linked":
                    m["citation_spans"].append(fake_citation(m["references"], 3, "Hunter, 2022"))
                if case == "doi_equal":
                    m["references"][1]["doi"] = m["references"][3]["doi"]
                if case == "wrong_author":
                    m["citation_spans"][0]["citation_text"] = "Doe, 2022"
                if case == "single_channel":
                    del a._ocr[1]["unified"][1]["members"]["mineru"]
                old = deepcopy(m)
                bib._hanging_repetitions(a, m, h)
                self.assertEqual(m, old)
