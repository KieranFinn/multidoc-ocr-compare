"""Regression cases for bylines, author notes and documented omissions."""

import tempfile
import unittest
from pathlib import Path

from layoutx.ru import affiliations, people
from layoutx.ru.source import Article, read_pdf


def line(text, y, *, size=10, x=60, end=360, flags=0):
    return [x, y, end, y + size, size, flags, int(y), text]


def article(profile, lines, *extra, title=0, superscripts=None):
    pages = [{"w": 600, "h": 820, "lines": rows} for rows in (lines, *extra)]
    if superscripts:
        pages[0]["superscripts"] = superscripts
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
    def test_informatics_star_and_cyrillic_marker_and_glued_label(self):
        a = article(
            "informatics",
            [
                line("Информационные системы", 80, size=18),
                line("И.В. Орлова", 140, size=14, end=175),
                line("a*", 140, size=7, x=176, end=186),
                line("П.С. Котов", 185, size=14, end=150),
                line("с", 185, size=7, x=151, end=159),
                line("a Московский университет", 237, size=9),
                line("cИнститут информатики", 251, size=9),
            ],
        )
        m = parse(a)
        self.assertEqual([u["affiliation"] for u in m["authors"]], ["Московский университет", "Институт информатики"])
        self.assertNotIn("author_affiliation", a.flags)

    def test_demography_several_numbered_institutions_on_one_line(self):
        a = article(
            "demography",
            [
                line("Динамика населения", 80, size=18),
                line("АННА ОРЛОВА1, ИВАН КОТОВ2", 124, size=12),
                line("1 ИНСТИТУТ ДЕМОГРАФИИ; 2 РОССИЙСКАЯ ЭКОНОМИЧЕСКАЯ ШКОЛА", 604, size=9),
            ],
        )
        m = parse(a)
        self.assertEqual([u["affiliation"] for u in m["authors"]], ["ИНСТИТУТ ДЕМОГРАФИИ", "РОССИЙСКАЯ ЭКОНОМИЧЕСКАЯ ШКОЛА"])

    def test_conflicting_marker_requires_independent_evidence_and_stays_flagged(self):
        front = [
            line("Информационные системы", 80, size=18),
            line("И.В. Орлова", 140, size=14, end=175),
            line("a", 140, size=7, x=176, end=186),
            line("П.С. Котов", 185, size=14, end=150),
            line("e", 185, size=7, x=151, end=159),
            line("a Московский университет", 237, size=9),
            line("c Институт информатики", 260, size=9),
        ]
        a = article("informatics", front)
        self.assertIsNone(parse(a)["authors"][1]["affiliation"])
        self.assertIn("Котов", a.flags["author_affiliation"])
        role = line("Профессор, Институт информатики", 120)
        role[6] = 100
        b = article("informatics", front, [line("Котов Петр Сергеевич", 100), role])
        self.assertEqual(parse(b)["authors"][1]["affiliation"], "Институт информатики")
        self.assertIn("第 2 页", b.flags["author_affiliation"])

    def test_pdf_retains_raised_mark_without_rewriting_plain_text(self):
        import fitz

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "post.pdf"
            with fitz.open() as pdf:
                page = pdf.new_page()
                page.insert_text((100, 100), "Director", fontsize=12)
                end = 100 + fitz.get_text_length("Director", fontsize=12)
                page.insert_text((end, 96), "a", fontsize=7)
                page.insert_text((end + 4, 100), ", prof", fontsize=12)
                page.insert_text((100, 140), "Directora", fontsize=12)
                pdf.save(path)
            data = read_pdf(path)["pages"][0]
        self.assertEqual(data["lines"][0][-1], "Directora, prof")
        self.assertEqual(data["superscripts"], {"0": ("a", "Director, prof")})

    def test_foresight_shared_institution_stops_at_next_group(self):
        a = article(
            "foresight",
            [
                line("Будущее науки", 65, size=20),
                line("Анна Смирнова", 100, size=12, x=220, end=380, flags=16),
                line("Доцент, a@example.org", 117),
                line("Иван Петров", 145, size=12, x=215, end=385, flags=16),
                line("Аспирант, b@example.org", 162),
                line("Московский университет", 185),
                line("Ольга Волкова", 212, size=12, x=225, end=375, flags=16),
                line("Профессор, c@example.org", 230),
                line("Казанский институт экономики", 255),
                line("Аннотация", 290),
                line("Другой университет", 315),
            ],
        )
        m = parse(a)
        first, second = m["affiliations"]
        self.assertEqual([u["affiliation"] for u in m["authors"]], [first, first, second])

    def test_foresight_post_superscripts_preserve_the_printed_order(self):
        a = article(
            "foresight",
            [
                line("Будущее науки", 65, size=20),
                line("Анна Смирнова", 100, size=12, x=220, end=380, flags=16),
                line("Экспертb, аспиранта, a@example.org", 117),
                line("Иван Петров", 145, size=12, x=215, end=385, flags=16),
                line("Кафедра экономической социологииa, b@example.org", 162),
                line("a Московский университет", 192),
                line("b Казанский институт экономики", 215),
            ],
            superscripts={
                "2": ("b, а", "Эксперт, аспирант, a@example.org"),
                "4": ("a", "Кафедра экономической социологии, b@example.org"),
            },
        )
        m = parse(a)
        first, second = m["authors"]
        self.assertEqual(first["markers"], ["b", "a"])
        self.assertEqual(first["affiliation"], "Казанский институт экономики")
        self.assertEqual(
            [p["value"] for p in first["evidence"]["affiliations"]],
            ["Казанский институт экономики", "Московский университет"],
        )
        self.assertEqual(second["affiliation"], "Московский университет")
        self.assertIn("Кафедра экономической социологии", m["affiliations"])
        self.assertIn("социологииa", a.evidence["affiliations"]["quote"])
        self.assertNotIn("@", str(m["affiliations"]))
        # A flattened word ending is not proof of a raised letter.
        flat = article("foresight", a.pages[0]["lines"])
        self.assertIsNone(parse(flat)["authors"][0]["affiliation"])

    def test_foresight_columns_map_roman_numbers_independently_of_name_order(self):
        a = article(
            "foresight",
            [
                line("Будущее науки", 65, size=20),
                line("Анна СмирноваII, Иван ПетровI", 105, size=13, flags=16),
                line("I Доцент.", 420, size=9, end=244),
                line("II Профессор.", 420, size=9, x=310, end=545),
                line("E-mail: a@example.org", 430, size=9, end=246),
                line("E-mail: b@example.org", 430, size=9, x=310, end=545),
                line("Высшая школа", 456, size=9, end=244),
                line("Институт", 456, size=9, x=310, end=545),
                line("экономики", 466, size=9, end=244),
                line("права", 466, size=9, x=310, end=545),
            ],
        )
        m = parse(a)
        self.assertEqual(m["affiliations"], ["Высшая школа экономики", "Институт права"])
        self.assertEqual([u["affiliation"] for u in m["authors"]], list(reversed(m["affiliations"])))

    def test_foresight_unmatched_superscript_does_not_inherit_single_label(self):
        a = article(
            "foresight",
            [
                line("Будущее науки", 65, size=20),
                line("Анна Смирнова", 100, size=12, x=220, end=380, flags=16),
                line("Доцентb, a@example.org", 117),
                line("Иван Петров", 145, size=12, x=215, end=385, flags=16),
                line("Директорa, b@example.org", 162),
                line("a Московский университет", 193),
            ],
            superscripts={"2": ("b", "Доцент, a@example.org"), "4": ("a", "Директор, b@example.org")},
        )
        m = parse(a)
        self.assertIsNone(m["authors"][0]["affiliation"])
        self.assertEqual(m["authors"][1]["affiliation"], "Московский университет")

    def test_foresight_role_is_not_an_institution_and_school_name_is_complete(self):
        a = article(
            "foresight",
            [
                line("Будущее науки", 65, size=20),
                line("Анна Смирнова", 100, size=12, x=220, end=380, flags=16),
                line("Профессор, заведующая кафедрой, a@example.org", 117),
                line("Иван Петров", 145, size=12, x=215, end=385, flags=16),
                line("Заведующий лабораторией, b@example.org", 162),
                line("Аспирантская школа по менеджменту", 190),
            ],
        )
        m = parse(a)
        self.assertEqual(m["affiliations"], ["Аспирантская школа по менеджменту"])
        self.assertEqual([u["affiliation"] for u in m["authors"]], m["affiliations"] * 2)

    def test_foresight_two_unmarked_institutions_are_not_assigned_by_order(self):
        a = article(
            "foresight",
            [
                line("Будущее науки", 65, size=20),
                line("Анна Смирнова", 100, size=12, x=220, end=380, flags=16),
                line("Доцент, a@example.org", 117),
                line("Иван Петров", 145, size=12, x=215, end=385, flags=16),
                line("Директор, b@example.org", 162),
                line("Московский университет", 190),
                line("Казанский институт экономики", 215),
            ],
        )
        m = parse(a)
        self.assertEqual(len(m["affiliations"]), 2)
        self.assertEqual([u["affiliation"] for u in m["authors"]], [None, None])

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

    def test_school_subject_credits_keep_first_printed_names_and_locations(self):
        a = article(
            "school",
            [line("Городская олимпиада", 90, size=18)],
            [
                line("Задания по математике подготовили:", 140),
                line("Е.В.Мирова, А.Б. Котов,", 152),
                line("И.А.Львов", 164),
                line("ЗАДАЧИ", 184),
                line("Н.И.Смирнов пришёл в банк.", 198),
            ],
            [line("Материал подготовил А.Б.Котов", 118)],
            [line("Материал подготовила О.В.Петрова", 310)],
            [line("ЭССЕ", 130)],
            [line("Задания по экономике подготовили: П.С.Соколов, Е.В.Мирова", 315)],
        )
        m = parse(a)
        self.assertEqual(
            [(u["name"], u["page"]) for u in m["authors"]],
            [("Е.В.Мирова", 2), ("А.Б. Котов", 2), ("И.А.Львов", 2), ("О.В.Петрова", 4), ("П.С.Соколов", 6)],
        )
        self.assertEqual(m["authors"][1]["evidence"]["line"], "Е.В.Мирова, А.Б. Котов,")
        self.assertEqual(m["authors"][2]["box"], [60, 164, 360, 174])
        self.assertEqual(a.evidence["authors"]["page_end"], 6)
        self.assertTrue(all(u["affiliation"] is None for u in m["authors"]))
        self.assertEqual(a.absences["affiliations"]["pages"], [1, 2, 3, 4, 6])
        self.assertIn("分节", a.absences["affiliations"]["reason"])

    def test_school_repeated_credit_can_print_a_later_unit(self):
        a = article(
            "school",
            [line("Олимпиада", 90, size=18)],
            [line("Материал подготовил И.А.Львов", 130)],
            [line("Материал подготовил И.А.Львов", 130), line("Университет экономики", 143)],
        )
        m = parse(a)
        self.assertEqual(len(m["authors"]), 1)
        self.assertEqual(m["authors"][0]["affiliation"], "Университет экономики")
        self.assertNotIn("affiliations", a.absences)

    def test_school_credits_stop_at_exercise_gaps_and_bibliography(self):
        a = article(
            "school",
            [line("Олимпиада", 90, size=18)],
            [
                line("Материал подготовили: И.А.Львов, Н.П.Крылов,", 120),
                line("Задача 1. И.С.Иванов приобрёл 10 акций.", 132),
                line("О.Б.Павлов", 144, flags=16),
                line("Задания олимпиады подготовили:", 160),
                line("Л.В.Смирнова", 310, flags=16),
                line("Список литературы", 340),
                line("Материал подготовила М.М.Петрова", 355),
            ],
        )
        self.assertEqual([u["name"] for u in parse(a)["authors"]], ["И.А.Львов", "Н.П.Крылов"])

    def test_school_credits_do_not_replace_headline_authors(self):
        a = article(
            "school",
            [line("А.Б.Котов", 76, flags=16), line("Экономика в школе", 100, size=18)],
            [line("Материал подготовила О.В.Петрова", 310)],
            title=1,
        )
        self.assertEqual([u["name"] for u in parse(a)["authors"]], ["А.Б.Котов"])

    def test_school_credit_requires_adjacent_names_not_mentions_or_references(self):
        a = article(
            "school",
            [line("Олимпиада", 90, size=18)],
            [
                line("Материал подготовили учащиеся класса И.А.Львова.", 120, flags=16),
                line("Задания по экономике подготовили:", 190),
                line("Пример. Ученик Н.П.Крылов взял кредит.", 202, flags=16),
                line("Литература", 300),
                line("И.П.Петров", 314, flags=16),
            ],
        )
        self.assertFalse(parse(a).get("authors"))

    def test_school_unread_subject_credit_cannot_prove_authors_absent(self):
        a = article(
            "school",
            [line("Олимпиада по экономике", 90, size=18), line("Задания по экономике подготовили:", 720)],
            [line("А.Б.Котов", 110, flags=16)],
        )
        self.assertFalse(parse(a).get("authors"))
        self.assertNotIn("authors", a.absences)

    def test_school_section_list_preserves_note_marker_and_excludes_footnote(self):
        a = article(
            "school",
            [line("Олимпиада", 90, size=18)],
            [
                line("Задания олимпиады подготовили: И.А.Львов,", 120),
                line("Н.П.Крылов1, Е.С.Мирова.", 132),
                line("1 В прошлом году помогал О.Б.Павлов.", 146),
            ],
        )
        authors = parse(a)["authors"]
        self.assertEqual([u["name"] for u in authors], ["И.А.Львов", "Н.П.Крылов", "Е.С.Мирова"])
        self.assertEqual(authors[1]["markers"], ["1"])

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
