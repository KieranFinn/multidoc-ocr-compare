"""A closing writing credit must not include a separate photographer or a press office."""

import unittest
from layoutx.ru import people, affiliations, byline_recheck
from layoutx.ru.source import Article


def row(value, y, size=10, flags=6):
    return [70, y, 510, y + size, size, flags, 1, value]


def case():
    first = [row("Международная научная конференция", 40, 20, 20)]
    last = [
        row("Окончание статьи.", 250, 10, 4),
        row("Текст: Ирина Панова, Василий Петров,", 320),
        row("Анна Смирнова, Алексей Семёнов", 332),
        row("Фото: Игорь Александров, пресс-служба университета", 351),
        row("International Academic Conference", 406, 16, 20),
    ]
    a = Article(
        {"sha256": "", "pages": [{"w": 580, "h": 822, "lines": lines} for lines in [first, last]]}, "."
    )
    a.title_rows = a.first[:1]
    a.profile = "foresight"
    a._ocr[1] = {"w": 580, "h": 822, "unified": []}
    a._ocr[2] = {
        "w": 580,
        "h": 822,
        "unified": [
            {
                "type": "Text",
                "uid": "text",
                "box": [70, 295, 510, 342],
                "main_text": "Окончание статьи. " + last[1][-1] + " " + last[2][-1],
            },
            {"type": "Text", "uid": "photo", "box": [70, 349, 510, 365], "main_text": last[3][-1]},
        ],
    }
    return a


class CreditsTests(unittest.TestCase):
    def test_two_lines_preserve_order_and_exclude_photo(self):
        a = case()
        m = {"authors": [], "affiliations": ["Университет участника"], "abstain": True}
        people.apply(a, m)
        affiliations.apply(a, m)
        byline_recheck.apply(a, m)
        self.assertEqual(
            [u["name"] for u in m["authors"]],
            ["Ирина Панова", "Василий Петров", "Анна Смирнова", "Алексей Семёнов"],
        )
        self.assertTrue(
            all(u["role"] == "Текст" and u["page"] == 2 and u["affiliation"] is None for u in m["authors"])
        )
        self.assertEqual(m["authors"][2]["evidence"]["line"], a.rows(2)[2].text)
        self.assertEqual(a.evidence["text_credit"]["excluded"]["quote"], a.rows(2)[3].text)
        self.assertNotIn("authors", a.absences)
        self.assertEqual(a.absences["affiliations"]["reason"], "仅有撰稿署名，原页未列作者机构。")
        self.assertEqual(a.absences["affiliations"]["pages"], [2])
        self.assertFalse(m["affiliations"])
        self.assertFalse(m["abstain"])

    def test_single_line_signed_credit(self):
        a = case()
        page = a.pages[-1]["lines"]
        page[1][-1] = "Текст: Елизавета Ванина"
        del page[2]
        a._ocr[2]["unified"][0]["main_text"] = page[1][-1]
        self.assertEqual([v[1] for v in people._closing_text_credit(a)], ["Елизавета Ванина"])

    def test_ambiguous_labels_and_ocr_rejected(self):
        for kind in (
            "profile",
            "mixed_role",
            "missing_photo",
            "only_photo",
            "missing_ocr",
            "wrong_ocr",
            "organisation",
            "body_text",
            "untitled",
            "bad_spacing",
            "incomplete_source",
            "unclosed_list",
            "duplicate",
        ):
            with self.subTest(kind=kind):
                a = case()
                lines = a.pages[-1]["lines"]
                if kind == "profile":
                    a.profile = "school"
                if kind == "mixed_role":
                    lines[1][-1] = "Текст и фото: Анна Смирнова"
                if kind == "missing_photo":
                    del lines[3]
                if kind == "only_photo":
                    del lines[1:3]
                if kind == "missing_ocr":
                    a._ocr[2]["unified"].clear()
                if kind == "wrong_ocr":
                    a._ocr[2]["unified"][0]["main_text"] = "Текст: Неизвестный Автор"
                if kind == "organisation":
                    lines[2][-1] = "Редакция Журнала"
                if kind == "body_text":
                    lines[1][5] = 4
                if kind == "untitled":
                    a.title_rows = []
                if kind == "bad_spacing":
                    lines[2][1] += 18
                if kind == "incomplete_source":
                    a.incomplete_source = True
                if kind == "unclosed_list":
                    lines[2][-1] += ","
                if kind == "duplicate":
                    lines[2][-1] = "Василий Петров"
                self.assertFalse(people._closing_text_credit(a))
                self.assertNotIn("text_credit", a.evidence)

    def test_failed_ocr_does_not_certify_absent_signature(self):
        a = case()
        a._ocr[2]["unified"].clear()
        m = {"authors": []}
        people.apply(a, m)
        self.assertNotIn("authors", a.absences)
        self.assertEqual(m["authors"], [])
