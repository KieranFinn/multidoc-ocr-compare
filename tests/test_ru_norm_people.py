"""Keep contributor credits apart from author institutions without dropping their evidence."""

import unittest
from pathlib import Path

from layoutx.ru import affiliations, people
from layoutx.ru.source import Article


def line(text, y, size=10, bold=False):
    return [62, y, 480, y + size, size, 16 if bold else 0, int(y), text]


def parse(profile, lines, more=False, seed=None):
    pages = [dict(w=595, h=842, lines=lines)]
    if more:
        pages.append(dict(w=595, h=842, lines=[line("Текст", 120)]))
    a = Article({"sha256": "test", "pages": pages}, Path(__file__).parent)
    a.profile = profile
    a.title_rows = [a.first[0]]
    m = seed if seed is not None else {}
    people.apply(a, m)
    affiliations.apply(a, m)
    return a, m


def society(*notes, signature="Иванова К.А.7"):
    return [line("ЭКОНОМИЧЕСКАЯ ИСТОРИЯ", 90, 18), line(signature, 122, 14, True), *notes]


class AuthorScopeTests(unittest.TestCase):
    def test_named_supervisor_is_not_a_second_author_post(self):
        for separator in [":", " –", " —", " -"]:
            credit = "Научный руководитель" + separator + " Соколов Иван Ильич – профессор кафедры истории"
            with self.subTest(separator=separator):
                a, m = parse(
                    "society",
                    society(
                        line("7 Иванова Кира Андреевна – студентка Московского университета", 635),
                        line(credit, 658),
                        line("Института современной истории", 670),
                    ),
                )
                self.assertEqual([u["name"] for u in m["authors"]], ["Иванова К.А."])
                self.assertEqual(m["affiliations"], ["Московского университета"])
                self.assertEqual(m["authors"][0]["affiliation"], m["affiliations"][0])
                proof = a.evidence["separate_credits"][0]
                self.assertEqual(proof["lines"][0]["text"], credit)
                self.assertEqual(proof["lines"][1]["text"], "Института современной истории")
                self.assertNotIn("affiliations", a.absences)

    def test_class_number_and_supervisor_do_not_supply_the_student_institution(self):
        a, m = parse(
            "society",
            society(
                line("7 Иванова Кира Андреевна — студентка группы ФА-01", 680),
                line("Научный руководитель - Орлова Ирина Ивановна — доцент", 692),
                line("кафедры управления", 704),
            ),
            more=True,
            seed={"affiliations": ["кафедры управления"]},
        )
        self.assertEqual(m["affiliations"], [])
        self.assertIsNone(m["authors"][0]["affiliation"])
        self.assertEqual(a.absences["affiliations"]["pages"], [1])
        self.assertIn("原文未列作者机构", a.absences["affiliations"]["reason"])
        self.assertEqual(len(a.evidence["separate_credits"][0]["lines"]), 3)

    def test_mismatched_student_mark_does_not_certify_absence(self):
        a, _ = parse(
            "society",
            society(
                line("9 Иванова Кира Андреевна — студентка группы ФА-01", 680),
                line("Научный руководитель - Орлова Ирина Ивановна — доцент кафедры права", 692),
            ),
        )
        self.assertNotIn("affiliations", a.absences)

    def test_byline_coauthor_is_not_excluded_by_job_label(self):
        rows = society(
            line("7 Иванова Кира Андреевна – студентка Московского университета", 635),
            line("Научный руководитель: Орлов Иван Ильич – доцент кафедры права", 669),
            signature="Иванова К.А.7, Орлов И.И.8",
        )
        a, m = parse("society", rows)
        self.assertEqual(len(m["authors"]), 2)
        self.assertTrue(any("кафедры права" in s for s in m["affiliations"]))
        self.assertNotIn("separate_credits", a.evidence)

    def test_job_with_no_separate_person_stays_with_the_author(self):
        a, m = parse(
            "society",
            society(
                line("7 Иванова Кира Андреевна – научный руководитель лаборатории института экономики", 668),
            ),
        )
        self.assertTrue(any("лаборатории института экономики" in s for s in m["affiliations"]))
        self.assertNotIn("separate_credits", a.evidence)

    def test_report_roster_is_evidence_not_part_of_the_institute_name(self):
        credit = "РОССИЯ. АВТОРЫ ДОКЛАДА: П.А. ПЕТРОВ, Н.В. ОРЛОВА."
        a, m = parse(
            "demography",
            [
                line("ДЕМОГРАФИЧЕСКАЯ ДИНАМИКА", 90, 14),
                line("ИНСТИТУТ ДЕМОГРАФИИ НИУ ВШЭ", 125, 12),
                line("ИНСТИТУТ ДЕМОГРАФИИ НАЦИОНАЛЬНОГО УНИВЕРСИТЕТА,", 565, 8),
                line(credit, 574, 8),
            ],
        )
        self.assertEqual([u["name"] for u in m["authors"]], ["ИНСТИТУТ ДЕМОГРАФИИ НИУ ВШЭ"])
        self.assertEqual(m["affiliations"], ["ИНСТИТУТ ДЕМОГРАФИИ НАЦИОНАЛЬНОГО УНИВЕРСИТЕТА"])
        self.assertEqual(m["authors"][0]["affiliation"], m["affiliations"][0])
        self.assertEqual(a.evidence["separate_credits"][0]["lines"][-1]["text"], credit)


if __name__ == "__main__":
    unittest.main()
