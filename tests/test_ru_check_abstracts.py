"""Russian print-only cases. Synthetic inputs exercise both decisions and refusal paths."""

from dataclasses import replace
import unittest

from layoutx.ru import summaries, terms
from layoutx.ru.source import Article, Line


def make(*parts):
    data = {"sha256": "", "pages": [{"w": 600, "h": 820, "lines": list(parts)}]}
    return Article(data, ".")


def row(text, x=10, y=50, size=10, block=10, flags=4):
    return Line(1, x, y, x + 300, y + size, size, flags, block, text)


class PrintBreaks(unittest.TestCase):
    def test_double_soft_hyphen_at_end_of_cyrillic_line(self):
        a = make()
        lines = [row("460 рес--"), row("пондентов.", y=64)]
        self.assertEqual(summaries.assemble(lines, article=a), "460 респондентов.")
        self.assertEqual(lines[0].text, "460 рес--")

    def test_double_hyphen_elsewhere_is_untouched(self):
        for parts in (["решения--", "России"], ["внутри--слова"], ["x--", "y"], ["конец--", "2"]):
            with self.subTest(parts=parts):
                self.assertEqual(summaries._printed_wraps(parts), parts)

    def test_compounds_keep_only_attested_join_patterns(self):
        for word in (
            "Во-вторых",
            "в-третьих",
            "location-based",
            "value-added",
            "single-objective",
            "large-dimensional",
            "military-industrial",
            "intra-industry",
            "ex-ante",
            "debt-service-ratio",
        ):
            left, right = word.rsplit("-", 1)
            with self.subTest(word=word):
                self.assertEqual(summaries._printed_wraps([left + "-", right]), [word])
        for parts in (
            ["service-", "ratio"],
            ["large-", "ly"],
            ["inter-", "disciplinary"],
            ["про-", "странства"],
        ):
            self.assertEqual(summaries._printed_wraps(parts), parts)

    def test_minimal_context_does_not_force_compounds(self):
        a = make()
        self.assertEqual(summaries.assemble([row("про-"), row("странства")], article=a), "пространства")


class MathFragments(unittest.TestCase):
    def test_lower_italic_fragment_with_matching_base_only(self):
        base = [73.9, 411.0, 92.4, 424.6, 11.1, 6, 1, "K ."]
        sub = [80.7, 417.6, 85.3, 426.3, 7.1, 6, 1, "ef"]
        line = Line(1, 48.2, 411, 92.4, 424.6, 10, 4, 1, "mum K .")
        self.assertEqual(summaries._hse_math(make(base, sub), line).text, "mum K_ef.")
        self.assertEqual(summaries._hse_math(make(base, sub, sub), line), line)
        self.assertEqual(summaries._hse_math(make(base, sub), replace(line, text="mum B .")).text, "mum B .")
        for n, value in [(0, 95), (1, 411), (4, 11.1), (5, 4), (6, 3), (7, "123")]:
            changed = sub.copy()
            changed[n] = value
            with self.subTest(n=n):
                self.assertEqual(summaries._hse_math(make(base, changed), line), line)

    def test_two_independent_superscripts_on_same_line(self):
        parts = [
            [145.6, 587.9, 151.1, 601.2, 10.9, 6, 8, "q"],
            [150.9, 586, 154.4, 595.3, 7, 4, 8, "*"],
            [290.8, 587.8, 296.3, 601.2, 11, 6, 8, "q"],
            [296.2, 586, 302.8, 595.3, 7, 4, 8, "**"],
        ]
        line = Line(1, 76.6, 586.7, 475.6, 601.4, 10, 4, 8, "production ( q ) and fiscal ( q ) .")
        self.assertEqual(
            summaries._hse_math(make(*parts), line).text, "production (q^*) and fiscal (q^{**}) ."
        )
        self.assertEqual(summaries._hse_math(make(*parts[:2]), line), line)
        text = "production ( v ) and fiscal ( q ) ."
        self.assertEqual(summaries._hse_math(make(*parts), replace(line, text=text)).text, text)
        one = replace(line, text="production ( q )")
        for n, v in [(0, 162), (3, 602), (4, 11), (6, 10), (7, "***")]:
            mark = parts[1].copy()
            mark[n] = v
            self.assertEqual(summaries._hse_math(make(parts[0], mark), one), one)


class AttestedOCR(unittest.TestCase):
    native = "Ключевыеслова:цифровоепоколение,цифроваямолодежь,психологическиепотребностиВведение"
    printed = ["цифровое поколение", "цифровая молодежь", "психологические потребности"]
    ocr = ["цифровое поколение", "цифровная молодежь", "психологические потребности"]

    @staticmethod
    def source(value):
        return [14, 21, 590, 38, 9, 0, 14, value]

    def test_only_one_extra_letter_in_one_ocr_term(self):
        items = self.ocr.copy()
        result = terms._ocr_word_list(make(self.source(self.native)), items, [row("OCR", block=-1)])
        self.assertEqual(result, self.printed)
        self.assertEqual(items, self.ocr)

    def test_missing_boundary_duplicate_source_or_multiple_conflicts(self):
        a = make(self.source(self.native))
        proof = [row("OCR", block=-1)]
        for data in (
            make(),
            make(self.source(self.native[:-8])),
            make(self.source(self.native), self.source(self.native)),
        ):
            self.assertEqual(terms._ocr_word_list(data, self.ocr, proof), self.ocr)
        for rows in ([], [row("native")], proof * 2):
            self.assertEqual(terms._ocr_word_list(a, self.ocr, rows), self.ocr)
        for items in (
            self.ocr[:2],
            ["другое", *self.ocr[1:]],
            [self.ocr[0], "цифровпая молодешь", self.ocr[2]],
        ):
            self.assertEqual(terms._ocr_word_list(a, items, proof), items)


if __name__ == "__main__":
    unittest.main()
