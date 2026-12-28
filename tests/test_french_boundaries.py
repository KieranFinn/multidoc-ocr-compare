from copy import deepcopy
import unittest

from layoutx.ru.source import Article

try:
    from layoutx.latin import french_boundaries as boundaries
except ImportError:
    import french_boundaries as boundaries


def page(*items):
    lines = [[75, y, 500, y + size, size, 0, i, text] for i, (y, size, text) in enumerate(items)]
    return dict(w=600, h=800, lines=lines)


def article(pages):
    a = Article(dict(sha256="test", pages=pages), ".")
    a.ocr = lambda p: dict(
        unified=[
            dict(uid=f"u{p}_{j}", main_text=l[-1], box=l[:4]) for j, l in enumerate(a.pages[p - 1]["lines"])
        ]
    )
    return a


def successive():
    title = "Étude des jardins urbains dans les régions littorales"
    people = ["Alice Martin", "Paul Didier"]
    source = [
        page(
            (100, 12, "HAL Id: test"),
            (130, 14, title),
            (170, 11, "To cite this version:"),
            (190, 11, "Alice Martin et Paul Didier. " + title + ". Revue, 2020, pp.11-18."),
        )
    ]
    for p in range(2, 10):
        rows = [(735, 8, f"Page |{p + 9}")]
        if p in (2, 6):
            rows.extend(
                [
                    (100, 10, "Recherche"),
                    (
                        120,
                        16,
                        title
                        if p == 2
                        else "Un travail distinct consacré aux forêts des régions de montagne",
                    ),
                    (160, 11, "Martin Alice1, Didier Paul2" if p == 2 else "Jeanne Brun1, Luc Petit2"),
                    (210, 10, "Résumé : Voici les travaux de recherche."),
                    (240, 10, "Mots-clés : Plantes"),
                    (300, 10, "1. Introduction"),
                ]
            )
        if p == 2:
            rows.append((350, 10, "Une étude récente reprend ces éléments (1, 2)."))
        if p == 3:
            rows.append((100, 10, "Les résultats confirment ces observations (3,4)."))
        if p == 4:
            rows.append((100, 10, "4. REFERENCES"))
            rows.extend(
                (130 + j * 30, 10, f"{j}. Smith J. Regional study number {j}. Journal. 2022 May;10:1-10.")
                for j in range(1, 5)
            )
            rows.append((300, 10, "5. Annexe"))
        if p == 5:
            rows.extend(
                [
                    (400, 10, "Contribution des auteurs : A. Martin et P. Didier."),
                    (445, 10, "Remerciements : les lecteurs."),
                ]
            )
        if p == 9:
            rows.append((100, 10, "5. REFERENCES"))
        source.append(page(*rows))
    a = article(source)
    raw = a.rows(2)[-1].text
    span = dict(
        page=2,
        uid="u2_7",
        kind="numeric",
        raw=raw,
        citation_text="(1, 2)",
        offset=[raw.index("("), raw.index(")") + 1],
        linked_refs=[dict(index=0, uid="u9_2", num=1)],
    )
    return a, dict(
        title={"value": title},
        authors=[dict(name=n) for n in people],
        pages=dict(value="11-18"),
        references=[dict(uid="u9_2", num=1, page=9, raw="1. Other.")],
        citation_spans=[span, dict(page=7, uid="u7_8", linked_refs=[])],
        footnote_refs=[],
    )


class FrenchBoundariesTest(unittest.TestCase):
    def test_confirmed_first_paper_and_audit(self):
        a, m = successive()
        before = deepcopy(m)
        boundaries.apply(a, m, "fr")
        self.assertEqual(m["pages"]["value"], "11-14")
        self.assertEqual(a.article_end, 5)
        self.assertIn("pages", a.flags)
        self.assertEqual([z["num"] for z in m["references"]], [1, 2, 3, 4])
        self.assertEqual([t["index"] for s in m["citation_spans"] for t in s["linked_refs"]], [0, 1, 2, 3])
        self.assertTrue(
            all(
                t["uid"] == m["references"][t["index"]]["uid"]
                for s in m["citation_spans"]
                for t in s["linked_refs"]
            )
        )
        proof = a.evidence["article_boundary"]["previous"]["fields"]
        for k in ("pages", "references", "citation_spans"):
            self.assertEqual(proof[k], before[k])
        after = deepcopy((m, a.flags, a.evidence))
        boundaries.apply(a, m, "fr")
        self.assertEqual((m, a.flags, a.evidence), after)

    def test_no_scope_from_cover_or_folio_alone(self):
        for what in ("name", "title", "folio", "manual", "later", "note", "no_ocr", "incomplete"):
            a, m = successive()
            if what == "name":
                m["authors"][0]["name"] = "Jean Durand"
            elif what == "title":
                m["title"]["value"] = "Étude distincte"
            elif what == "folio":
                a.pages[4]["lines"][0][-1] = "Page |16"
            elif what == "manual":
                m["references"][0]["manual"] = True
            elif what == "later":
                a.pages[5]["lines"][2][-1] = m["title"]["value"]
            elif what == "note":
                m["footnote_refs"] = [dict(num="1", page=8, raw="Texte.")]
            elif what == "incomplete":
                a.incomplete_source = True
            else:
                a.ocr = lambda p: {}
            before = deepcopy(m)
            boundaries.apply(a, m, "fr")
            self.assertEqual(m, before, what)
            self.assertNotIn("article_boundary", a.evidence)
            if what == "no_ocr":
                self.assertIn("references", a.flags)

    def test_missing_reference_number_keeps_graph(self):
        a, m = successive()
        a.pages[3]["lines"][3][-1] = "3. This no longer forms a complete sequence."
        before = deepcopy(m)
        boundaries.apply(a, m, "fr")
        self.assertEqual(m, before)
        self.assertIn("references", a.flags)

    def test_distinct_signed_parts_only_mark_review(self):
        pages = [page((730, 10, str(i))) for i in range(8)]
        for seq, offset in enumerate((0, 4), 1):
            pages[offset] = page(
                (735, 10, "1"),
                (110, 14, "LA QUESTION DES SOURCES"),
                (135, 12, str(seq)),
                (135, 11, "ERE PARTIE : A" if seq == 1 else "EME PARTIE : B"),
                (170, 11, "Pierre Noir*"),
                (200, 10, "RESUME : Un argument différent."),
            )
            pages[offset + 1] = page((500, 10, "1. Une note initiale assez longue pour identifier le texte."))
        a = article(pages)
        m = dict(
            title=dict(value="La question des sources"),
            authors=[dict(name="Pierre Noir")],
            footnote_refs=[
                dict(page=p, num="1", raw="Une note initiale assez longue pour identifier le texte.")
                for p in (2, 6)
            ],
            references=[{"page": 8}],
        )
        before = deepcopy(m)
        boundaries.apply(a, m, "fr")
        self.assertEqual(m, before)
        self.assertIn("pages", a.flags)
        self.assertEqual([s["page"] for s in a.evidence["article_parts"]["parts"]], [1, 5])

    def test_no_date_from_access_or_url(self):
        fields = boundaries._fields(
            "1. Organisation de recherche. Bulletin. https://example.org/2020 (Consulté le 2024)."
        )
        self.assertIsNone(fields["year"])
        self.assertIsNone(fields["doi"])


if __name__ == "__main__":
    unittest.main()
