"""Synthetic controls for primary sources preceding a French bibliography."""

from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch

from layoutx.latin import primary_sources as src


class PrimarySourceTests(TestCase):
    def test_period_does_not_borrow_thesis_date(self):
        raw = "La Gazette (mai 1920 – juin 1928), conservée à Paris. Mémoire soutenu en 2022."
        row, name = src._entry(raw, ["La Gazette"])
        self.assertEqual(row["source_period"], "mai 1920 – juin 1928")
        self.assertIsNone(row["year"])
        self.assertIsNone(name)
        self.assertIsNone(src._entry("Une conclusion publiée en 2022.", ["conclusion"]))

    def test_month_is_not_author_and_heading_marks_title(self):
        raw = "LEROY, Anne (octobre 1974), « Les collections », Les Lettres, 22, 65-68."
        fields, label = src._entry(raw, ["Les Lettres"])
        self.assertEqual(label, ("leroy", "1974", None))
        self.assertEqual(fields["authors"], ["LEROY, Anne"])
        self.assertEqual(fields["title"], "Les collections")
        self.assertEqual(fields["pages"], "65-68")
        self.assertIsNone(src._entry(raw, ["Un autre titre"]))
        self.assertEqual(src._lookup("(octobre 1974)", [fields], {label: [0]})[0], [])

    def test_duplicate_author_year_needs_nonoverlapping_pages(self):
        refs = [dict(pages="81-99"), dict(pages="12-33")]
        index = {("commissiondesarchives", "2002", None): [0, 1]}
        self.assertEqual(src._lookup("(Commission des Archives, 2002, 19, 85)", refs, index), ([1, 0], []))
        self.assertEqual(src._lookup("(Commission des Archives, 2002)", refs, index)[0], [])
        self.assertIsNone(src._locate([0, 1], refs, "17, 45"))
        self.assertIsNone(src._locate([0, 1], refs, "17-98"))
        refs[1]["pages"] = "12-95"
        self.assertIsNone(src._locate([0, 1], refs, "85"))

    def test_coauthors_edition_and_missing_item(self):
        entry = "MERCIER, Léon, BERTRAND, Anne (2012 [2001]), « Les cartes », Le Monde, 12-17."
        fields, label = src._entry(entry, ["Le Monde"])
        self.assertEqual(fields["authors"], ["MERCIER, Léon", "BERTRAND, Anne"])
        index = {label: [0], ("mercieretbertrand", "2012", None): [1]}
        ids, problems = src._lookup(
            "(Mercier et Bertrand, 2012 [2001], 15 ; Dubois, 1993)", [fields, {}], index
        )
        self.assertEqual(ids, [0])
        self.assertEqual(problems[0]["author"], "Dubois")
        self.assertEqual(src._lookup("(Mercier, 2012)", [fields, {}], index)[0], [])

    def test_no_removal_without_full_sentence_and_uid(self):
        raw = "LEROY, Anne (octobre 1974), « Les collections », Les Lettres, 22, 65-68."
        refs = [dict(uid="s", page=10, num=None, raw=raw)]
        spans = [
            dict(page=4, uid="b", raw="Ouverture en octobre.", citation_text="(Leroy, 1974)"),
            dict(page=10, uid="s", raw=raw, citation_text="(octobre 1974)"),
        ]
        head = SimpleNamespace(page=10)
        with patch.object(src, "_where", side_effect=lambda a, x: (x["page"], x["page"], x["uid"])):
            args = (None, spans, refs, {("leroy", "1974", None): [0]}, {}, 1, head)
            after, log = src._links(*args)
            self.assertEqual([s["uid"] for s in after], ["b"])
            self.assertEqual(log["old_span_to_new"], [0, None])
            self.assertEqual(after[0]["linked_refs"], [dict(uid="s", index=0, num=None)])
            spans[1]["raw"] = "Une autre source pendant la période (octobre 1974)."
            self.assertIsNone(src._links(*args))

    def test_prior_glyph_warning_survives(self):
        old = "第 10 页「(mai 1920)」等 1 处引文旧关联与原刊书目不符。已保留引文和旧关联记录，需核对出处。"
        issue = dict(page=10, citation=0, text="(mai 1920)")
        a = SimpleNamespace(
            flags={"references": "缺字", src._CITE: "图注待核。" + old},
            evidence={"reference_overlap": {"unresolved": [issue]}},
        )
        spans = [dict(page=10, citation_text=issue["text"])]
        log = dict(changes=[], unresolved=[], removed=[])
        src._alerts(a, log, [], spans)
        self.assertIn(old, a.flags[src._CITE])
        log["removed"].append(dict(old_index=0))
        src._alerts(a, log, [], spans)
        self.assertEqual(a.flags, {"references": "缺字", src._CITE: "图注待核。"})
        self.assertEqual(log["superseded"], [old])

    def test_existing_manual_or_linked_note_not_touched(self):
        a = SimpleNamespace(flags={}, evidence={})
        refs = [dict(raw="Auteur", page=4, uid=str(i), style="authoryear") for i in range(6)]
        m = dict(references=refs, citation_spans=[dict(kind="parenthetical")])
        with patch.object(src, "_sets") as detect:
            for extra in (
                dict(manual=True),
                dict(footnote_refs=[dict(manual=True)]),
                dict(citation_spans=[dict(kind="parenthetical", linked_notes=[dict(index=1)])]),
            ):
                case = {**m, **extra}
                orig = deepcopy(case)
                src.apply(a, case, "fr")
                self.assertEqual(case, orig)
            a.protected = {"references"}
            src.apply(a, m, "fr")
            detect.assert_not_called()


if __name__ == "__main__":
    main()
