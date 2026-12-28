"""Tests for linked French works in a delimited bibliography and notes section."""

import unittest
from copy import deepcopy

from layoutx.ru.source import Article
from layoutx.latin.missing_works import apply, _previous


BASE = (
    "André Jean, « Les limites de la connaissance », Revue critique, 2009.",
    "Martin Pierre, « Deuxième étude », Le Journal, 2015.",
    "Roux Jeanne, « Marchés et connaissances », Revue pratique, 2018.",
)
NEW = "Durand Claire, « L’accès aux outils de recherche », Revue scientifique, 2017."


def sample(
    extra=(NEW,),
    label="(Durand, 2017)",
    prefix="On retrouve cette analyse ",
    *,
    engines=2,
    second=(),
    combined=False,
    resource=False,
):
    body = [prefix + label + ".", *second]
    titles = [BASE[0], *extra, *BASE[1:]]
    typed = [*((s, 10) for s in body), ("BIBLIOGRAPHIE", 13), *((s, 9) for s in titles)]
    if resource:
        typed.extend(
            [
                ("Les espaces numériques de discussion", 15),
                ("Forum des lecteurs, depuis 2003, URL : https://example.test.", 9),
            ]
        )
    typed.extend([("NOTES", 13), ("1. Remarque sans rapport avec la bibliographie.", 9)])
    rows = [[55, 75 + 24 * i, 534, 86 + 24 * i, size, 0, i, t] for i, (t, size) in enumerate(typed)]
    a = Article(dict(sha256="test", pages=[dict(w=595, h=841, lines=rows)]), ".")
    a.language = "fr"
    a.article_start = 1
    a.ocr = lambda p: dict(
        w=595,
        h=841,
        unified=[
            dict(
                uid=f"u{i}",
                box=r[:4],
                type="Text",
                members={
                    src: [dict(cat="Text", text=r[-1])] for src in ("dots", "mineru", "paddle")[:engines]
                },
            )
            for i, r in enumerate(rows)
        ],
    )
    a.ocr_lines = lambda p: []
    notes = [dict(page=1, raw="Remarque.", num="1", uid="foot")]
    refs = [
        dict(page=1, raw=t, uid=f"u{titles.index(t) + len(body) + 1}", num=None, style="numbered")
        for t in BASE
    ]
    if combined:
        refs[0]["raw"] += " " + extra[0]
    spans = [
        dict(
            page=1,
            uid="u0",
            year="2017",
            citation_text=label,
            sentence=body[0],
            confidence="unlinked",
            linked_refs=[],
            n_candidates=0,
        )
    ]
    for j, s in enumerate(second, 1):
        spans.append(
            dict(
                page=1,
                uid=f"u{j}",
                year="2015",
                citation_text=s,
                sentence=s,
                linked_refs=[dict(index=1, num=None, uid=refs[1]["uid"])],
                n_candidates=1,
                confidence="partial",
            )
        )
    spans.append(
        dict(
            page=1,
            uid="body",
            citation_text="1",
            linked_refs=[],
            linked_notes=[dict(index=0, num="1", uid="foot")],
            confidence="exact",
        )
    )
    errors = [dict(page=1, index=0, quote=label, note_page=1, number="1")]
    a.evidence["endnote_groups"] = dict(
        bibliography=a.location(a.rows(1)[len(body)]), heading=a.location(a.rows(1)[-2]), unresolved=errors
    )
    a.flags = {"issue": "不确定期号", "citations_or_footnotes": _previous(errors)}
    return a, dict(references=refs, citation_spans=spans, footnote_refs=notes)


class MissingWorksTests(unittest.TestCase):
    def test_missing_work_and_existing_note(self):
        a, m = sample(second=["(Martin, 2015)"])
        old = deepcopy(m)
        origin = deepcopy(a.evidence["endnote_groups"])
        apply(a, m, "fr")
        self.assertEqual([e["raw"] for e in m["references"]], [BASE[0], NEW, *BASE[1:]])
        self.assertEqual(m["references"][1]["year"], "2017")
        self.assertEqual(m["references"][1]["title"], "L’accès aux outils de recherche")
        self.assertEqual(m["citation_spans"][0]["linked_refs"][0]["index"], 1)
        self.assertEqual(m["citation_spans"][1]["linked_refs"][0]["index"], 2)
        self.assertEqual(m["citation_spans"][-1], old["citation_spans"][-1])
        self.assertEqual(m["footnote_refs"], old["footnote_refs"])
        self.assertEqual(a.evidence["endnote_groups"], origin)
        self.assertEqual(a.flags, {"issue": "不确定期号"})
        self.assertEqual(a.evidence["missing_works"]["old_to_new"], [0, 2, 3])
        once = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, once)

    def test_institution_and_year(self):
        raw = "Institut National des Travaux, 2017 : État des recherches, 23 p."
        a, m = sample((raw,), "(INT, 2017)")
        apply(a, m, "fr")
        self.assertEqual(m["references"][1]["authors"], ["Institut National des Travaux"])
        self.assertEqual(a.evidence["missing_works"]["body"][0]["basis"], ["institution_initials"])

    def test_double_title_needs_context(self):
        second = "Durand Claire, « Les politiques de la lecture », Revue scientifique, 2017."
        a, m = sample((NEW, second), "(Durand, 2017b)")
        old = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, old)
        a, m = sample((NEW, second), "(Durand, 2017b)", "« Les politiques de la lecture » ")
        apply(a, m, "fr")
        self.assertEqual(m["citation_spans"][0]["linked_refs"][0]["index"], 2)
        self.assertEqual(m["references"][2]["year"], "2017")

    def test_only_one_source_or_unrelated_endnote(self):
        for args in (dict(engines=1), dict(label="(14)")):
            a, m = sample(**args)
            old = deepcopy(m)
            apply(a, m, "fr")
            self.assertEqual(m, old)
            self.assertFalse(a.changes)

    def test_existing_unrelated_warning_retained(self):
        a, m = sample()
        a.flags["citations_or_footnotes"] += " 其余问题仍须检查。"
        apply(a, m, "fr")
        self.assertEqual(a.flags["citations_or_footnotes"], "其余问题仍须检查。")

    def test_named_resource_and_body_timestamp(self):
        a, m = sample(resource=True, second=["(Lecteur, p. 32, 12 novembre 2015 20h32)"])
        apply(a, m, "fr")
        self.assertEqual(len(m["references"]), 4)
        ev = a.evidence["missing_works"]
        self.assertEqual(len(ev["resources"]), 1)
        self.assertEqual(m["citation_spans"][1]["linked_refs"], [])
        self.assertIn("论坛", a.flags["citations_or_footnotes"])

    def test_mixed_original_block(self):
        a, m = sample(combined=True)
        apply(a, m, "fr")
        self.assertEqual([e["raw"] for e in m["references"]], [BASE[0], NEW, *BASE[1:]])
        self.assertEqual(a.evidence["missing_works"]["split_targets"]["0"], [0, 1])

    def test_manual_protected_and_stale_targets(self):
        for action in (
            lambda a, m: setattr(a, "protected", {"citation_spans"}),
            lambda a, m: setattr(a, "protected", {"references"}),
            lambda a, m: m.update(manual_note=True),
            lambda a, m: m["references"][0].update(manual=True),
            lambda a, m: m["citation_spans"][0].update(protected=True),
            lambda a, m: m["citation_spans"][-1]["linked_notes"][0].update(index=3),
            lambda a, m: m["citation_spans"][0].update(citation_text="(Autre, 2017)"),
        ):
            a, m = sample()
            action(a, m)
            old = deepcopy(m)
            apply(a, m, "fr")
            self.assertEqual(m, old)
            self.assertFalse(a.changes)


if __name__ == "__main__":
    unittest.main()
