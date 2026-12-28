"""Bibliography copies of independently published works in Russian notes."""

import copy
import unittest
from pathlib import Path

from layoutx.ru.note_works import apply
from layoutx.ru.source import Article


def make(*texts):
    pages = []
    notes = []
    for p, raw in enumerate(texts, 1):
        pages.append(
            {
                "w": 595,
                "h": 842,
                "lines": [
                    [50, 90, 490, 104, 12, 0, 1, "Пример в тексте1."],
                    [50, 700, 520, 711, 8, 0, 9, "1 " + raw],
                ],
                ("superscripts" if p == 1 else "note_markers"): {"0": ("1", "Пример в тексте.")},
            }
        )
        notes.append(
            {
                "page": p,
                "num": "1",
                "uid": f"u{p}_1",
                "box": [50, 700, 520, 711],
                "raw": raw,
            }
        )
    a = Article({"sha256": "test", "pages": pages}, Path(__file__).parent)
    a.profile = "school"
    m = {"references": [], "footnote_refs": notes, "citation_spans": [{"page": 1}]}
    return a, m


class PrintedNoteWorks(unittest.TestCase):
    def test_author_and_issue_range_are_separate_from_pages(self):
        a, m = make("См., например: Орлов А.В., Котова Ю.Н. Научная школа // Обзор. – 2009. – № 1 – 2.")
        notes, cites = copy.deepcopy(m["footnote_refs"]), m["citation_spans"]
        apply(a, m)
        (r,) = m["references"]
        self.assertEqual(r["authors"], ["Орлов А.В.", "Котова Ю.Н."])
        self.assertEqual((r["title"], r["source"], r["year"]), ("Научная школа", "Обзор", "2009"))
        self.assertEqual((r["issue"], r["pages"], r["style"]), ("1-2", None, "footnote"))
        self.assertEqual(m["footnote_refs"], notes)
        self.assertIs(m["citation_spans"], cites)
        existing = m["references"]
        apply(a, m)
        self.assertIs(m["references"], existing)

    def test_edited_book_and_journal_without_authors(self):
        a, m = make(
            "Антология литературы. Ред. П. Котов. М., 2002.",
            "См. также: Издания «Пресса» в 2009/10 учебном году // Журнал. – 2009. – № 3.",
        )
        apply(a, m)
        first, second = m["references"]
        self.assertEqual(first["editor"], "П. Котов")
        self.assertFalse(first["authors"] or second["authors"])
        self.assertEqual(second["year"], "2009")
        self.assertEqual(second["issue"], "3")

    def test_source_must_have_a_body_anchor_and_agree_with_pdf(self):
        a, m = make("Котов П.Г. История печати. – М.: Книга, 2002. С. 24.")
        a.pages[0].pop("superscripts")
        apply(a, m)
        self.assertFalse(m["references"])
        a._ocr[1] = {
            "w": 595,
            "h": 842,
            "unified": [
                {
                    "main_text": "Об этом говорили Котов и др. в работе ^{1}.",
                    "box": [50, 90, 490, 104],
                }
            ],
        }
        m["footnote_refs"][0]["raw"] = m["footnote_refs"][0]["raw"].replace("2002", "2003")
        apply(a, m)
        self.assertFalse(m["references"])
        m["footnote_refs"][0]["raw"] = m["footnote_refs"][0]["raw"].replace("2003", "2002")
        apply(a, m)
        self.assertEqual(m["references"][0]["pages"], "24")
        self.assertEqual(a.evidence["references"]["note_links"][0]["anchor"]["source"], "ocr")

    def test_deduplicate_complete_imprints_but_keep_all_anchors(self):
        a, m = make(
            "Данные науки: Стат. сб. – М.: ВШЭ, 2006. С. 33.",
            "Составлено по: Данные науки: Стат. сб. – М.: ВШЭ, 2006. С. 84.",
        )
        apply(a, m)
        self.assertEqual(len(m["references"]), 1)
        links = a.evidence["references"]["note_links"]
        self.assertEqual([(x["page"], x["ref_index"]) for x in links], [(1, 0), (2, 0)])
        self.assertEqual(len(m["footnote_refs"]), 2)

    def test_reference_after_quotation_can_be_on_following_page(self):
        a, m = make(
            "Свидетель говорит «его главный аргумент",
            "связан с условиями жизни» (Лисов Д. Н. 1891. История города. Кострома: Типография; 88).",
        )
        one, two = m["footnote_refs"]
        one.update(page_end=2, raw=one["raw"] + " " + two["raw"])
        m["footnote_refs"] = [one]
        apply(a, m)
        (r,) = m["references"]
        self.assertEqual(
            (r["page"], r["title"], r["authors"]),
            (2, "История города", ["Лисов Д. Н."]),
        )
        self.assertEqual(a.evidence["references"]["note_links"][0]["page"], 1)

    def test_exclusions(self):
        a, m = make(
            "См.: Школа. – 2008. – № 4.",
            "Иванов А.Б. О русской живописи. 1999.",
            "Источник: Иванов А.Б. О русской живописи. – М.: Пресс, 1997.",
            "Рецензия на книгу Иванова А.Б. – М.: Пресс, 1997.",
            "Перевод с англ.: Smith P. Writing and Editing. Boston: Learning, 2010.",
            "Доклад автора доступен по адресу https://www.example.org/paper.pdf",
            "Благодарим коллег за поддержку данной публикации.",
            "Там же. С. 30.",
        )
        apply(a, m)
        self.assertFalse(m["references"] or a.changes)
        a, m = make("Орлов А.В. Экономика и школа. М.: Пресс, 2006.")
        m["footnote_refs"][0]["num"] = "*"
        apply(a, m)
        self.assertFalse(m["references"])
