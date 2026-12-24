"""Regression cases for bylines, author notes and documented omissions."""

import unittest
from pathlib import Path

from layoutx.ru import affiliations, people
from layoutx.ru.source import Article


def line(text, y, *, size=10, x=60, end=360, flags=0):
    return [x, y, end, y + size, size, flags, int(y), text]


def article(profile, lines, *extra, title=0):
    pages = [{"w": 600, "h": 820, "lines": rows} for rows in (lines, *extra)]
    a = Article({"sha256": "test", "pages": pages}, Path(__file__).parent)
    a.profile = profile
    a.title_rows = [a.first[title]] if title is not None else []
    return a


def parse(a, meta=None):
    m = {} if meta is None else meta
    people.apply(a, m)
    affiliations.apply(a, m)
    return m


class RussianPeopleTests(unittest.TestCase):
    def test_interview_credit_does_not_transfer_institutions(self):
        a = article(
            "media",
            [
                line("[Интервью]", 35, size=18),
                line("ОБРАЗОВАНИЕ В РОССИИ", 125, size=16),
                line("Петров А. И.", 185, size=12, flags=16),
                line("Профессор Университета науки", 200),
                line("Интервьюер:", 225, size=12),
                line("Мирова Е.А.", 240, size=11, flags=16),
                line("Ответственный секретарь издания", 255),
                line("«Образование»", 268),
                line("Аннотация:", 300),
            ],
            title=1,
        )
        m = parse(a)
        self.assertEqual([u["role"] for u in m["authors"]], ["собеседник", "интервьюер"])
        self.assertEqual(m["authors"][0]["affiliation"], "Университета науки")
        self.assertIn("«Образование»", m["authors"][1]["affiliation"])

    def test_speaker_in_plain_interview_is_not_an_author(self):
        a = article(
            "society",
            [
                line("Интервью с экономистом", 100, size=18),
                line("Иванов И.Ю.: Как Вы относитесь к изменениям?", 130, size=14, flags=16),
                line("Кузнецов А.В.: По моему мнению...", 160, size=14, flags=16),
            ],
        )
        m = parse(a)
        self.assertEqual(m["authors"], [])
        self.assertIn("访谈", a.absences["authors"]["reason"])

    def test_ocr_roster_keeps_two_author_notes(self):
        a = article("media", [line("МЕДИА И ЧЕЛОВЕК", 120, size=16)])
        a._ocr[1] = {
            "w": 600,
            "h": 820,
            "unified": [
                {"box": [40, 45, 440, 90], "main_text": "[Научные статьи] Миров П.А., Орлова Е.В."},
                {
                    "box": [50, 190, 450, 400],
                    "main_text": (
                        "Миров П.А. Профессор Университета Культуры (Воронеж, Россия) a@example.org "
                        "Орлова Е.В. Доцент Института истории РАН b@example.org Аннотация: Проект фонда."
                    ),
                },
            ],
        }
        m = parse(a)
        self.assertEqual(m["affiliations"], ["Университета Культуры", "Института истории РАН"])
        self.assertEqual([u["affiliation"] for u in m["authors"]], m["affiliations"])

    def test_numbered_authors_and_private_contacts(self):
        a = article(
            "society",
            [
                line("РАЗВИТИЕ ОБРАЗОВАНИЯ", 100, size=18),
                line("Мирова Л.Н.12, Львов А.В.13", 135, size=14, flags=16),
                line("Ключевые слова", 180),
                line("11 Данный материал подготовлен на основе издания РСПП.", 615),
                line("12 Мирова Людмила Николаевна — профессор Московского университета", 640),
                line("E-mail: contact@example.org", 652),
                line("13 Львов Алексей Викторович – доцент Института экономики РАН", 680),
                line("Телефон: +7 (123) 456-78-90", 692),
            ],
        )
        m = parse(a)
        self.assertEqual([u["name"] for u in m["authors"]], ["Мирова Л.Н.", "Львов А.В."])
        self.assertEqual(m["affiliations"], ["Московского университета", "Института экономики РАН"])
        self.assertEqual([u["affiliation"] for u in m["authors"]], m["affiliations"])

    def test_reversed_notes_do_not_reassign_authors(self):
        a = article(
            "hse",
            [
                line("Финансовая политика", 90, size=16),
                line("Петров Н.А., Мирова А.А.", 120, size=12),
                line("1 Исследование осуществлено в рамках Программы НИУ ВШЭ", 510, size=9),
                line("Мирова Анна Андреевна – доцент Института истории РАН.", 545, size=9),
                line("Петров Николай Алексеевич – профессор Университета науки.", 580, size=9),
            ],
        )
        m = parse(a)
        self.assertEqual(m["authors"][0]["affiliation"], "Университета науки")
        self.assertEqual(m["authors"][1]["affiliation"], "Института истории РАН")
        self.assertEqual(len(m["affiliations"]), 2)

    def test_cyrillic_and_latin_markers(self):
        a = article(
            "informatics",
            [
                line("Информационные системы", 100, size=18),
                line("Е.А. Смирнова", 140, size=15, end=175),
                line("a,b", 140, size=7, x=176, end=189),
                line("М.Ю. Котов", 185, size=15, end=150),
                line("b", 185, size=7, x=151, end=160),
                line("а Московский университет", 260, size=9),
                line("b Институт информатики", 290, size=9),
            ],
        )
        m = parse(a)
        self.assertEqual(m["authors"][0]["markers"], ["a", "b"])
        self.assertEqual(m["authors"][0]["affiliation"], "Московский университет")
        self.assertEqual(m["authors"][1]["affiliation"], "Институт информатики")

    def test_editorial_board_is_not_book_authorship(self):
        a = article(
            "school",
            [
                line("Новинки «Вита-Пресс» для школы", 90, size=16),
                line("Е.И.Смирнов, П.А.Иванов", 450, flags=16),
            ],
        )
        m = parse(a, {"authors": [{"name": "ложный автор"}], "affiliations": ["Банк"]})
        self.assertEqual(m["authors"], [])
        self.assertEqual(m["affiliations"], [])
        self.assertIn("书目", a.absences["authors"]["reason"])
        self.assertIn("affiliations", a.absences)

    def test_unknown_layout_is_not_proof_of_absence(self):
        a = article("society", [line("ФИНАНСОВЫЙ РЫНОК", 90, size=16)])
        parse(a)
        self.assertFalse(a.absences)

    def test_interview_with_unread_credit_is_not_unsigned(self):
        a = article(
            "society", [line("Интервью с экономистом", 90, size=16), line("Беседовала Анна Мирова", 730)]
        )
        parse(a)
        self.assertNotIn("authors", a.absences)

    def test_final_page_signature(self):
        a = article(
            "school",
            [line("Олимпиада по экономике", 90, size=18)],
            [line("Материал подготовили: И.А.Львов, Н.П.Крылов", 210)],
        )
        m = parse(a)
        self.assertEqual(len(m["authors"]), 2)
        self.assertEqual(a.evidence["authors"]["page"], 2)
        self.assertEqual(m["affiliations"], [])
        self.assertIn("名单", a.absences["affiliations"]["reason"])

    def test_school_credit_keeps_inline_affiliation(self):
        a = article(
            "school",
            [line("Олимпиада по экономике", 90, size=18)],
            [
                line("Авторы заданий", 120),
                line("Е.В.Мирова, преподаватель кафедры экономики МИОО", 140),
                line("И.А.Львов, доцент Института финансов", 160),
            ],
        )
        m = parse(a)
        self.assertEqual(len(m["authors"]), 2)
        self.assertIn("МИОО", m["authors"][0]["affiliation"])
        self.assertIn("Института финансов", m["authors"][1]["affiliation"])

    def test_author_in_parenthetical_email_not_split_from_post(self):
        a = article(
            "demography",
            [
                line("ДЕМОГРАФИЧЕСКИЕ ИССЛЕДОВАНИЯ", 100, size=16),
                line("ИВАН МИРОВ", 130, size=11),
                line("ИВАН ПЕТРОВИЧ МИРОВ (user@example.org), НАЦИОНАЛЬНЫЙ УНИВЕРСИТЕТ", 600, size=7),
                line("«ВЫСШАЯ ШКОЛА ЭКОНОМИКИ», РОССИЯ.", 610, size=7),
                line("СТАТЬЯ ПОДГОТОВЛЕНА В РАМКАХ ПРОЕКТА", 635, size=7),
                line("ИНСТИТУТА ИСТОРИИ РАН.", 645, size=7),
            ],
        )
        m = parse(a)
        self.assertEqual(m["affiliations"], ["НАЦИОНАЛЬНЫЙ УНИВЕРСИТЕТ «ВЫСШАЯ ШКОЛА ЭКОНОМИКИ»"])

    def test_historical_author_is_not_the_commentator(self):
        a = article(
            "demography",
            [
                line("ДЕМОГРАФИЯ", 90, size=16),
                line("ИВАН МИРОВ", 130, size=11),
                line("ИВАН МИРОВ (1860-1920).", 625, size=7),
                line("* ПРЕДИСЛОВИЕ И КОММЕНТАРИИ.", 642, size=7),
                line("ПАВЕЛ ЛЬВОВ. МОСКОВСКИЙ УНИВЕРСИТЕТ.", 652, size=7),
            ],
        )
        m = parse(a)
        self.assertEqual([u["name"] for u in m["authors"]], ["ИВАН МИРОВ"])
        self.assertFalse(m["affiliations"])
        self.assertIn("生卒年", a.absences["affiliations"]["reason"])

    def test_split_foresight_columns(self):
        a = article(
            "foresight",
            [
                line("Эволюция образования", 90, size=18),
                line("Мария Орлова", 125, size=13, flags=16),
                line("Компании и банки в настоящее время", 460, size=12, end=245),
                line("Мария Орлова — доцент", 462, size=9, x=310, end=495),
                line("применяют новые методы.", 472, size=12, end=245),
                line("Университета наук", 474, size=9, x=310, end=495),
                line("E-mail: docent@example.org", 485, size=9, x=310, end=495),
            ],
        )
        self.assertEqual(parse(a)["affiliations"], ["Университета наук"])

    def test_media_two_column_roster(self):
        a = article(
            "media",
            [
                line("НОВЫЕ МЕДИА", 100, size=16),
                line("Крылова Н.А.", 150, size=12, end=150, flags=16),
                line("Миров П.В.", 150, size=12, x=320, end=405, flags=16),
                line("Московский университет", 170, end=220),
                line("Казанский институт", 170, x=320, end=484),
                line("журналистики", 182, end=190),
                line("социологии", 182, x=320, end=440),
                line("Аннотация", 220),
            ],
        )
        m = parse(a)
        self.assertEqual(
            m["affiliations"], ["Московский университет журналистики", "Казанский институт социологии"]
        )
        self.assertEqual([u["affiliation"] for u in m["authors"]], m["affiliations"])

    def test_translation_does_not_inherit_translator_institution(self):
        a = article(
            "media",
            [
                line("Брукс М.", 50, size=11),
                line("ПЕРЕВОД", 125, size=16),
                line("Переводчики", 180, size=12),
                line("Крылова Н.А.", 200, size=11, flags=16),
                line("Московский институт", 220),
                line("Я почётный профессор Университета Калифорнии. В 1980 году", 290, size=12),
                line("я защитил диссертацию.", 303, size=12),
                line("Затем я преподавал.", 315, size=12),
            ],
            title=1,
        )
        m = parse(a)
        self.assertEqual([u["name"] for u in m["authors"]], ["Брукс М."])
        self.assertEqual(m["affiliations"], ["Университета Калифорнии"])


if __name__ == "__main__":
    unittest.main()
