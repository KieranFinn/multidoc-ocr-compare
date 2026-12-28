import copy
import unittest

from layoutx.ru import printed_dates as dates
from layoutx.ru.source import Article


RU = (
    "Autor D.H., Dorn D. (2013) The growth of low-skill jobs // The American Economic Review. "
    "Vol. 103. № 5. P. 1553–1597. Режим доступа: https://example.org/jobs/1474, дата обращения 26.11.2017."
)
PT = (
    "Cardoso, L. (2011b). Educação e cultura popular. São Paulo: Imprensa. "
    "Disponível em: <https://example.org/ep>. Acesso em: 15 fev. 2017."
)
FR = (
    "Boutefeu, E. (2007a), « La nature en ville », Géoconfluences, "
    "https://example.fr/pub/234.htm, consulté le 10/02/2017."
)


def sample(text=RU, *, pdf=None, channels=3, old="2017", lang="ru", spans=()):
    page = dict(w=595, h=842, lines=[[52, 50, 520, 63, 10, 0, 0, pdf or text]])
    a = Article(dict(sha256="test", pages=[page]), ".")
    a.language = lang
    a.evidence["reference_years"] = {"changes": [dict(index=9, before="2018", after="2013")]}
    a.changes["reference_years"] = "previous"
    a.flags["references"] = "existing warning"
    a.absences["volume"] = "existing note"
    box = [52, 50, 520, 63]
    members = {f"ch{i}": [{"text": text}] for i in range(channels)}
    unified = [dict(uid="u0_3", box=list(box), type="Text", members=members)]
    a.ocr = lambda p: dict(w=595, h=842, unified=unified)
    row = dict(num=None, raw=text, style="authoryear", year=old, page=1, uid="u0_3", box=list(box))
    return a, dict(references=[row], citation_spans=list(spans), footnote_refs=[])


def run_sample(*args, **kwargs):
    a, m = sample(*args, **kwargs)
    dates.apply(a, m, a.language)
    return a, m["references"][0]


def citation(year, text):
    return dict(year=year, citation_text=text, linked_refs=[dict(index=0, num=None, uid="u0_3")])


class PrintedDateTest(unittest.TestCase):
    def test_page_label_and_compound_citation(self):
        a, row = run_sample(
            pdf=RU.replace("P. 1553", "Р. 1553"), spans=[citation("2009", "[Goos, 2009; Autor, Dorn, 2013]")]
        )
        self.assertEqual(row["year"], "2013")
        change = a.evidence["printed_dates"]["changes"][0]
        self.assertEqual(
            (change["before"], change["date_label"], change["secondary_role"]), ("2017", "(2013)", "access")
        )
        self.assertEqual((change["index"], change["page"], change["lines"]), (0, 1, [1, 1]))
        self.assertEqual(change["channels"], ["ch0", "ch1", "ch2"])
        self.assertEqual(row["raw"], RU)

    def test_edition_preserved(self):
        for text, lang, edition in [(PT, "pt", "2011b"), (FR, "fr", "2007a")]:
            with self.subTest(lang=lang):
                a, row = run_sample(text, lang=lang)
                self.assertEqual((row["year"], row["year_evidence"]["printed"]), (edition[:4], edition))

    def test_journal_doi(self):
        text = (
            "[7] Dupont A. A critical review of current practice. J Med Sci 2018;13(2):215–219. "
            "doi: 10.21037/jtd-2017-23."
        )
        a, row = run_sample(text, lang="fr")
        self.assertEqual(row["year"], "2018")
        self.assertEqual(a.evidence["printed_dates"]["changes"][0]["secondary_role"], "doi")

    def test_url(self):
        text = "McGee T., Gow G., 2018, A survey of new methods. Journal of Science, 12. URL : https://example.org/2017/details"
        a, row = run_sample(text, lang="fr")
        self.assertEqual(row["year"], "2018")
        self.assertEqual(a.evidence["printed_dates"]["changes"][0]["secondary_role"], "url")

    def test_dateline(self):
        text = "4. Открытие нового газопровода // РИА Новости. 21 декабря 2016 г. URL: https://example.org/x (дата обращения: 21.11.2017)."
        a, row = run_sample(text)
        self.assertEqual(row["year"], "2016")
        self.assertEqual(a.evidence["printed_dates"]["changes"][0]["date_label"], "21 декабря 2016")

    def test_no_event_or_approval_date(self):
        for first in (
            "Открытие проекта утверждено. 21 декабря 2016 г.",
            "Паспорт национальной программы, утв. 24 декабря 2016 г.",
            "Сообщение о развитии промышленности. 31.02.2016",
            "Исследование развития промышленности за 2016 год.",
        ):
            with self.subTest(first=first):
                text = first + " URL: https://example.org/data (дата обращения: 21.11.2017)."
                self.assertEqual(run_sample(text)[1]["year"], "2017")

    def test_ambiguous_years_and_body(self):
        for first in (
            "Dupont A. (2012) Earlier work cited in the text (2013).",
            "Le Monde. (2012) Results from 2011–2012. A report.",
            "Dupont A. (2012) First report. Gallot P. (2012) Second.",
            "Dupont A. (2012a) First report. Gallot P. (2012b) Second.",
            "Le bilan annuel de la société (2013) indique une baisse.",
            "Energy use and trends to 2030. Report of the committee.",
            "Revue des études sociales. Vol. 2012. Publications.",
        ):
            with self.subTest(first=first):
                text = first + " https://example.org/file (consulté le 1 juillet 2017)."
                self.assertEqual(run_sample(text, lang="fr")[1]["year"], "2017")

    def test_mixed_tail_or_contaminated_reference(self):
        for text in (
            RU + " Allen G. Methods in Europe, Paris, 1988.",
            RU.replace("дата обращения", "https://example.ru/extra, дата обращения"),
            RU.replace("дата обращения", "Jones, P. Another published article. дата обращения"),
            RU.replace("дата обращения", "дата обращения 12.08.2017, дата обращения"),
            RU.replace("26.11.2017", "26.11.2018"),
        ):
            with self.subTest(text=text):
                self.assertEqual(run_sample(text)[1]["year"], "2017")

    def test_citation_and_edition_conflicts(self):
        for year in ("2011a", "2017"):
            a, row = run_sample(PT, lang="pt", spans=[citation(year, f"(Cardoso, {year})")])
            self.assertEqual(row["year"], "2017")

    def test_raw_and_pdf_must_agree(self):
        for printed in (
            RU.replace("2013", "2012"),
            RU.replace("2017", "2019"),
            "Other text. " + RU,
            RU + " " + RU,
        ):
            self.assertEqual(run_sample(pdf=printed)[1]["year"], "2017")
        self.assertEqual(run_sample(channels=1)[1]["year"], "2017")

    def test_page_uid_and_box(self):
        for patch in [dict(page=2), dict(page_end=2), dict(uid="u0_0"), dict(box=[0, 0, 10, 10])]:
            a, m = sample()
            m["references"][0].update(patch)
            dates.apply(a, m, "ru")
            self.assertEqual(m["references"][0]["year"], "2017")

    def test_manual_and_locked(self):
        for patch in [
            dict(protected=True),
            dict(manual=True),
            dict(style="footnote"),
            dict(year_evidence={"source": "previous"}),
            dict(source_review=True),
            dict(confidence={"source": "manual"}),
            dict(printed_structure={"fields": ["year"]}),
        ]:
            a, m = sample()
            m["references"][0].update(patch)
            dates.apply(a, m, "ru")
            self.assertEqual(m["references"][0]["year"], "2017")
        for attr, val in [
            ("protected", ["references"]),
            ("protected", ["citation_spans"]),
            ("incomplete_source", True),
        ]:
            a, m = sample()
            setattr(a, attr, val)
            dates.apply(a, m, "ru")
            self.assertEqual(m["references"][0]["year"], "2017")

    def test_idempotent_no_side_effects(self):
        a, m = sample()
        before = copy.deepcopy(
            (a.flags, a.absences, a.evidence["reference_years"], a.changes["reference_years"])
        )
        dates.apply(a, m, "ru")
        after = copy.deepcopy((m, a.evidence, a.changes))
        dates.apply(a, m, "ru")
        self.assertEqual((m, a.evidence, a.changes), after)
        self.assertEqual(
            (a.flags, a.absences, a.evidence["reference_years"], a.changes["reference_years"]), before
        )


if __name__ == "__main__":
    unittest.main()
