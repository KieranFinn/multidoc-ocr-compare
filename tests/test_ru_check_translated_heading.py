"""A preface signed by the translation editor is distinct from the paper."""

import unittest
from layoutx.ru import headings
from layoutx.ru.source import Article


def row(t, y, sz=12, bold=False):
    return [65, y, 478, y + sz, sz, 16 if bold else 0, 1, t]


def page(rows):
    return {"w": 590, "h": 835, "lines": rows}


def run(intro=True, duplicate=False, wrong_author=False, translator=True, same=False, original=False):
    first = [
        row("[Статьи]", 35, 18, True),
        row("Иванова И.", 57, 11),
        row("О развитии", 71, 11),
        row("ПРЕДИСЛОВИЕ РЕДАКТОРА", 150, 16, True),
        row("Александр Васильев", 220, 12, True),
        row("(научный редактор перевода)" if intro else "(научный консультант)", 240),
        row("Аннотация:" if original else "Введение", 280),
        row("Рассмотрим ситуацию.", 310),
    ]
    translated = [
        row("О ЧТЕНИИ" if same else "О РАЗВИТИИ", 145, 16, True),
        row("Петров П." if wrong_author else "Иванова И.", 200, 12, True),
        row("Переводчики:" if translator else "Редактор:", 250),
        row("Аннотация:", 280),
    ]
    pages = [page(first), page([]), page(translated)]
    if duplicate:
        pages.append(page(translated))
    a = Article({"sha256": "0" * 64, "pages": pages}, ".")
    a.profile = "media"
    a._ocr = {p: {} for p in range(1, a.count + 1)}
    m = {}
    headings.apply(a, m)
    return m["title"], a


class TranslationTitle(unittest.TestCase):
    def test_article_after_editorial_introduction(self):
        t, a = run()
        self.assertEqual((t["page"], t["value"]), (3, "О РАЗВИТИИ"))
        self.assertEqual(a.start, 1)
        self.assertEqual(a.evidence["title"]["page"], 3)
        self.assertEqual(a.evidence["title"]["rule"], "ru_translated_title")

    def test_no_override_with_weak_or_conflicting_signal(self):
        for kw in (
            dict(intro=False),
            dict(duplicate=True),
            dict(wrong_author=True),
            dict(translator=False),
            dict(same=True),
            dict(original=True),
        ):
            with self.subTest(kw=kw):
                t, a = run(**kw)
                self.assertEqual((t["page"], t["value"]), (1, "ПРЕДИСЛОВИЕ РЕДАКТОРА"))
                self.assertEqual(a.evidence["title"]["rule"], "ru_printed_title")
