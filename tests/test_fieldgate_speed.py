"""Offline checks for the staged field gate. All values and blocks in these tests are synthetic."""

from __future__ import annotations

import json
import math
import random
import re
import tempfile
import unicodedata
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ner_lite
from localblocks import fieldgate
from localblocks.fieldgate import (
    boundary,
    compact,
    corroborate,
    lines,
    policy,
    refocus,
    review,
)
from localblocks.fieldgate.apply import links, ticket
from localblocks.fieldgate.candidates import core, generate_indexed, index


def row(page=1, score=0.9, sent=False, eligible=True):
    return dict(send=sent, eligible=eligible, score=score, pages=[page])


def choose(r, recovered=(), new=None, flags=None, limits=policy.DEFAULT):
    return policy.extend(r, recovered, new or {}, flags or {}, minimum=0.299523, cap=6, limits=limits)


def base():
    return {f: row(sent=True) for f in core.FIELDS[:6]}


def fakeblock(text, role, y):
    return SimpleNamespace(key=core.norm(text), text=text, role=role, y=y)


class FrozenScoreTest(unittest.TestCase):
    def test_model_equivalence_boundary_and_sparse(self):
        g = fieldgate.load_model()
        slow = fieldgate.Gate(Path(fieldgate.__file__).with_name("model.json"))
        rng = random.Random(371)
        for node in [v[0][0] for v in g.trees[::8]]:
            i, threshold, *_ = node
            for x in [threshold, math.nextafter(threshold, -math.inf), math.nextafter(threshold, math.inf)]:
                features = {g.columns[i]: x}
                self.assertEqual(slow.margin(features), g.margin(features))
        for _ in range(36):
            features = {
                name: rng.uniform(-1000, 1000) for name in rng.sample(g.columns, rng.randrange(209))
            }
            self.assertEqual(slow.margin(features), g.margin(features))

    def test_every_partial_state(self):
        slow = fieldgate.Gate(Path(fieldgate.__file__).with_name("model.json"))
        a = {k: (-2.5 if i % 5 else 1.25) for i, k in enumerate(slow.columns)}
        target = slow.margin(a)
        slow._accelerate()
        for i in range(61):
            self.assertEqual(slow.margin(a), target)
            self.assertEqual(len(slow._fast[1]), 360 - i * 6)
            slow._prepare_block()

    def test_compile_blocked(self):
        g = fieldgate.Gate(Path(fieldgate.__file__).with_name("model.json"))
        expected = g.margin({})
        g._accelerate()
        with patch.object(fieldgate, "_make_scorer", side_effect=PermissionError("disabled")) as f:
            g._prepare_block()
            g._prepare_block()
            self.assertEqual(f.call_count, 1)
        self.assertEqual(g.margin({}), expected)

    def test_shared_worker(self):
        g = fieldgate.Gate(Path(fieldgate.__file__).with_name("model.json"))
        expected = g.margin({})
        g._accelerate()

        def call(i):
            g._prepare_block()
            return g.margin({})

        with ThreadPoolExecutor(max_workers=6) as ex:
            self.assertEqual(list(ex.map(call, range(140))), [expected] * 140)

    def test_nonfinite_rejected(self):
        gate = fieldgate.load_model()
        for value in (math.inf, -math.inf, math.nan, 1e60):
            with self.assertRaises(ValueError):
                gate.margin({gate.columns[0]: value})

    def test_unpinned_model(self):
        with tempfile.TemporaryDirectory() as path:
            f = Path(path) / "one.json"
            f.write_text(
                json.dumps(
                    dict(
                        format="kci-binary/1",
                        trees=[[[[0, -1, -1, -2]], [0.2, 0.4]]],
                        columns=["term"],
                        cap=1,
                        margin=0.0,
                    )
                ),
                encoding="utf8",
            )
            tree = fieldgate.Gate(f)
            self.assertEqual(tree.margin({"term": 0}), 0.4)
            with self.assertRaises(ValueError):
                tree._accelerate()

    def test_unicode_normalization(self):
        for s in (
            "A B-C",
            "치과  의 원",
            "ᄀ ᅡ",
            "e \u0301",
            "Ⅶ𐐀字，의",
            "한!!! 영문",
            "ıKºÅß",
            "ＡＢ C",
            "℈ⁿ_\n１",
            "a\x00b",
            "①㍿",
        ):
            self.assertEqual(
                core.norm(s), re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s).casefold())
            )

    def test_regex_guards(self):
        for t in (
            "서 론",
            "aCcepTed",
            "keY Words",
            "receİved",
            "Keywords",
            "ABſTRACT",
            "references",
            "표",
            "투고",
            "논문게재",
        ):
            self.assertEqual(bool(core.stop_signal(t)), bool(core._STOP.search(t)))
        for t in (
            "주제어",
            "핵심용어",
            "주요 용어",
            "중심어",
            "색인어",
            "Kyewords:",
            "key terms",
            "Key Words",
            "키워드",
        ):
            self.assertEqual(bool(index.finds_keyword(t)), bool(index.KWL.search(t)))

    def test_document_cache_exits_on_error(self):
        self.assertIsNone(core._article_cache.get())
        with self.assertRaises(ValueError):
            generate_indexed({}, document={"count": 0}, pages={})
        self.assertIsNone(core._article_cache.get())


class RoutingTest(unittest.TestCase):
    def test_no_new_call(self):
        r = {"A": row(), "B": row()}
        self.assertEqual(choose(r, ["A"], {"B": "side"}), {})
        self.assertFalse(any(x["send"] for x in r.values()))

    def test_protected_slot(self):
        r = base() | {"TITLE": row(score=0.99), "TITLE_EN": row(score=0.33)}
        self.assertEqual(choose(r, ["TITLE_EN"]), {"TITLE_EN": "recovered_on_page"})
        self.assertTrue(all(r[f]["send"] for f in base()))
        self.assertFalse(r["TITLE"]["send"])

    def test_no_unsupported_or_empty_evidence(self):
        r = base() | {"A": row(eligible=False), "B": dict(row(), pages=[])}
        self.assertFalse(choose(r, ["A", "B"], {"A": "a"}, {"B": ("source", [2])}))

    def test_budget_and_boundary(self):
        r = {"A": row(sent=True), "B": row(score=0.0001), "C": row(score=0.001)}
        added = choose(r, flags={"B": ("issue", [2]), "C": ("cue", [3, 4])})
        self.assertEqual(added, {"C": "cue"})
        self.assertEqual(r["C"]["pages"], [3, 4])
        self.assertEqual(r["A"]["pages"], [1])

    def test_keep_existing_pages(self):
        r = {"A": row(sent=True), "B": row(sent=True)}
        choose(r, flags={"A": ("wrong", [2]), "B": ("right", [3, 1])})
        self.assertEqual(r["A"]["pages"], [1])
        self.assertEqual(r["B"]["pages"], [3, 1])

    def test_no_general_lowering(self):
        r = base() | {"A": row(score=0.7499), "B": row(score=0.17), "REFERENCE": row()}
        self.assertFalse(choose(r))
        r["A"]["score"] = 0.75
        self.assertEqual(choose(r), {"A": "above_cutoff"})

    def test_no_more_than_six_when_requested(self):
        self.assertFalse(choose(base() | {"TITLE": row()}, limits=policy.Limits(bonus=0)))
        with self.assertRaises(ValueError):
            policy.Limits(bonus=2)

    def test_cross_language_mark_needs_real_byline(self):
        v = {"TITLE": "예술교육의 사회적 역할과 과제", "AUTHOR": ["Author, Name"]}
        h = fakeblock(v["TITLE"], "Title", 0.1)
        ix = SimpleNamespace(by_page={1: [h, fakeblock("Author, Name", "Text", 0.17)]})
        self.assertIsNone(corroborate._byline(ix, v))
        ix.by_page[2] = [h, fakeblock("홍 길 동\n가나다대학교", "Text", 0.17)]
        self.assertEqual(corroborate._byline(ix, v), 2)

    def test_no_title_no_credit(self):
        self.assertIsNone(corroborate._byline(SimpleNamespace(by_page={}), {"TITLE": "", "AUTHOR": []}))

    def test_abstract_roles(self):
        self.assertEqual(
            boundary._abstract("ABSTRACT", "홍길동(가나다대학교)\n이 연구는 ..."), "abstract_byline"
        )
        self.assertIsNone(
            boundary._abstract("ABSTRACT_EN", "This study was designed to investigate the terms.")
        )
        self.assertIsNone(boundary._terms("KEYWORD_EN", ["Teaching", "Study"], [], False))


class EvidenceTest(unittest.TestCase):
    def test_mixed_exact_channels(self):
        v = {
            "page": 1,
            "blocks": [
                dict(
                    uid="u0_1",
                    role="Title",
                    box=[0, 0, 0.9, 0.2],
                    readings={"mineru": "甲", "dots": "甲 ", "paddle": "甲"},
                ),
                dict(uid="u0_2", role="Text", box=None, readings={}),
            ],
        }
        small, saved = compact.pack(v)
        self.assertEqual(saved, 1)
        self.assertEqual(list(small["blocks"][0][3]), ["mineru+paddle", "dots"])
        self.assertEqual(json.dumps(compact.expand(small)), json.dumps(v))
        self.assertEqual(v["blocks"][0]["readings"]["dots"], "甲 ")

    def test_reject_bad_channel(self):
        for names in ({"other": "x"}, {"dots+paddle": "x", "paddle": "x"}):
            with self.assertRaises(ValueError):
                compact.expand({"page": 1, "blocks": [["u", "Text", None, names]]})

    def test_unique_supported_interval(self):
        w = "authorswork2008testoftheoldspellingvolumeandpages336"
        alt = w.replace("old", "new")
        self.assertEqual(refocus.conflict(w, dict(mineru=w, dots=alt, paddle=alt)), 3)
        self.assertEqual(refocus.conflict(w, dict(mineru=w, dots=alt, paddle=w)), 0)
        self.assertEqual(refocus.conflict(w, dict(mineru=w, dots=alt + alt, paddle=alt + alt)), 0)
        self.assertEqual(refocus.conflict(w, dict(mineru=w, dots=alt)), 0)

    def test_reference_preservation(self):
        d = {1: [(3, 4)], 2: [(4, 8)]}
        self.assertIsNone(refocus.target(d, [1], {1}, only_gap=True))
        self.assertIsNone(refocus.target(d, [1], {1}, room=0, only_gap=False))
        self.assertEqual(refocus.target(d, [1], {1, 2}, room=0, only_gap=False), 2)
        self.assertIsNone(refocus.target(d, [1, 3, 4], {1, 3, 4}, only_gap=False))

    def test_canonical_ticket_survives(self):
        r = {
            "tasks": {"TITLE": {"pages": [1], "current": "문서"}},
            "views": {
                1: {
                    "page": 1,
                    "blocks": [
                        dict(
                            uid="u0_1", role="Title", box=None, readings={"mineru": "문서", "dots": "문서"}
                        )
                    ],
                }
            },
        }
        obj = review.Prepared(None, {}, r, {}, "hash", packed=True)
        wire = json.loads(obj.payload())
        self.assertEqual(ticket(r), wire["ticket"])
        self.assertEqual(compact.expand(wire["views"]["1"]), r["views"][1])
        r["tasks"]["TITLE"]["current"] = "다른 문서"
        with self.assertRaises(ValueError):
            obj.payload()

    def test_prompt_in_isolated_ner_channel(self):
        orig = ner_lite.PROMPT_SYS
        sample = {"label": "local", "model": "test"}

        def fake(cfg, payload, post):
            return post(sample, payload)

        with (
            patch.object(ner_lite, "has_configured_channel", return_value=True),
            patch.object(ner_lite, "call_llm", side_effect=fake),
            patch.object(ner_lite, "llm_slots"),
            patch.object(ner_lite, "_post", return_value="{}") as call,
        ):
            for packed in (True, False):
                val, status = review.handoff("fixture", cfg={"mode": "offline"}, packed=packed)
                self.assertEqual(val, "{}")
                self.assertEqual(status["status"], "received")
                self.assertEqual(
                    call.call_args.kwargs["system_prompt"],
                    review.PROMPT + (compact.GUIDE if packed else ""),
                )
        self.assertEqual(ner_lite.PROMPT_SYS, orig)

    def test_unknown_profile_closed(self):
        with self.assertRaises(ValueError):
            review.Review(True, profile="unknown")


class MarkedLines(unittest.TestCase):
    roster = "김하늘* 바다대학교\n박우주** 서울연구재단"
    first = "Ha Neul Kim"
    parallel = "Ha Neul Kim (Ocean University)\nU Ju Park (Seoul Foundation)"

    def setUp(self):
        self.decisions = {k: row(sent=False) for k in core.FIELDS}
        self.decisions["AUTHOR_EN"]["pages"] = [3]
        self.b = SimpleNamespace(
            info={},
            original={
                "AUTHOR": ["김하늘"],
                "AFFILIATION": ["바다대학교"],
                "AUTHOR_EN": [self.first],
                "TITLE": "한국어 자료의 배열에 관한 탐색적 연구",
                "TITLE_EN": "A systematic analysis of word endings",
            },
        )
        self.ix = SimpleNamespace(by_page={}, votes={})
        self.add(1, "a", self.roster)
        self.add(3, "b", self.parallel)

    def add(self, p, uid, text, role="Text"):
        q = fakeblock(text, role, 0.29)
        q.uid = uid
        self.ix.by_page.setdefault(p, []).append(q)
        self.ix.votes[uid] = {k: fakeblock(text, role, 0.29) for k in ("mineru", "dots")}

    def hints(self):
        return lines.check(self.b, self.ix, self.decisions)

    def test_two_languages_with_units(self):
        self.assertEqual(
            self.hints(),
            {
                "AUTHOR": ("marked_roster_suffix", [1]),
                "AUTHOR_EN": ("marked_parallel_line", [3]),
                "AFFILIATION": ("marked_roster_unit", [1]),
            },
        )
        self.assertFalse(any(r["send"] for r in self.decisions.values()))
        self.assertEqual(self.b.original["AUTHOR"], ["김하늘"])

    def test_keep_when_all_names_already_present(self):
        self.b.original["AUTHOR"].append("박우주")
        self.assertFalse(self.hints())

    def test_different_first_name_is_not_a_suffix(self):
        self.b.original["AUTHOR"] = ["박우주"]
        self.assertFalse(self.hints())

    def test_missing_native_channel(self):
        self.ix.votes["a"].pop("mineru")
        self.assertFalse(self.hints())

    def test_discordant_parallel_line(self):
        self.ix.votes["b"]["mineru"].text = self.parallel.replace("U Ju", "Woo")
        self.assertEqual(set(self.hints()), {"AUTHOR", "AFFILIATION"})

    def test_no_unmarked_or_duplicate_rosters(self):
        for s in [
            "김하늘* 한빛대학교\n박우주* 바다연구재단",
            "김하늘 바다대학교\n박우주 바다연구재단",
            "김하늘* 바다대학교\n김하늘** 바다연구재단",
            "김하늘* 바다대학교\n아래의 내용은 본문이다.",
        ]:
            self.assertFalse(lines._roster(s))

    def test_no_affiliation_guess_from_order(self):
        self.b.original["AFFILIATION"] = ["서울연구재단", "바다대학교"]
        self.assertNotIn("AFFILIATION", self.hints())

    def test_quoted_tail_requires_consensus(self):
        self.add(3, "t", self.b.original["TITLE_EN"] + " ‘-으로’", "Section-header")
        self.decisions["TITLE_EN"]["pages"] = [3]
        self.assertEqual(self.hints()["TITLE_EN"], ("quoted_title_tail", [3]))
        self.ix.votes["t"].pop("dots")
        self.assertNotIn("TITLE_EN", self.hints())

    def test_prose_and_open_quote_do_not_extend_a_title(self):
        title = self.b.original["TITLE"]
        self.add(1, "t", title + " ‘논문’", "Text")
        self.add(1, "u", title + " ‘논문", "Title")
        self.add(1, "v", title + " ‘논문’ 후속 문장", "Section-header")
        self.assertNotIn("TITLE", self.hints())

    def test_no_bypassing_abstention(self):
        for flag in ("missing", "upstream_abstain"):
            self.b.info = {flag: True}
            self.assertFalse(self.hints())
        self.b.info = {}
        self.decisions["AUTHOR_EN"]["eligible"] = False
        self.assertNotIn("AUTHOR_EN", self.hints())
        self.decisions["AUTHOR"]["pages"] = []
        self.assertFalse(self.hints())

    def test_unavailable_queue_stays_empty(self):
        hints = self.hints()
        self.assertTrue(hints)
        self.assertEqual(choose(self.decisions, flags=hints), {})
        self.assertFalse(any(r["send"] for r in self.decisions.values()))


class VerifiedRosterRelations(unittest.TestCase):
    """A joint OCR block is not, on its own, proof of a particular pairing."""

    def setUp(self):
        self.people = ["김하늘", "박우주"]
        self.units = ["바다대학교", "서울연구재단"]
        self.printed = "김하늘* 바다대학교\n박우주** 서울연구재단"
        self.readings = {
            "dots": self.printed,
            "mineru": self.printed,
            "paddle": self.printed.replace("\n", " "),
        }
        self.ix = {(1, "u1"): {"box": [0.11, 0.20, 0.65, 0.27], "readings": self.readings}}
        self.rows = [
            dict(author=v, aff_indices=[i], evidence=[dict(page=1, uid="u1", channel="dots")])
            for i, v in enumerate(self.people)
        ]

    def run_case(self):
        return links(self.rows, self.ix, [1], self.people, self.units)

    def test_row_identity(self):
        rel = self.run_case()
        self.assertEqual([x["units"][0] for x in rel], self.units)

    def test_swapped_same_block(self):
        self.rows[0]["aff_indices"] = [1]
        self.rows[1]["aff_indices"] = [0]
        with self.assertRaisesRegex(ValueError, "wrong_byline_row"):
            self.run_case()

    def test_flattened_channel_cannot_override_agreement(self):
        self.rows[1]["evidence"][0]["channel"] = "paddle"
        self.rows[1]["aff_indices"] = [0]
        with self.assertRaisesRegex(ValueError, "wrong_byline_row"):
            self.run_case()

    def test_second_link_cannot_be_added_without_row(self):
        self.rows[0]["aff_indices"] = [0, 1]
        with self.assertRaisesRegex(ValueError, "wrong_byline_row"):
            self.run_case()

    def test_single_author_output_must_still_match(self):
        self.rows = self.rows[:1]
        self.people = self.people[:1]
        self.rows[0]["aff_indices"] = [1]
        with self.assertRaisesRegex(ValueError, "wrong_byline_row"):
            self.run_case()

    def test_shared_affiliation_is_valid(self):
        for k, s in self.readings.items():
            self.readings[k] = s.replace(self.units[1], self.units[0])
        self.units = self.units[:1]
        self.rows[1]["aff_indices"] = [0]
        self.assertEqual([r["units"] for r in self.run_case()], [self.units, self.units])

    def test_separate_authority_on_an_unrelated_page_is_ignored(self):
        wrong = "김하늘* 서울연구재단\n박우주** 바다대학교"
        self.ix[2, "u2"] = {"box": [0, 0, 1, 1], "readings": {"dots": wrong, "mineru": wrong}}
        self.assertEqual(len(self.run_case()), 2)

    def test_contradictory_rows_are_not_resolved_by_order(self):
        wrong = "김하늘* 서울연구재단\n박우주** 바다대학교"
        self.ix[1, "u2"] = {"box": [0, 0, 1, 1], "readings": {"dots": wrong, "mineru": wrong}}
        with self.assertRaisesRegex(ValueError, "wrong_byline_row"):
            self.run_case()


if __name__ == "__main__":
    unittest.main()
