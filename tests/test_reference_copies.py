"""Conservative bibliography copy resolution and zero-based citation routing."""

import unittest
from copy import deepcopy

from layoutx.ru.reference_copies import apply
from layoutx.ru.source import Article


A = "Martin K., Roux P., 2018, The effects of weather on communication. Journal of Inquiry, 12, 45-57."
B = "Martin K., Laurent P., 2018, Economic life on the central coast. Journal of Studies, 15, 11-24."
C = "Royer F., 2016, A handbook of survey methods. Paris: Presses Universitaires."
TYPO = A.replace("effects", "efects")


def setup(raw, *, printed=(A, B, C), labels=(), same_block=False, extra=(), engines=2):
    lines = [*extra, "Bibliographie", *printed]
    rows = [[36, 76 + j * 16, 530, 87 + j * 16, 11, 0, j, t] for j, t in enumerate(lines)]
    a = Article(dict(sha256="test", pages=[dict(w=600, h=780, lines=rows)]), ".")
    a.language = "fr"
    a.flags = {"issue": "原刊有期号争议"}
    a.absences = {"volume": "未列"}
    blocks = []
    for i, t in enumerate(printed):
        if same_block and i:
            continue
        members = {
            engine: [dict(cat="Text", text=" ".join(printed) if same_block else t)]
            for engine in ("mineru", "dots", "paddle")[:engines]
        }
        blocks.append(dict(uid=f"u{i}", type="Text", members=members, box=rows[i + len(extra) + 1][:4]))
    a.ocr = lambda p: dict(w=600, h=780, unified=blocks)
    a.ocr_lines = lambda p: []
    refs = [
        dict(
            raw=s,
            uid=f"u{0 if same_block else k}",
            num=None,
            style="authoryear",
            page=1,
            box=rows[k + 1 + len(extra)][:4],
            year="2016" if s == C else "2018",
        )
        for k, s in raw
    ]
    spans = []
    for label, indices in labels:
        targets = [dict(index=i, num=None, uid=refs[i]["uid"]) for i in indices]
        spans.append(
            dict(
                page=1,
                uid="source",
                citation_text=label,
                n_candidates=len(indices),
                linked_refs=deepcopy(targets),
                candidate_refs=deepcopy(targets),
            )
        )
    return a, dict(references=refs, citation_spans=spans, footnote_refs=[dict(raw="editorial note")])


class CopyTests(unittest.TestCase):
    def test_correct_spelling_and_collapsed_links(self):
        a, m = setup(
            [(0, TYPO), (0, A), (1, B), (2, C)], labels=[("Martin, Roux, 2018", [0, 1]), ("Royer, 2016", [3])]
        )
        prior = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual([r["raw"] for r in m["references"]], [A, B, C])
        target = dict(index=0, uid="u0", num=None)
        for field in ("linked_refs", "candidate_refs"):
            self.assertEqual(m["citation_spans"][0][field], [target])
            self.assertEqual(m["citation_spans"][1][field][0]["index"], 2)
        self.assertEqual(m["citation_spans"][0]["n_candidates"], 1)
        self.assertEqual(a.evidence["reference_copies"]["old_to_new"], [0, 0, 1, 2])
        self.assertEqual(a.evidence["reference_copies"]["original_rows"]["0"], prior["references"][0])
        self.assertEqual(a.evidence["reference_copies"]["old_citations"]["0"], prior["citation_spans"][0])
        self.assertEqual(a.flags, {"issue": "原刊有期号争议"})
        self.assertEqual(m["footnote_refs"], prior["footnote_refs"])
        once = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, once)

    def test_shared_uid_does_not_prove_duplication(self):
        a, m = setup([(0, A), (1, A)], printed=(A, A), same_block=True)
        prior = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, prior)
        a, m = setup([(0, A), (1, TYPO)], printed=(A, TYPO), same_block=True)
        prior = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, prior)
        a, m = setup([(0, A), (1, B)], same_block=True)
        prior = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, prior)

    def test_merge_and_coauthors(self):
        a, m = setup(
            [(0, A + " " + B), (0, A), (1, B), (2, C)],
            labels=[("Martin, Laurent, 2018", [0]), ("Martin, Roux, 2018", [0])],
        )
        apply(a, m, "fr")
        self.assertEqual([r["raw"] for r in m["references"]], [A, B, C])
        self.assertEqual(a.evidence["reference_copies"]["split_targets"]["0"], [0, 1])
        self.assertEqual(m["citation_spans"][0]["linked_refs"][0], dict(index=1, uid="u1", num=None))
        self.assertEqual(m["citation_spans"][1]["linked_refs"][0], dict(index=0, uid="u0", num=None))

    def test_retain_separately_printed_second_work(self):
        a, m = setup([(0, A + " " + B), (0, A), (2, C)])
        apply(a, m, "fr")
        self.assertEqual([r["raw"] for r in m["references"]], [A, B, C])
        self.assertEqual(m["references"][1]["uid"], "u1")
        self.assertEqual(m["references"][1]["title"], "Economic life on the central coast")

    def test_repeated_work_ambiguous_links_and_conflict(self):
        a, m = setup([(0, A + " " + B), (0, A), (1, B)], labels=[("Martin, 2018", [0])])
        prior = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, prior)
        label = "(Martin, Laurent, 2020)"
        a, m = setup([(0, A + " " + B), (0, A), (1, B)], labels=[(label, [0])], extra=[label])
        prior = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, prior)
        ev = a.evidence["reference_copies"]
        self.assertEqual(ev["unresolved"][0]["citations"][0]["quote"], label)
        self.assertIn("2018", a.flags["citations_or_footnotes"])
        self.assertIn("2020", a.flags["citations_or_footnotes"])
        self.assertEqual(a.flags["issue"], "原刊有期号争议")

    def test_original_and_evidence_guards(self):
        for action in (
            lambda a, m: setattr(a, "protected", ["references"]),
            lambda a, m: setattr(a, "protected", ["citation_spans"]),
            lambda a, m: m["references"][0].update(manual=True),
            lambda a, m: m["references"][1].update(protected=True),
            lambda a, m: m["citation_spans"][0]["candidate_refs"][0].update(index=5),
            lambda a, m: m["citation_spans"][0]["linked_refs"][0].update(uid="wrong"),
            lambda a, m: a.flags.update(references="待核"),
        ):
            with self.subTest(action=action):
                a, m = setup([(0, A), (0, TYPO)], labels=[("Martin, 2018", [1])])
                action(a, m)
                prior = deepcopy(m)
                apply(a, m, "fr")
                self.assertEqual(m, prior)
                self.assertFalse(a.changes)
        a, m = setup([(0, A), (0, TYPO)], engines=1)
        prior = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, prior)

    def test_different_year_is_not_a_typo(self):
        a, m = setup([(0, A), (0, A.replace("2018", "2019"))])
        prior = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, prior)

    def test_partial_link_to_displaced_work_needs_unique_printed_author(self):
        label = "Schaeffer et al., 2016"
        third = C.replace("Royer", "Schaeffer")
        a, m = setup(
            [(0, A), (0, TYPO), (2, third)],
            printed=(A, B, third),
            labels=[("Schaefer et al., 2016", [1])],
            extra=[label],
        )
        m["references"][2]["year"] = "2016"
        span = m["citation_spans"][0]
        span.update(year="2016", confidence="partial", candidate_refs=[])
        apply(a, m, "fr")
        new = m["citation_spans"][0]["linked_refs"][0]
        self.assertEqual(m["references"][new["index"]]["raw"], third)
        evidence = a.evidence["reference_copies"]["relocated"][0]
        self.assertEqual(evidence["citation"]["quote"], label)
        self.assertEqual(evidence["old_index"], 1)

    def test_one_printed_work_inside_merged_paragraph_is_insufficient(self):
        a, m = setup([(0, A + " " + B), (0, A)], printed=(A + " " + B, C))
        prior = deepcopy(m)
        apply(a, m, "fr")
        self.assertEqual(m, prior)


if __name__ == "__main__":
    unittest.main()
