"""Independent tests of original-line recovery and stable zero-based links."""

import unittest
from copy import deepcopy

from layoutx.ru.source import Article
from layoutx.ru.header_works import apply


EXAMPLE = (
    "ROCHA, Isabel. A história da leitura na escola. Cadernos, Lisboa, "
    "p. 24-45, 2013. Disponível em: https://example.org/article/345. Acesso em: 5 abr. 2024."
)
PRINTED = [
    "Bastos, F. (2009). Histoire des études de terrain. Paris : Seuil.",
    "Silva, A. (2014). Police language and law. Language, 4, 15-46.",
    "Thiele, A. (1992). A very ordinary academic book. Berlin: Springer.",
]


def fixture(
    text=EXAMPLE, *, heading="Referências", gap=1, channels=2, repeat=False, category="Text", prior=(0, 1, 2)
):
    lines = [heading, *PRINTED]
    insert = gap + 1
    group = text.split("\n")
    lines[insert:insert] = group
    rows = [[28, 55 + j * 15, 530, 66 + j * 15, 11, 0, j, t] for j, t in enumerate(lines)]
    pages = [dict(w=580, h=800, lines=rows)]
    if repeat:
        pages.append(dict(w=580, h=800, lines=rows[insert : insert + len(group)]))
    a = Article(dict(sha256="synthetic", pages=pages), ".")
    a.language = "pt"
    a.flags = {"issue": "版本年份争议"}
    a.absences = {"volume": "原刊未列卷号"}
    blocks = []
    for j, row in enumerate(rows):
        if insert < j < insert + len(group):
            continue
        content = " ".join(group) if j == insert else row[-1]
        box = row[:4]
        if j == insert:
            box[3] = rows[insert + len(group) - 1][3]
        witnesses = {
            src: [dict(cat=category, text=content, box=box)]
            for src in ("mineru", "dots", "paddle")[:channels]
        }
        blocks.append(
            dict(type="Page-header" if j == insert else "Text", uid=f"u{j}", box=box, members=witnesses)
        )
    a.ocr = lambda p: dict(w=580, h=800, unified=blocks)
    a.ocr_lines = lambda page: []
    refs = [
        dict(num=None, style="authoryear", page=1, uid=f"u{lines.index(PRINTED[i])}", raw=PRINTED[i])
        for i in prior
    ]
    target = lambda i: dict(index=i, num=None, uid=refs[i]["uid"])
    spans = [dict(page=1, linked_refs=[target(2)], candidate_refs=[target(0), target(1)], n_candidates=2)]
    return a, dict(references=refs, citation_spans=spans, footnote_refs=[])


class HeaderWorksTests(unittest.TestCase):
    def test_single_entry_and_date(self):
        a, m = fixture(text=EXAMPLE.replace("p. 24-", "\np. 24-").replace("Acesso em:", "\nAcesso em:"))
        old = deepcopy(m)
        apply(a, m, "pt")
        self.assertEqual(len(m["references"]), 4)
        r = m["references"][1]
        self.assertEqual(
            (r["year"], r["title"], r["source"], r["pages"]),
            ("2013", "A história da leitura na escola", "Cadernos", "24-45"),
        )
        self.assertEqual(r["uid"], "u2")
        self.assertEqual(r["authors"], ["ROCHA, Isabel"])
        self.assertEqual(a.flags, {"issue": "版本年份争议"})
        self.assertEqual(a.absences, {"volume": "原刊未列卷号"})
        ev = a.evidence["header_works"]
        self.assertEqual(len(ev["entries"][0]["native_rows"]), 3)
        self.assertEqual(len(ev["entries"][0]["ocr"]), 2)
        self.assertEqual(ev["old_to_new"], [0, 2, 3])
        self.assertEqual(ev["old_citations"]["0"], old["citation_spans"][0])
        self.assertEqual(a.changes, {"references": "pt_header_works", "citation_spans": "pt_header_works"})
        for field in ("linked_refs", "candidate_refs"):
            for x, y in zip(old["citation_spans"][0][field], m["citation_spans"][0][field]):
                self.assertEqual(old["references"][x["index"]], m["references"][y["index"]])
                self.assertEqual(x["uid"], y["uid"])
        once = deepcopy(m)
        apply(a, m, "pt")
        self.assertEqual(m, once)
        a.evidence.clear()
        apply(a, m, "pt")
        self.assertEqual(m, once)

    def test_header_repeats_and_insufficient_corroboration(self):
        for args in (
            dict(repeat=True),
            dict(channels=1),
            dict(channels=0),
            dict(category="Page-header"),
            dict(text=PRINTED[2]),
            dict(gap=0, heading="Résumé"),
            dict(gap=3),
        ):
            with self.subTest(args=args):
                a, m = fixture(**args)
                old = deepcopy(m)
                apply(a, m, "pt")
                self.assertEqual(old, m)
                self.assertFalse(a.changes)

    def test_start_and_merge(self):
        pair = (
            "Adams, G. (2013). Strong institutional practice. London: Routledge.\n"
            "Almeida, R. (2017). A history of administrative language. Paris: Seuil."
        )
        a, m = fixture(text=pair, gap=0, heading="Bibliographie")
        a.language = "fr"
        apply(a, m, "fr")
        self.assertEqual([r["raw"] for r in m["references"]], pair.splitlines() + PRINTED)
        self.assertEqual(a.evidence["header_works"]["old_to_new"], [2, 3, 4])
        self.assertEqual(m["citation_spans"][0]["linked_refs"][0]["index"], 4)

    def test_protected_manual_and_stale_citation(self):
        changes = (
            lambda a, m: setattr(a, "protected", {"references"}),
            lambda a, m: setattr(a, "protected", {"citation_spans"}),
            lambda a, m: m["references"][2].update(manual=True),
            lambda a, m: m["citation_spans"][0].update(protected=True),
            lambda a, m: m["citation_spans"][0]["candidate_refs"][0].update(index=4),
            lambda a, m: m["citation_spans"][0]["linked_refs"][0].update(uid="unrelated"),
            lambda a, m: m["references"][2].update(style="numbered", num=3),
            lambda a, m: m.update(footnote_refs=[dict(raw=EXAMPLE)]),
            lambda a, m: a.flags.update(references="待核"),
            lambda a, m: a.absences.update(references="未列"),
        )
        for operation in changes:
            with self.subTest(operation=operation):
                a, m = fixture()
                operation(a, m)
                old = deepcopy(m)
                apply(a, m, "pt")
                self.assertEqual(m, old)
                self.assertFalse(a.changes)

    def test_printed_order_matches_refs_without_rewriting_content(self):
        a, m = fixture(prior=(2, 0, 1))
        apply(a, m, "pt")
        self.assertEqual([r["raw"] for r in m["references"]], [PRINTED[0], EXAMPLE, *PRINTED[1:]])
        self.assertEqual(a.evidence["header_works"]["old_to_new"], [3, 0, 2])

    def test_ambiguous_tail(self):
        partial = "Medicina Geral, Rio de Janeiro, v. 42, n. 1, p. 185-196, 2018."
        a, m = fixture(text=partial)
        old = deepcopy(m)
        apply(a, m, "pt")
        self.assertEqual(m, old)

    def test_cyrillic_work(self):
        text = "Иванов А. В. (2010). Русский язык в начальной школе. Москва: Учебник."
        a, m = fixture(text=text)
        a.language = "ru"
        apply(a, m, "ru")
        self.assertEqual(m["references"][1]["raw"], text)
        self.assertEqual(m["references"][1]["year"], "2010")


if __name__ == "__main__":
    unittest.main()
