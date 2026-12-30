import unittest
from layoutx.ru.comparison import label_state, refstate, two_issues, with_subtitles, compare


class Equality(unittest.TestCase):
    def comp(self, k, a, b, pairs=()):
        return label_state(k, a, b, "", None, pairs)[0]

    def test_symmetry(self):
        for k, a, b in [
            ("title", "Кто — «автор»?", 'КТО – "Автор"'),
            ("title", "Рыночно‑ориентированный анализ", "Рыночно-ориентированный анализ."),
            ("abstract", "<jats:p>текст&nbsp;и *рынок* &amp; метод</jats:p>", "Текст и рынок & метод"),
            ("title_en", "A Study: Research", "a study research"),
            ("keywords", "Альфа\nНовая экономика\nБета", "Бета; новая экономика; альфа."),
            ("authors", "Елена Иванова\nКозлов А. Б.", "Иванова, Елена\nА.Б. Козлов"),
            ("affiliations", "Академия наук\nИнститут", "Институт\nАКАДЕМИЯ НАУК"),
            ("journal", "Издание", "Journal / Издание | ISSN: 1234-5678"),
            ("issue", "№ 01 – 02", "1-2"),
            ("volume", "Том 05", "5"),
            ("pages", "с. 0012 — 34", "12-34"),
            ("year", "2016 г.", "2016"),
            ("doi", " DOI: https://doi.org/10.1111/AA–1 ", "10.1111/aa-1"),
        ]:
            for u, v in ((a, b), (b, a)):
                with self.subTest(k=k, u=u):
                    self.assertEqual(self.comp(k, u, v), "format")

    def test_not_equal(self):
        for k, a, b in [
            ("title", "Тест", "Текст"),
            ("title", "Проба 1–2", "Проба 12"),
            ("title", "заём", "заем"),
            ("title", "A - B", "AB"),
            ("title_en", "Test X²", "Test X2"),
            ("abstract", "A+B", "AB"),
            ("abstract", "A 1.2", "A 12"),
            ("abstract", "M -4%", "M 4%"),
            ("abstract", "X < 13", "X > 13"),
            ("pages", "1-20", "120"),
            ("pages", "12-34", "12-35"),
            ("pages", "1 2-34", "12-34"),
            ("issue", "4(58)", "4"),
            ("issue", "4", "58"),
            ("year", "2022", "2023"),
            ("doi", "10.1111/X", "10.1111/X."),
            ("doi", "10.1111/X", "10.1111/10.1111/X"),
            ("doi", "10.1111/15-6", "10.1111/156"),
            ("keywords", "валюта\nкурс", "курс валюта"),
            ("keywords", "рынок\nрынок", "рынок"),
            ("keywords", "A;B", "A;C"),
            ("authors", "Иванов А.Б.", "Иванов Б.А."),
            ("authors", "Петр Петров\nЕлена Иванова", "Елена Иванова\nПетр Петров"),
            ("authors", "Иванов А.Б.", "Иванов А.В."),
            ("authors", "А. Иванов", "Антон Иванов"),
            ("authors", "Ган Ан", "Анна Ган"),
            ("authors", "Елена Иванова", "Elena Ivanova"),
            ("affiliations", "Два института", "Два\nинститута"),
        ]:
            for u, v in ((a, b), (b, a)):
                with self.subTest(k=k, u=u):
                    self.assertIn(self.comp(k, u, v), ("diff", "scope"))

    def test_ambiguity(self):
        self.assertEqual(
            self.comp("issue", "4", "58", two_issues({"proof": {"issue": {"quote": "2025 №4 (58)"}}})),
            "scope",
        )
        self.assertEqual(
            self.comp("issue", "4", "58", two_issues({"proof": {"issue": {"quote": "2025 №3 (58)"}}})), "diff"
        )
        self.assertEqual(self.comp("authors", "", "Нет, Нет"), "scope")
        self.assertEqual(label_state("title_en", "", "Тема статьи", "Тема статьи", None, ())[0], "scope")
        self.assertEqual(label_state("title", "", "НОВОСТИ", "", {"state": "原文未列"}, ())[0], "marked")
        self.assertEqual(label_state("title", "", "НОВОСТИ", "", {"state": "待核有候选"}, ())[0], "ext")

    def test_references(self):
        a = [dict(raw="A. *Title*, 2011. https://doi.org/10.1111/1")]
        r = dict(reference=[dict(unstructured="A. Title, 2011. DOI: 10.1111/1")], matches=[])
        self.assertEqual(refstate(r, a)[0], "format")
        self.assertEqual(r["matches"][0]["method"], "normalized")
        self.assertEqual(refstate(r, a + a)[0], "diff")
        r["reference"][0]["unstructured"] = "B. Other, 2011. DOI: 10.1111/1"
        r["matches"][0]["method"] = "doi"
        self.assertEqual(refstate(r, a)[0], "diff")
        self.assertEqual(r["sameText"], 0)

    def test_subtitle_alignment(self):
        raw = ["Исследования в городе", "City studies"]
        item = {
            "meta": dict(
                rawTitle=raw,
                subtitle="Рецензия на книгу: A Test, Volume III\nBook review: A Test, Volume III",
            ),
            "v": dict(title=raw[0], title_en=raw[1]),
        }
        parts = with_subtitles(item)
        self.assertEqual(parts["title_en"]["index"], 2)
        self.assertTrue(parts["title"]["text"].endswith("III"))
        item["meta"]["subtitle"] = "Рецензия на книгу: A Test, Volume III\n" + raw[0]
        self.assertNotIn("title_en", with_subtitles(item))

    def test_repeated_normalization_and_doi_guards(self):
        refs = [{"raw": "Smith, Jones (2020). Direct article. 10.1111/aaa", "doi": "10.1111/ccc"}]
        packet = {
            "reference": [{"unstructured": "SMITH, JONES (2020). DIRECT ARTICLE. 10.1111/aaa"}],
            "matches": [],
        }
        refstate(packet, refs)
        self.assertEqual(packet["matches"], [])
        refs[0]["doi"] = "10.1111/aaa"
        refstate(packet, refs)
        refstate(packet, refs)
        self.assertEqual(len(packet["matches"]), 1)
        packet["matches"] = []
        refstate(packet, refs + refs)
        self.assertEqual(packet["matches"], [])

    def test_does_not_drop_an_apostrophe(self):
        self.assertEqual(self.comp("abstract_en", "reforms’ targets", "reforms’targets"), "format")
        self.assertEqual(self.comp("abstract_en", "reforms’ targets", "reforms targets"), "diff")

    def test_use_each_paper_only_as_its_own_issue_witness(self):
        d = {"local": {"issue": "4"}, "proof": {"issue": {"quote": "№ 4 (58)"}}, "marks": {}}
        e = {"stat": {"issue": []}, "v": {"issue": "58"}}
        self.assertEqual(compare(d, "pub", e)["issue"][1], "twoIssues")
        d["proof"] = {}
        self.assertEqual(compare(d, "pub", e)["issue"][0], "diff")


if __name__ == "__main__":
    unittest.main()
