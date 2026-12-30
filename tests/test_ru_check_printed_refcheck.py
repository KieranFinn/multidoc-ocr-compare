"""Regression checks of Russian bibliographies; all evidence is synthetic."""

from copy import deepcopy
from types import SimpleNamespace
import unittest

from layoutx.ru import printed_refcheck as rule, reference_overlap
from layoutx.ru.source import Article


def fixture(ocr=True, wrap_hyphen=False):
    lines = [
        [48, 60, 510, 73, 13, 0, 1, "Библиография"],
        [
            48,
            90,
            510,
            99,
            9,
            0,
            2,
            "Gu J. (2021a) Public choices. Policy Review, 19(3), 7–20. https://doi.org/10.1000/",
        ],
        [56.5, 101, 510, 110, 9, 0, 2, "aBc.23"],
        [48, 114, 510, 123, 9, 0, 3, "Иванов А. (2020б) Выбор города. Экономика, 3, 15–19."],
        [48, 129, 510, 138, 9, 0, 4, "Smith T. (2012f) Research and methods. Policy Review, 21, 56–61."],
    ]
    if wrap_hyphen:
        lines[1][-1] += "work-"
    a = Article(dict(sha256="test", pages=[dict(w=580, h=822, lines=lines)]), ".")
    a.profile = "foresight"
    body = " ".join(l[-1] for l in lines[1:]) if ocr else "Не распознано"
    a._ocr[1] = dict(
        w=580,
        h=822,
        unified=[
            dict(uid="h", type="Section-header", box=[48, 60, 510, 73], main_text="Библиография"),
            dict(uid="ocr", type="Text", box=[48, 90, 510, 165], main_text=body),
        ],
    )
    items = [lines[1][-1] + lines[2][-1], lines[3][-1], lines[4][-1]]
    refs = [
        dict(uid=f"block{i}", num=None, page=1, style="authoryear", raw=t, year=y)
        for i, (t, y) in enumerate(zip(items, ["2014", "2009", "2012f"]))
    ]
    link = dict(reference_overlap._target(refs[0], 0), reason="keep")
    meta = dict(
        references=refs,
        citation_spans=[dict(page=1, citation_text="(Gu, 2021a)", linked_refs=[link], span_id="1")],
        footnote_refs=[],
    )
    return a, meta


class PrintedReferences(unittest.TestCase):
    def test_complete_printed_doi_and_raw_entry_in_same_pass(self):
        a, m = fixture(wrap_hyphen=True)
        r = m["references"][0]
        r.update(doi="10.1000/work", raw=r["raw"].replace("work-aBc", "work aBc"))
        rule.apply(a, m, "ru")
        new = m["references"][0]
        self.assertEqual(new["doi"], "10.1000/work-aBc.23")
        self.assertIn("10.1000/work-aBc.23", new["raw"])
        same = deepcopy(m)
        rule.apply(fixture(wrap_hyphen=True)[0], m, "ru")
        self.assertEqual(m, same)

    def test_literal_doi_slash_at_wrap_and_on_same_line(self):
        for prefix, suffix, old in [
            ("https://doi.org/10.1234/", "z.11", "https://doi.org/10.1234 z.11"),
            ("https://doi.", "org/10.1234//z.11", "https://doi.org/10.1234/z.11"),
            ("http://", "dx.doi.org/10.1234/z.11", "http:/ dx.doi.org/10.1234/z.11"),
        ]:
            g = [SimpleNamespace(text=t) for t in [prefix, suffix]]
            self.assertEqual(rule._address(g, old, None), (old, prefix + suffix))

    def test_url_missing_end_and_extra_wrap_mark(self):
        base = "https://host.example/folder"
        g = [SimpleNamespace(text=base + "/, accessed")]
        self.assertEqual(rule._address(g, base + ", accessed", None), (base, base + "/"))
        g = [SimpleNamespace(text=base), SimpleNamespace(text="sample.html")]
        self.assertEqual(
            rule._address(g, base + "-sample.html", None), (base + "-sample.html", base + "sample.html")
        )

    def test_hyphen_uncertain_or_deliberately_different_url_is_left_alone(self):
        b = "https://host.example/term"
        g = [SimpleNamespace(text=b + "-"), SimpleNamespace(text="unused.pdf")]
        self.assertIsNone(rule._address(g, b + "unused.pdf", None))
        self.assertIsNone(rule._address(g, b + "-other.pdf", None))
        self.assertIsNone(rule._address(g, b + "-unused.pdf", None))

    def test_definite_dotted_initial_and_author_separator(self):
        a, _ = fixture()
        native = "Bilge İ., Kara T. (2021) Research."
        g = [SimpleNamespace(text=native)]
        old = dict(
            raw=native.replace("İ", "I"), authors=["Bilge I", "Kara T"], authors_raw="Bilge I., Kara T"
        )
        m, _ = rule._literal(a, g, old, {})
        self.assertEqual(m["authors"], ["Bilge İ", "Kara T"])
        self.assertEqual(m["authors_raw"], "Bilge İ., Kara T")
        self.assertEqual(m["raw"], native)
        old = dict(raw=native.replace(",", ""), authors_raw="Bilge İ. Kara T")
        m, _ = rule._literal(a, g, old, {})
        self.assertEqual(m["authors_raw"], "Bilge İ., Kara T")
        self.assertEqual(m["raw"], native)
        self.assertNotEqual(m, old)

    def test_fused_title_spaces_restored_only_from_identical_printed_characters(self):
        a, _ = fixture()
        title = "International business communication and growth"
        native = "Lee A. (2020) " + title + ". Journal, 1."
        g = [SimpleNamespace(text=native)]
        bad = title.replace(" ", "")
        old = dict(raw=native.replace(title, bad), title=bad)
        m, _ = rule._literal(a, g, old, {})
        self.assertEqual((m["raw"], m["title"]), (native, title))
        g[0].text = native.replace("growth", "career")
        self.assertEqual(rule._literal(a, g, old, {})[0], old)

    def test_word_split_needs_other_evidence_within_pdf(self):
        a, _ = fixture()
        g = [SimpleNamespace(text="A. Соци-"), SimpleNamespace(text="ология и право")]
        r = dict(raw="A. Соци- ология и право", title="Соци- ология и право")
        self.assertEqual(rule._literal(a, g, r, {"tokens": set()})[0], r)
        m, _ = rule._literal(a, g, r, {"tokens": {"социология"}})
        self.assertEqual(m["title"], "Социология и право")

    def test_year_and_doi_with_wrapped_suffix(self):
        a, m = fixture()
        original = deepcopy(m)
        rule.apply(a, m, "ru")
        first, second, third = m["references"]
        self.assertEqual([r["year"] for r in (first, second, third)], ["2021a", "2020б", "2012f"])
        self.assertEqual(first["doi"], "10.1000/aBc.23")
        self.assertEqual(first["year_evidence"]["printed"], "2021a")
        self.assertEqual(second["year_evidence"]["printed"], "2020б")
        self.assertNotIn("year_evidence", third)
        self.assertEqual(m["citation_spans"], original["citation_spans"])
        self.assertEqual(m["footnote_refs"], original["footnote_refs"])
        self.assertEqual(a.evidence["printed_refcheck"]["previous"]["0"], original["references"][0])
        before = deepcopy(m)
        rule.apply(fixture()[0], m, "ru")
        self.assertEqual(m, before)

    def test_correct_numeric_year_keeps_existing_disambiguator_or_its_absence(self):
        for year in ("2020f", "2022a", "2010a", "2021б", "2012b", "2012"):
            for suffix in ("", "a", "б", "f"):
                with self.subTest(prior=year, suffix=suffix):
                    raw = f"Gu J. ({year[:4]}{suffix}) Methods. Review, 2018, 1–10."
                    self.assertIsNone(rule._printed_year(raw, dict(year=year), []))

    def test_no_date_inference(self):
        for raw, old, cites in [
            ("Иванов А. (201) О статье.", dict(year="2019"), []),
            ("Иванов А. (2012a) О статье.", dict(year="201"), []),
            ("Иванов А. (2012a) О статье.", {}, []),
            ("Иванов А. (2012a) О статье.", dict(year="2016"), ["(Иванов, 2016)"]),
            ("Иванов А. (2012a) О статье.", dict(year="2016", year_evidence={"page": 2}), []),
            ("Иванов А. (2012a) О статье.", dict(year="2016", source_review=True), []),
            ("Журнал. 2004–2005 (2012a) Том 8.", dict(year="2004"), []),
            ("См. https://test.invalid/(2012a) Отчёт.", dict(year="2016"), []),
        ]:
            with self.subTest(raw=raw, old=old):
                self.assertIsNone(rule._printed_year(raw, old, cites))

    def test_restore_text_does_not_damage_an_existing_link_or_emphasis(self):
        a, _ = fixture()
        first, second = a.rows(1)[1:3]
        for start, tail, prev in [
            ("https://doi.", "org/10.1234/AAB", ""),
            ("https://doi.org/10.1234/222", "5555", ""),
            (
                "https://article.invalid/files/Title_",
                "Heading.pd",
                "https://article.invalid/files/Title_Heading.pdf",
            ),
            ("http://www.private.", "invalid/path", "http://www.private.invalid/path"),
        ]:
            group = [rule.replace(first, text=start), rule.replace(second, text=tail)]
            self.assertEqual(rule._written(group, prev), start + tail)
        self.assertEqual(
            rule._carry_labels("S. (2020) Journal Title. 10–15.", "S. (2020) *Journal Title*. 10–14."),
            "S. (2020) *Journal Title*. 10–15.",
        )
        self.assertEqual(
            rule._carry_labels("A Journal Title. Journal Title.", "A *Journal Title*."),
            "A Journal Title. Journal Title.",
        )
        self.assertEqual(
            rule._carry_labels("A Journal Title.", "A *Journal Title*. *ФОРСАЙТ*"), "A *Journal Title*."
        )

    def test_conflicting_or_incomplete_dois_are_not_guessed(self):
        a, _ = fixture()
        for raw in (
            "doi: 10.1000/aa",
            "https://doi.org/10.1000/end-",
            "doi: 10.1000/(split",
            "doi: 10.1000/two doi: 10.1000/other",
            "doi: 10.1000/",
            "https://doi.org/10.1000/first#fragment",
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(rule._printed_doi([rule.replace(a.rows(1)[1], text=raw)]))

    def test_discretionary_doi_hyphen_never_changes_existing_complete_reading(self):
        a, m = fixture()
        a.pages[0]["lines"][1][-1] += "xyz-"
        m["references"][0].update(raw=a.rows(1)[1].text + "aBc.23", doi="10.1000/xyzaBc.23")
        rule.apply(a, m, "ru")
        self.assertEqual(m["references"][0]["doi"], "10.1000/xyzaBc.23")
        self.assertEqual(m["references"][0]["year"], "2021a")

    def test_url_hyphen_needs_unique_intact_reading(self):
        first = "https://article.invalid/choices-research-"
        tail = "publication"
        short = first[:-1] + tail
        full = first + tail
        for witnesses, expected in (([], short), ([short], short), ([short, full], short), ([full], full)):
            with self.subTest(witnesses=witnesses):
                a, _ = fixture()
                a.pages[0]["lines"][1][-1] = "Статья. " + first
                a.pages[0]["lines"][2][-1] = tail + "."
                a.pages[0]["lines"][3][-1] = " ".join(witnesses)
                value, proof = rule._whole_url(a, a.rows(1)[1:3], short, {})
                self.assertEqual(value, expected)
                self.assertEqual(bool(proof), expected == full)
                if proof:
                    self.assertEqual(proof[0]["page"], 1)
                    self.assertIn(full, proof[0]["quote"])

    def test_order_moves_original_link_with_its_own_work(self):
        a, m = fixture()
        m["references"].reverse()
        m["citation_spans"][0]["linked_refs"][0]["index"] = 2
        m["references"][2]["num"] = 51
        m["citation_spans"][0]["linked_refs"][0]["num"] = 51
        before = deepcopy(m)
        rule.apply(a, m, "ru")
        self.assertEqual(a.evidence["printed_refcheck"]["old_to_new"], [2, 1, 0])
        link = m["citation_spans"][0]["linked_refs"][0]
        self.assertEqual(link, dict(index=0, num=51, uid="block0", reason="keep"))
        self.assertEqual(
            m["citation_spans"][0]["citation_text"], before["citation_spans"][0]["citation_text"]
        )
        self.assertEqual(m["references"][link["index"]]["uid"], "block0")
        self.assertEqual(a.evidence["printed_refcheck"]["old_citations"]["0"], before["citation_spans"][0])
        self.assertTrue(reference_overlap._valid(m["citation_spans"], m["references"]))

    def test_ocr_missing_no_new_claims(self):
        a, m = fixture(False)
        prior = deepcopy(m)
        rule.apply(a, m, "ru")
        self.assertEqual(m, prior)
        self.assertFalse(a.changes)

    def test_reviewed_entry_does_not_change(self):
        a, m = fixture()
        first = m["references"][0]
        first["source_review"] = dict(page=1)
        prior = deepcopy(first)
        rule.apply(a, m, "ru")
        self.assertEqual(m["references"][0], prior)
        self.assertEqual(m["references"][1]["year"], "2020б")

    def test_guard_conditions_and_malformed_links(self):
        for guard in (
            "manual",
            "manual_note",
            "protected",
            "field",
            "source",
            "candidate",
            "wrong_page",
            "span",
            "ref",
            "footnote",
            "notes",
            "broken_index",
            "broken_uid",
            "broken_num",
            "untagged",
            "missing_entry",
            "ambiguous_alignment",
        ):
            with self.subTest(guard=guard):
                a, m = fixture()
                span = m["citation_spans"][0]
                link = span["linked_refs"][0]
                first = m["references"][0]
                if guard in ("manual", "manual_note", "protected"):
                    m[guard] = True
                if guard == "field":
                    a.protected = {"references"}
                if guard == "source":
                    a.incomplete_source = True
                if guard == "candidate":
                    span["candidate_refs"] = [0]
                if guard == "wrong_page":
                    first["page"] = 2
                if guard == "span":
                    span["manual"] = True
                if guard == "ref":
                    first["protected"] = True
                if guard == "footnote":
                    first["style"] = "footnote"
                if guard == "notes":
                    span["linked_notes"] = [0]
                if guard == "broken_index":
                    link["index"] = False
                if guard == "broken_uid":
                    link["uid"] = "unknown"
                if guard == "broken_num":
                    link["num"] = 9
                if guard == "missing_entry":
                    m["references"].pop()
                if guard == "ambiguous_alignment":
                    m["references"][1]["raw"] = first["raw"]
                prior = deepcopy(m)
                rule.apply(a, m, None if guard == "untagged" else "ru")
                self.assertEqual(m, prior)
                self.assertFalse(a.changes)


if __name__ == "__main__":
    unittest.main()
