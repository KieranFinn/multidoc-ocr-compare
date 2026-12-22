"""Offline contract tests. Synthetic pages only. Never read credentials or contact a service."""

import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import ner_lite
import pipeline
import stages
from localblocks.fieldgate import Gate, load_model
from localblocks.fieldgate.apply import ticket
from localblocks.fieldgate.candidates import FIELDS
from localblocks.fieldgate.candidates.core import Bundle, Group, project
from localblocks.fieldgate.context import extend_reference_window, requests
from localblocks.fieldgate.publish import audit_update, publish, restore_base
from localblocks.fieldgate.review import PROMPT, Prepared, Review, handoff
from localblocks.fieldgate.risk import Focus
from localblocks.fieldgate.wire import decode


def proof(page=1, uid="u0_0", channel="dots"):
    return {"page": page, "uid": uid, "channel": channel}


def answer(value=None, *, action="replace", evidence=None, **extra):
    a = dict(
        action=action,
        reason="版面有原文",
        evidence=evidence if evidence is not None else [proof()],
        **extra,
    )
    if value is not None:
        a["value"] = value
    return a


def fixture(meta, selected, texts, *, risks=None, anchors=None):
    doc = {"pages": {}}
    for p, rows in enumerate(texts, 1):
        blocks = []
        for j, text in enumerate(rows):
            votes = list(text.items()) if type(text) is dict else [("dots", text)]
            blocks.append(
                dict(uid=f"u{p - 1}_{j}", kind="Text", box=[10, 5 + 12 * j, 90, 14 + 12 * j], votes=votes)
            )
        doc["pages"][str(p)] = dict(page=p, width=100, height=100, blocks=blocks)
    data = Bundle(
        project(meta), {}, {f: Group(f) for f in FIELDS}, info=dict(observed=list(range(1, len(texts) + 1)))
    )
    for i, _ in enumerate(data.original["REFERENCE"]):
        p, uid = (anchors or {}).get(i, (1, f"u0_{i}"))
        data.local.append(
            Group(
                "REFERENCE", kind="entry", at=i, meta=dict(page=p, uid=uid, risk=(risks or {}).get(i, ""))
            )
        )
    flags = {f: dict(send=f in selected, pages=selected.get(f, [])) for f in FIELDS}
    req = requests(data, flags, doc, {})
    return Prepared(data, flags, req, {p: (100, 100) for p in req["views"]}, "synthetic")


def apply(meta, unit, replies, **extra):
    copy0 = copy.deepcopy(meta)

    def send(text):
        task = json.loads(text)
        assert ticket(task) == task["ticket"]
        payload = {"ticket": unit.digest, "answers": replies, **extra}
        return json.dumps(payload), dict(status="received")

    out, log = publish(meta, unit, unit.decide(True, send))
    assert copy0 == meta == restore_base(out, log)
    return out, log


class ModelTests(unittest.TestCase):
    def test_packaged_tree_scores_and_cache(self):
        g = load_model()
        self.assertIs(g, load_model())
        self.assertEqual((len(g.trees), len(g.columns), g.cap), (360, 208, 6))
        # Independent LightGBM raw predictions on the locked 208-column model.
        self.assertAlmostEqual(g.margin({}), 6.020086025049321, places=13)
        self.assertAlmostEqual(g.margin(dict.fromkeys(g.columns, 1)), 5.214279319627363, places=13)
        varied = {field: i % 9 for i, field in enumerate(g.columns)}
        self.assertAlmostEqual(g.margin(varied), 2.4878894943865437, places=13)
        with self.assertRaises(ValueError):
            g.margin({g.columns[1]: float("nan")})

    def test_invalid_tree_rejected_before_scoring(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.json"
            # The root points back to itself.
            f.write_text(
                json.dumps(
                    dict(
                        format="kci-binary/1",
                        columns=["x"],
                        margin=0,
                        cap=1,
                        trees=[[[[0, 0, 0, -1]], [1, 2]]],
                    )
                ),
                encoding="utf8",
            )
            with self.assertRaises(ValueError):
                Gate(f)

    def test_stable_cap_only_above_threshold_and_eligible(self):
        g = load_model()
        probes = [
            Focus(k, dict(score=s), (1,), (), k != "YEAR")
            for k, s in zip(
                FIELDS,
                [g.threshold + 1, g.threshold + 1, g.threshold + 2]
                + [g.threshold + 1] * 6
                + [g.threshold - 0.01],
            )
        ]
        with (
            patch("localblocks.fieldgate.describe", return_value=probes),
            patch.object(g, "margin", lambda r: r["score"]),
        ):
            choices = g.decide(None)
        self.assertEqual(
            [k for k, d in choices.items() if d["send"]], [f for f in FIELDS if f != "YEAR"][: g.cap]
        )

    def test_threshold_inclusive_and_eligibility(self):
        g = load_model()
        probes = [
            Focus(k, {"x": score}, (1,), (), i != 2)
            for i, (k, score) in enumerate(zip(FIELDS, [g.threshold - 1e-8, g.threshold, g.threshold + 1]))
        ]
        with (
            patch("localblocks.fieldgate.describe", return_value=probes),
            patch.object(g, "margin", lambda x: x["x"]),
        ):
            selected = g.decide(None)
        self.assertEqual([f for f, x in selected.items() if x["send"]], ["JOURNAL_EN"])

    def test_keywords_require_explicit_subject_classification(self):
        from localblocks.fieldgate.candidates.roles import classification_tail

        base = ["지역 문화", "A12"]
        self.assertFalse(classification_tail(base, {}))
        wrong = {1: {"rows": [{"text": "JEL Code: K07, B23"}]}}
        self.assertFalse(classification_tail(base, wrong))
        marked = {1: {"rows": [{"text": "JEL Code: K07, A12"}]}}
        self.assertTrue(classification_tail(base, marked))
        self.assertTrue(classification_tail(["고용JEL 번호: B23", "A12"], {}))

    def test_separators_must_be_inside_terms(self):
        from localblocks.fieldgate.candidates.roles import term_integrity

        terms = ["Physics", "Arts", "Cinema", "Mathematics"]
        original = {"KEYWORD": []}
        page = {
            1: {
                "rows": [
                    {"text": "Keywords: Physics, Arts, Cinema, Mathematics"},
                    {"text": "01 Jan received; 01 Feb revised; 07 Mar accepted."},
                ]
            }
        }
        self.assertFalse(term_integrity("KEYWORD_EN", terms, original, page))
        self.assertFalse(term_integrity("KEYWORD", ["저작권", "콘텐츠"], {"KEYWORD_EN": []}, {}))
        page[1]["rows"] = [{"text": "Keywords: Physics; Arts, Cinema; Mathematics"}]
        self.assertTrue(term_integrity("KEYWORD_EN", terms, original, page))

    def test_role_signal_is_scored_without_bypassing_eligibility(self):
        from localblocks.fieldgate import describe

        g = load_model()
        row = Focus("KEYWORD", {"english": 0, "has_tail": True}, (), (), False)
        b = SimpleNamespace(page_signals={"KEYWORD": {"rx_misplaced": 1}})
        with (
            patch("localblocks.fieldgate._describe", return_value=[row]),
            patch("localblocks.fieldgate.details", return_value={"KEYWORD": {"bx_alt_direct": 1}}),
        ):
            self.assertEqual(describe(b)[0].row, {"rx_misplaced": 1})
            self.assertFalse(g.decide(b)["KEYWORD"]["send"])

    def test_neighbor_window_preserves_classifier(self):
        b = Bundle(
            {
                "REFERENCE": ["reference", "damaged \ufffd edition", "other row", "foreign \ufffd text"],
                "JOURNAL": None,
                "JOURNAL_EN": None,
            },
            {},
            {},
            info={"observed": [2, 3, 4, 5, 6]},
        )
        for i, p in enumerate([2, 3, 4, 6]):
            b.local.append(
                Group(
                    "REFERENCE",
                    "item_edge",
                    at=i,
                    meta={"page": p},
                    choices=[SimpleNamespace(features=dict(cross_page=1, prev_closed=0))],
                )
            )
        flags = {"REFERENCE": dict(pages=[4], score=0.7, send=False)}
        extend_reference_window(b, flags)
        self.assertEqual(flags["REFERENCE"]["pages"], [4])
        flags["REFERENCE"]["send"] = True
        extend_reference_window(b, flags)
        self.assertEqual(flags["REFERENCE"]["gate_pages"], [4])
        self.assertEqual(flags["REFERENCE"]["pages"], [3, 4])
        self.assertEqual(flags["REFERENCE"]["score"], 0.7)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.meta = {"title": {"value": "유지할 제목"}}
        self.unit = fixture(self.meta, {"JOURNAL_EN": [1]}, [["Example Quarterly"], ["Wrong page"]])

    def test_published_value_evidence_and_rollback(self):
        after, ledger = apply(self.meta, self.unit, {"JOURNAL_EN": answer("Example Quarterly")})
        self.assertEqual(ledger["changed"], ["JOURNAL_EN"])
        self.assertEqual(after["journal_en"]["box"], [10, 5, 90, 14])
        self.assertEqual(after["journal_en"]["confidence"]["source"], "fieldgate_review")
        self.assertNotIn("journal_en", self.meta)
        after["journal_en"]["value"] = "a later edit"
        with self.assertRaises(ValueError):
            restore_base(after, ledger)

    def test_no_trigger_or_local_mode_never_calls_network(self):
        send = Mock(side_effect=AssertionError("network forbidden"))
        for unit, enabled, status in [
            (fixture({}, {}, [[]]), True, "not_required"),
            (self.unit, False, "local_only"),
        ]:
            y = unit.decide(enabled, send)
            self.assertEqual(y[-1]["status"], status)
            self.assertEqual(y[0], unit.bundle.original)
        send.assert_not_called()

    def test_unknown_fields_ticket_and_wrong_evidence_fail_closed(self):
        for answers, extra in [
            ({"TITLE": answer("Example Quarterly")}, {}),
            ({"JOURNAL_EN": answer("Example Quarterly")}, {"ticket": "expired"}),
            ({"JOURNAL_EN": answer("Example Quarterly", evidence=[proof(2, "u1_0")])}, {}),
            ({"JOURNAL_EN": answer("Example Quarterly", evidence=[proof(uid="not-a-block")])}, {}),
            ({"JOURNAL_EN": answer("Example Quarterly", evidence=[proof(channel="mineru")])}, {}),
            ({"JOURNAL_EN": answer("Another Academic Journal")}, {}),
            ({"JOURNAL_EN": answer("")}, {}),
        ]:
            with self.subTest(extra=extra, answers=answers):
                out, log = apply(self.meta, self.unit, answers, **extra)
                self.assertEqual(out, self.meta)
                self.assertEqual(log["log"]["JOURNAL_EN"]["status"], "rejected")

    def test_malformed_json_is_not_a_reply(self):
        for text in [
            '{"answers":{},"answers":{}}',
            '{"answers":{"a":NaN}}',
            '{"answers":{"x":3.5}}',
            "[]",
            "<markup>",
        ]:
            with self.assertRaises(ValueError):
                decode(text, 512)
        _, _, _, _, status = self.unit.decide(True, lambda p: ("bad json", dict(status="received")))
        self.assertEqual(status["status"], "invalid_json")

    def test_mutated_request_cannot_send_or_apply(self):
        self.unit.request["tasks"]["JOURNAL_EN"]["current"] = "poison"
        sender = Mock()
        with self.assertRaisesRegex(ValueError, "stale_request"):
            self.unit.decide(True, sender)
        sender.assert_not_called()

    def test_keep_defer_and_timeout(self):
        for action in ("keep", "defer"):
            out, log = apply(self.meta, self.unit, {"JOURNAL_EN": answer(action=action)})
            self.assertEqual(out, self.meta)
            self.assertEqual(log["log"]["JOURNAL_EN"]["status"], action)
        review = Review(True)
        review.prepared = self.unit
        audit = {}
        with patch(
            "localblocks.fieldgate.review.handoff", side_effect=TimeoutError("must not enter audit")
        ):
            self.assertEqual(review.finish(self.meta, audit), self.meta)
        self.assertEqual(audit["fieldgate"]["status"], "unavailable")
        self.assertNotIn("must not enter audit", json.dumps(audit))
        self.assertIsNone(review.prepared)

    def test_failed_capture_does_not_lose_base(self):
        review = Review(True)
        audit = {}
        review.capture({}, {}, {}, {}, {}, None)
        self.assertIs(review.finish(self.meta, audit), self.meta)
        self.assertEqual(audit["fieldgate"]["status"], "gate_failed")

    def test_coincident_page_is_sent_once(self):
        unit = fixture({}, {"JOURNAL_EN": [1], "YEAR": [1]}, [["Example Quarterly 2023"]])
        self.assertEqual(list(unit.request["views"]), [1])
        out, log = apply({}, unit, {"JOURNAL_EN": answer("Example Quarterly"), "YEAR": answer("2023")})
        self.assertEqual(out["year"]["value"], 2023)
        self.assertEqual(log["changed"], ["JOURNAL_EN", "YEAR"])


class StructuredFields(unittest.TestCase):
    def test_roman_names_must_fit_the_byline(self):
        meta = {"authors": [{"name": "가연"}, {"name": "나연"}]}
        q = fixture(meta, {"AUTHOR_EN": [1]}, [["Gayeon and Nayeon"]])
        out, _ = apply(meta, q, {"AUTHOR_EN": answer(["Gayeon", "Nayeon"])})
        self.assertEqual([a["roman"] for a in out["authors"]], ["Gayeon", "Nayeon"])
        out, log = apply(meta, q, {"AUTHOR_EN": answer(["Gayeon"])})
        self.assertEqual(out, meta)
        self.assertEqual(log["log"]["AUTHOR_EN"]["error"], "roman_alignment")

    def test_cannot_give_an_existing_binding_to_a_different_person(self):
        meta = {
            "authors": [dict(name="김하나", affiliation="가상대", roman="Hana Kim")],
            "affiliations": ["가상대"],
        }
        q = fixture(meta, {"AUTHOR": [1]}, [["이한별"]])
        out, log = apply(meta, q, {"AUTHOR": answer(["이한별"])})
        self.assertEqual(out, meta)
        self.assertFalse(log["changed"])

    def test_author_insert_preserves_existing_roman(self):
        meta = {"authors": [dict(name="김하나", roman="Hana Kim")]}
        q = fixture(meta, {"AUTHOR": [1]}, [["김하나 이한별"]])
        out, _ = apply(meta, q, {"AUTHOR": answer(["김하나", "이한별"])})
        self.assertEqual(project(out)["AUTHOR_EN"], ["Hana Kim"])
        self.assertIsNone(out["authors"][1]["roman"])

    def test_keep_spelling_and_fill_missing_link(self):
        meta = {"authors": [dict(name="김하나")], "affiliations": ["가상대"]}
        q = fixture(meta, {"AFFILIATION": [1]}, [["김하나*", "* 가상대"]])
        self.assertEqual(q.request["tasks"]["AFFILIATION"]["authors"], ["김하나"])
        aff = proof(uid="u0_1")
        link = dict(author="김하나", aff_indices=[0], evidence=[proof(), aff])
        out, log = apply(meta, q, {"AFFILIATION": answer(action="keep", evidence=[aff])}, relations=[link])
        self.assertEqual(project(out), project(meta))
        self.assertEqual(out["authors"][0]["affiliation"], "가상대")
        self.assertEqual(log["changed"], ["AFFILIATION"])
        self.assertEqual(log["log"]["AFFILIATION"]["bindings"], 1)
        self.assertEqual(len(log["proof"]["AFFILIATION"]["relations"]), 1)

    def test_discard_duplicate_keeps_the_retained_uid(self):
        same = "Example, 2001. An Imaginary Book."
        meta = {"references": [dict(raw=same, uid=f"u0_{i}", page=1) for i in range(2)]}
        q = fixture(meta, {"REFERENCE": [1]}, [[same, same]])
        drop = dict(index=0, op="drop", cause="duplicate", peer=1, evidence=[proof(), proof(uid="u0_1")])
        out, log = apply(meta, q, {"REFERENCE": answer(action="edit", edits=[drop])})
        self.assertEqual(out["references"], [meta["references"][1]])
        audit = dict(references=[{"which": i} for i in range(2)])
        self.assertEqual(audit_update(meta, out, log, audit)["references"], [{"which": 1}])

    def test_verified_institution_link_and_bad_index(self):
        meta = {
            "authors": [dict(name="김하나", affiliation="김하나 가상대")],
            "affiliations": ["김하나 가상대"],
        }
        q = fixture(meta, {"AFFILIATION": [1]}, [["김하나 가상대 연구원"]])
        a = {"AFFILIATION": answer(["가상대"])}
        link = dict(author="김하나", aff_indices=[0], evidence=[proof()])
        out, log = apply(meta, q, a, relations=[link])
        self.assertEqual(out["authors"][0]["affiliations"], ["가상대"])
        self.assertEqual(log["changed"], ["AFFILIATION"])
        out, log = apply(meta, q, a, relations=[dict(link, aff_indices=[3])])
        self.assertIn("relation_error", log["log"]["AFFILIATION"])
        self.assertNotIn("affiliations", out["authors"][0])

    def test_affiliation_is_not_a_degree_after_employer(self):
        meta = {"affiliations": ["원문"]}
        q = fixture(meta, {"AFFILIATION": [1]}, [["가상 연구소 근무, 제이대학 수학과 박사"]])
        out, log = apply(meta, q, {"AFFILIATION": answer(["제이대학 수학과"])})
        self.assertEqual(out, meta)
        self.assertEqual(log["log"]["AFFILIATION"]["error"], "degree_without_affiliation")
        out, log = apply(meta, q, {"AFFILIATION": answer(["가상 연구소"])})
        self.assertEqual(out["affiliations"], ["가상 연구소"])

    def test_second_independent_affiliation_occurrence_is_allowed(self):
        meta = {"affiliations": ["원문"]}
        q = fixture(meta, {"AFFILIATION": [1]}, [["기관 근무, 제이대학 박사\n제이대학 연구원"]])
        out, log = apply(meta, q, {"AFFILIATION": answer(["제이대학"])})
        self.assertEqual(out["affiliations"], ["제이대학"])

    def test_summary_decimal_sign_must_be_attested(self):
        for token, attempt in [("−0.845", "0.845"), ("0.845", "-0.845"), ("-0.845", "+0.845")]:
            meta = {"abstract_en": {"value": "A short text."}}
            prefix = "The standardized effect for this sample of participants was r = "
            q = fixture(meta, {"ABSTRACT_EN": [1]}, [[prefix + token]])
            out, log = apply(meta, q, {"ABSTRACT_EN": answer(prefix + attempt)})
            self.assertEqual(out, meta)
            self.assertEqual(log["log"]["ABSTRACT_EN"]["error"], "unsupported_decimal_sign")
            out, _ = apply(meta, q, {"ABSTRACT_EN": answer(prefix + token.replace("−", "-"))})
            self.assertEqual(project(out)["ABSTRACT_EN"], prefix + token.replace("−", "-"))

    def test_summary_decimal_sign_cannot_be_borrowed_twice(self):
        meta = {"abstract_en": {"value": "A short text."}}
        prefix = "The reported changes for the two groups were respectively "
        q = fixture(meta, {"ABSTRACT_EN": [1]}, [[prefix + "-0.67 and 0.67"]])
        out, log = apply(meta, q, {"ABSTRACT_EN": answer(prefix + "-0.67 and -0.67")})
        self.assertEqual(out, meta)
        self.assertEqual(log["log"]["ABSTRACT_EN"]["error"], "unsupported_decimal_sign")

    def test_clipped_summary_not_allowed(self):
        meta = {"abstract": {"value": "표지와 요약 내용 " * 45}}
        q = fixture(meta, {"ABSTRACT": [1]}, [["짧은 요약"]])
        out, log = apply(meta, q, {"ABSTRACT": answer("짧은 요약")})
        self.assertEqual(out, meta)
        self.assertEqual(log["log"]["ABSTRACT"]["error"], "summary_clipped")

    def test_single_character_against_two_channels(self):
        raw = "Han (2004). Journal of Ecolog."
        alt = "Han (2004). Journal of Ecology."
        meta = {"references": [dict(raw=raw, uid="u0_0", page=1)]}
        q = fixture(meta, {"REFERENCE": [1]}, [[dict(dots=alt, mineru=raw, paddle=raw)]])
        change = dict(index=0, op="set", value=alt, evidence=[proof()])
        out, log = apply(meta, q, {"REFERENCE": answer(action="edit", edits=[change])})
        self.assertEqual(out, meta)
        self.assertEqual(log["log"]["REFERENCE"]["edits"][0]["error"], "one_change_minority")

    def test_references_require_local_actions_with_the_correct_anchor(self):
        meta = {"references": [dict(raw="A long cited reference from 2019.", uid="u0_0", page=1)]}
        q = fixture(meta, {"REFERENCE": [1]}, [["A long cited reference from 2019.", "Different text"]])
        for item in [
            answer(["An entire new bibliography"]),
            answer(
                action="edit",
                edits=[dict(index=0, op="set", value="Different text", evidence=[proof(uid="u0_1")])],
            ),
            answer(
                action="edit",
                edits=[dict(index=0, op="drop", cause="nonreference", peer=None, evidence=[proof()])],
            ),
        ]:
            out, log = apply(meta, q, {"REFERENCE": item})
            self.assertEqual(out, meta)
            self.assertEqual(log["log"]["REFERENCE"]["status"], "rejected")

    def test_removal_updates_citations_and_preserves_audit(self):
        junk = "Received 2022.03.01"
        good = "[4] Han. 2008. Korean Polity."
        refs = [dict(raw=junk, uid="u0_0", page=1), dict(raw=good, num=4, uid="u0_1", page=1)]
        span = dict(
            kind="numeric",
            citation_text="[4]",
            sentence="[4] shows",
            offset=[0, 3],
            linked_refs=[dict(index=1, uid="u0_1", num=4)],
        )
        meta = {"references": refs, "citation_spans": [span]}
        q = fixture(meta, {"REFERENCE": [1]}, [[junk, good]], risks={0: "editorial_dates"})
        step = dict(index=0, op="drop", cause="nonreference", peer=None, evidence=[proof()])
        out, log = apply(meta, q, {"REFERENCE": answer(action="edit", edits=[step])})
        self.assertEqual(out["references"], [refs[1]])
        self.assertEqual(out["citation_spans"][0]["linked_refs"][0]["index"], 0)
        audit = dict(
            references=[dict(uid=r["uid"]) for r in refs],
            cspan={},
            layout_reference_region=dict(entry_count=2),
        )
        updated = audit_update(meta, out, log, audit)
        self.assertEqual(updated["references"], [dict(uid="u0_1")])
        self.assertEqual(updated["layout_reference_region"]["entry_count"], 1)
        self.assertEqual(updated["cspan"]["conf_dist"], {"exact": 1})
        self.assertEqual(log["prior_audit"], audit)


class SharedTransport(unittest.TestCase):
    def test_models_prompts_retry_and_fallback(self):
        cfg = dict(
            channels=[
                dict(label=k, model="test-" + k, endpoint="http://example.invalid/" + k, api_key="key-" + k)
                for k in ("primary", "backup")
            ]
        )
        calls = []

        def fake(request, **kwargs):
            payload = json.loads(request.data)
            calls.append(
                (payload["model"], request.get_header("Authorization"), payload["messages"][0]["content"])
            )
            if payload["model"] == "test-primary":
                raise TimeoutError("primary unavailable")
            return io.BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')

        with (
            patch("urllib.request.urlopen", side_effect=fake),
            patch.object(ner_lite, "llm_slots") as slots,
            patch.object(ner_lite, "_LAST_CHANNEL", [None]),
        ):
            self.assertEqual(ner_lite.make_model(cfg)("entity prompt"), "ok")
            out, status = handoff("field prompt", cfg=cfg)
            slots.assert_called_once_with()
        self.assertEqual(out, "ok")
        self.assertEqual(status, dict(status="received", model="test-backup", channel="backup"))
        self.assertEqual([q[:2] for q in calls[:2]], [q[:2] for q in calls[2:]])
        self.assertEqual([q[2] for q in calls], [ner_lite.PROMPT_SYS] * 2 + [PROMPT] * 2)
        self.assertNotIn("key-", json.dumps(status))

    def test_empty_explicit_config_does_not_fall_back_to_machine_settings(self):
        with patch.object(pipeline, "load_cfg") as config, patch.object(ner_lite, "call_llm") as call:
            self.assertEqual(handoff("test", cfg={}), (None, {"status": "unconfigured"}))
            call.assert_not_called()
            config.assert_not_called()

    def test_workbench_uses_one_configuration_snapshot(self):
        ctx = {}
        cfg = {"channels": []}
        with patch.object(pipeline, "load_cfg", return_value={"llm": cfg}) as load:
            self.assertIs(stages._job_llm(ctx), cfg)
            self.assertIs(stages._job_llm(ctx), cfg)
            load.assert_called_once_with()
        self.assertNotIn("log_details", ctx)


if __name__ == "__main__":
    unittest.main()
