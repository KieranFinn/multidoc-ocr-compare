"""Printed side notes must have raised callouts in the article column."""

import unittest
from pathlib import Path

from layoutx.ru.sidenotes import add_side_notes
from layoutx.ru.source import Article


def row(text, y, size=10, x=40):
    return [x, y, x + (95 if x < 100 else 320), y + size, size, 0, int(y), text]


def make(*pages):
    a = Article(
        {
            "sha256": "test",
            "pages": [{"w": 595, "h": 842, "lines": content} for content in pages],
        },
        Path(__file__).parent,
    )
    a.profile = "media"
    return a


def run(a, m):
    rows = [line for p in range(1, a.count + 1) for line in a.rows(p)]
    add_side_notes(a, m, rows)


class RussianMarginNotes(unittest.TestCase):
    def test_rejoin_split_url_without_removing_sentence_space(self):
        a = make(
            [
                row("Обзор1.", 150, x=168),
                row("1", 380),
                row("См. http://media.", 395, 6),
                row("md/123.", 402, 6),
                row("htm. Другой материал.", 409, 6),
            ]
        )
        a.pages[0]["superscripts"] = {"0": ("1", "Обзор.")}
        meta = {}
        run(a, meta)
        self.assertEqual(
            meta["footnote_refs"][0]["raw"],
            "См. http://media.md/123.htm. Другой материал.",
        )

    def test_multiple_notes_survive_interleaved_columns_and_following_page(self):
        a = make(
            [
                row("Ранее в докладе1 обсуждался метод2.", 280, x=160),
                row("1", 325),
                row("К вопросу о роли комму-", 340, 6),
                row("Продолжение речи.", 344, x=160),
                row("никации в обществе.", 347, 6),
                row("Магистр социологии", 400, 6),
            ],
            [
                row("2", 44),
                row("Другие материалы по теме.", 59, 6),
                row("Новые результаты3.", 190, x=168),
                row("3", 250),
                row("Материалы конференции.", 264, 6),
            ],
        )
        a.pages[0]["superscripts"] = {"0": ("1, 2", "Ранее в докладе обсуждался метод.")}
        a.pages[1]["note_markers"] = {"2": ("3", "Новые результаты.")}
        cites = [{"page": 1, "sentence": "Ссылка"}]
        meta = {"citation_spans": cites, "footnote_refs": []}
        run(a, meta)
        notes = meta["footnote_refs"]
        self.assertEqual([(r["num"], r["page"]) for r in notes], [("1", 1), ("2", 2), ("3", 2)])
        self.assertEqual(notes[0]["raw"], "К вопросу о роли коммуникации в обществе.")
        self.assertEqual(meta["footnote_ref_validation"]["per_page"], {"1": 1, "2": 2})
        self.assertEqual(a.evidence["footnote_refs"]["anchors"][1]["page"], 1)
        self.assertIs(meta["citation_spans"], cites)

    def test_existing_note_is_never_replaced(self):
        a = make(
            [
                row("Текст1.", 200, x=168),
                row("1", 245),
                row("Заметка к статье.", 260, 6),
            ]
        )
        a.pages[0]["superscripts"] = {"0": ("1", "Текст.")}
        old = [{"page": 1, "num": "1", "raw": "Проверено вручную"}]
        meta = {"footnote_refs": old}
        run(a, meta)
        self.assertIs(meta["footnote_refs"], old)
        self.assertFalse(a.changes)

    def test_caption_unraised_digit_unknown_number_and_other_journal_are_excluded(self):
        a = make(
            [
                row("Текст1. Спорный метод2", 150, x=160),
                row("1", 300),
                row("[РИС] 1. Важная схема", 315, 6),
                row("2", 380),
                row("Материалы конференции.", 395, 6),
                row("3", 430),
                row("Примечание без сноски.", 445, 6),
            ]
        )
        a.pages[0]["superscripts"] = {"0": ("1", "Текст. Спорный метод2")}
        meta = {}
        run(a, meta)
        self.assertNotIn("footnote_refs", meta)
        a.profile = "school"
        a.pages[0]["superscripts"] = {"0": ("2", "Текст1. Спорный метод")}
        run(a, meta)
        self.assertFalse(meta)

    def test_flattened_cache_requires_ocr_and_matching_main_text(self):
        a = make(
            [
                row("Доклад в пятницу2.", 250, x=175),
                row("2", 337),
                row("Отчет о конференции.", 352, 6),
            ]
        )
        a._ocr[1] = {
            "w": 595,
            "h": 842,
            "unified": [{"box": [175, 250, 440, 270], "main_text": "Другое слово<sup>2</sup>."}],
        }
        meta = {}
        run(a, meta)
        self.assertFalse(meta)
        a._ocr[1]["unified"][0]["main_text"] = "Доклад в пятницу<sup>2</sup>."
        run(a, meta)
        self.assertEqual(meta["footnote_refs"][0]["num"], "2")
        self.assertEqual(a.evidence["footnote_refs"]["anchors"][0]["source"], "pdf+ocr")
