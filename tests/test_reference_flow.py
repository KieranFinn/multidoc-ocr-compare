"""Offline regression checks for printed reference order and OCR markup."""
from types import SimpleNamespace
from unittest import TestCase

from localblocks import reference_flow as flow, reference_sections as sections
from localblocks.fieldgate.reference_check import _duplicate_peers
from metapy.reference_text import reference_text


class ReferenceText(TestCase):
    def test_unwrap_ocr_letters_without_eating_literal_titles(self):
        for value, expected in (
            ("Le<sub>e</sub>, A. <한글 제목> <sup>W</sup>ave", "Lee, A. <한글 제목> Wave"),
            ("H<SUB>2</SUB>O, x<sup>2</sup>, <sup>131</sup>I", "H₂O, x², ¹³¹I"),
            ("19<sub>93</sub>, 15-<sup>18</sup>", "1993, 15-18"),
            ("https://example.org/q<sup>3</sup>", "https://example.org/q3"),
            ("doi:10.1200/x<sub>5</sub>", "doi:10.1200/x5"),
        ):
            with self.subTest(value=value):
                self.assertEqual(reference_text(value), expected)
                self.assertEqual(reference_text(expected), expected)

    def test_markup_evidence_stays_local_to_the_channel_line(self):
        a = "Jo<sub>n</sub>es, E. A jo<sub>u</sub>rnal of arts, 2021."
        b = "Jones, E. A journal of artz, 2021."
        rows = {0: dict(page=3, uid="a", text=reference_text(a)), 1: dict(page=3, uid="b", text=b)}
        blocks = [dict(uid="a", readings=dict(mineru=a))]
        views = {3: dict(blocks=blocks)}
        self.assertEqual(dict(_duplicate_peers(rows, views)), {0: 1})
        blocks[0]["uid"] = "other"
        self.assertFalse(dict(_duplicate_peers(rows, views)))

    def test_summary_needs_a_confirmed_heading_and_prose(self):
        text = ("This study examines the historical development of open academic publishing. "
                "The study results indicate that journal readers prefer original articles to summaries.")
        row = dict(page=9, uid="body", raw=text.replace("study", "stu<sub>d</sub>y"))
        meta = dict(references=[row], abstract_en=dict(page=9, value=text))
        parts = dict(dots=[dict(text="Abstract")])
        heading = dict(main_text="Abstract Smith", uid="head", members=parts, box=[5, 10, 60, 14])
        body = dict(uid="body", box=[5, 20, 65, 90])

        def page(p):
            return dict(unified=[heading, body])

        self.assertFalse(sections.english_summary(meta, page))
        parts["paddle"] = [dict(text="<Abstract>")]
        self.assertEqual(sections.english_summary(meta, page)[0]["before"], row["raw"])
        row["num"] = 4
        self.assertFalse(sections.english_summary(meta, page))
        row.pop("num")
        meta["abstract_en"]["value"] = text.replace("historical", "financial")
        self.assertFalse(sections.english_summary(meta, page))


class Sheet:
    rotation = 0
    rect = SimpleNamespace(width=100, height=100)

    def __init__(self, lines):
        self.lines = lines

    def get_text(self, mode, flags):
        return dict(blocks=[dict(lines=self.lines)])


def sample():
    """The third title crosses the page and is repeated as part of an OCR composite."""
    rows = []
    pages, pdf = {}, []
    content = [
        [(5, "References"), (12, "Alpha, A. A history of paper production."),
         (18, "Research journal, 1992."), (12, "Beta, B. The printing industry."),
         (18, "Journal of printing, 2003."), (12, "Gamma, G. The evolution of libraries:")],
        [(18, "A survey of collections, 2014."), (12, "Delta, D. Modern art collections."),
         (18, "Art archive, 2020."), (12, "Epsilon, E. The value of catalogues, 2021.")],
    ]
    for p, sheet in enumerate(content, 1):
        units, lines = [], []
        for i, (x, text) in enumerate(sheet):
            y = 12 + 9 * i
            box = [x, y, 87, y + 3]
            lines.append(dict(bbox=box, spans=[dict(text=text)]))
            if x == 18:
                rows[-1]["raw"] += " " + text
                continue
            uid = f"p{p}-{i}"
            role = "Section-header" if x == 5 else "Text"
            units.append(dict(uid=uid, type=role, main_text=text,
                              members=dict(dots=[dict(text=text, cat=role, box=box)])))
            if x != 5:
                rows.append(dict(uid=uid, page=p, raw=text))
        pages[p] = dict(w=100, h=100, unified=units)
        pdf.append(Sheet(lines))
    a, b, c, d, e = rows
    joined = dict(c, raw=c["raw"][:20] + " " + c["raw"] + " " + d["raw"])
    return [a, b, d, c, joined, e], pages, pdf


class PrintedFlow(TestCase):
    def test_recover_all_rows_from_native_and_ocr_and_archive_stale_indices(self):
        original, pages, pdf = sample()
        meta = dict(references=original)
        audit = dict(reference_members=dict(groups=[dict(begin=4)]),
                     reference_print=dict(events=[dict(index=3)]))
        flow.reconcile(meta, audit, pages.get, pdf, sections._parsed)
        self.assertEqual([r["raw"] for r in meta["references"]], [original[i]["raw"] for i in (0, 1, 3, 2, 5)])
        self.assertEqual(audit["reference_flow"]["mapping"][2]["end_page"], 2)
        self.assertNotIn("reference_print", audit)
        self.assertIn("reference_members", audit["reference_flow"]["previous"])
        self.assertEqual(len(audit["references"]), 5)
        self.assertFalse(flow.recover(meta["references"], pages.get, pdf))

    def test_split_title_has_to_cover_both_pages(self):
        rows, pages, pdf = sample()
        first, rest = rows[3]["raw"].split(": ")
        rows[3]["raw"] = first + ":"
        rows.append(dict(raw=rest, page=2, uid="end"))
        result = flow.recover(rows, pages.get, pdf)
        self.assertEqual(result[2]["indices"], [3, 6])
        self.assertEqual(result[2]["raw"], first + ": " + rest)
        rows.pop()
        self.assertFalse(flow.recover(rows, pages.get, pdf))

    def test_unaccounted_text_different_date_and_numbering_block_changes(self):
        for field, value in (("num", 1), ("style", "footnote"), ("raw", "Unknown work, 2018.")):
            rows, pages, pdf = sample()
            rows[4][field] = value
            self.assertFalse(flow.recover(rows, pages.get, pdf))
        rows, pages, pdf = sample()
        rows[0]["raw"] = rows[0]["raw"].replace("1992", "1990")
        self.assertFalse(flow.recover(rows, pages.get, pdf))

    def test_ambiguous_block_or_second_column_is_not_an_anchor(self):
        rows, pages, pdf = sample()
        units = pages[1]["unified"]
        units.append(dict(units[1], uid="other"))
        self.assertFalse(flow.recover(rows, pages.get, pdf))
        units.pop()
        pdf[0].lines[1]["bbox"][2] = 41
        pdf[0].lines.append(dict(bbox=[58, 21, 92, 24], spans=[dict(text="Second column")]))
        self.assertFalse(flow.recover(rows, pages.get, pdf))

    def test_url_punctuation_is_significant(self):
        rows, pages, pdf = sample()
        url = " https://site.org/art-3"
        pdf[-1].lines[-1]["spans"][0]["text"] += url
        rows[-1]["raw"] += url.replace("-", "_")
        self.assertFalse(flow.recover(rows, pages.get, pdf))

    def test_web_title_closes_before_source_and_access_year(self):
        entry = "홍길동, 「보도 자료?」, 『뉴스』, 2019.2.3., https://site.org/item, (접속일: 2024.3.5.)"
        record = flow._Printed(1, "a", [], [(1, entry)])
        raw = flow._punctuation(record, entry.replace("」", "”"))
        self.assertEqual(raw, entry)
        row = dict(raw=raw)
        flow._fields(row, [])
        self.assertEqual((row["title"], row["source"], row["year"]), ("보도 자료?", "뉴스", "2019"))
