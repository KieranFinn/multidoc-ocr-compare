"""Offline, synthetic review fixtures. No credentials, network or production writes."""
from contextlib import ExitStack, nullcontext
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fitz

import ner_lite
import stages
from localblocks.fieldgate import multilingual as multi, review
from localblocks.fieldgate.publish import restore_base
from tests.test_document_language import SAMPLE

TITLES = {
    "ru": ("Современньй анализ экономики", "Современный анализ экономики"),
    "fr": ("Les résultats de la rechercbe", "Les résultats de la recherche"),
    "pt": ("Educação e incluçao social", "Educação e inclusão social"),
}
CHANNEL = {"channels": [dict(label="test", endpoint="offline", model="stub", api_key="fake")]}


def reply(payload, *, action="choose", channel="dots"):
    request = json.loads(payload)
    answer = {"action": action}
    if action == "choose":
        answer["channel"] = channel
    return dict(ticket=request["ticket"], answers=dict.fromkeys(request["tasks"], answer))


def choose(payload, **kwargs):
    return json.dumps(reply(payload)), {"status": "received"}


class ReviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.article = self.root / "out" / "paper"
        self.page = self.article / "unified" / "page_0.json"
        self.page.parent.mkdir(parents=True)
        self.pdf = self.root / "uploads" / "paper.pdf"
        self.pdf.parent.mkdir()
        self.fixture()
        network = patch("urllib.request.urlopen", side_effect=AssertionError("network forbidden"))
        self.addCleanup(network.stop)
        network.start()

    def fixture(self, language="fr", *, level="mid", source="layoutx", values=None):
        self.language = language
        self.current, self.better = TITLES[language]
        box = [5, 10, 550, 52]
        values = values or [self.current, self.better, self.better]
        readings = [dict(ch=ch, text=v) for ch, v in zip(("mineru", "dots", "paddle"), values)]
        self.block = dict(uid="u0_0", page=1, type="Section-header", box=box, main_text=self.current,
                          readings=readings)
        self.save()
        self.meta = dict(doc="paper", title=dict(value=self.current, uid="u0_0", page=1, box=box,
                         confidence=dict(level=level, source=source)), authors=[dict(name="Protected author")],
                         references=[dict(raw="Untouched reference")], keywords=["unchanged"])
        self.audit = {"doc": "paper", "existing_review": {"item": True}}

    def save(self):
        content = dict(doc="paper", page=1, in_ref=False, w=595, h=842, unified=[
            self.block, dict(uid="u0_1", page=1, type="Text", box=[20, 80, 550, 600],
                             main_text=SAMPLE[self.language] * 6, readings=[])])
        self.page.write_text(json.dumps(content), encoding="utf8")

    def finish(self, *, enabled=True, language=None, llm=None):
        return multi.finish(self.meta, self.audit, article=self.article, pdf_path=self.pdf,
                            language=language or self.language, enabled=enabled, llm=llm or {})

    def test_three_profiles_use_existing_transport_and_exact_ocr_with_rollback(self):
        for language, rule in multi.RULES.items():
            with self.subTest(language=language), patch.object(ner_lite, "llm_slots", return_value=nullcontext()), \
                    patch.object(ner_lite, "_LAST_CHANNEL", [None]), \
                    patch.object(ner_lite, "_post", side_effect=lambda c, payload, **kw: choose(payload)[0]) as post:
                self.fixture(language)
                original = copy.deepcopy(self.meta)
                result = self.finish(llm=CHANNEL)
                post.assert_called_once()
                system = post.call_args.kwargs["system_prompt"]
                self.assertIn(rule, system)
                self.assertNotIn("韩语", system)
                self.assertNotIn(self.current, system)
                data = post.call_args.args[1]
                self.assertNotIn("Protected author", data)
                self.assertNotIn("Untouched reference", data)
                self.assertNotIn(str(self.root), data)
                self.assertEqual(json.loads(data)["language"], language)
                self.assertEqual(self.meta, original)
                self.assertEqual(result["title"]["value"], self.better)
                ledger = self.audit["fieldgate"]
                self.assertEqual(ledger["requested"], ["TITLE"])
                self.assertEqual(ledger["sent"], ["TITLE"])
                self.assertEqual(ledger["changed"], ["TITLE"])
                self.assertEqual([p["channel"] for p in ledger["proof"]["TITLE"]], ["dots", "paddle"])
                self.assertTrue(all(p["uid"] == "u0_0" and p["page"] == 1 and p["box"] == self.block["box"]
                                    and p["text"] == self.better for p in ledger["proof"]["TITLE"]))
                self.assertEqual(restore_base(result, ledger), original)
                self.assertTrue(self.audit["existing_review"]["item"])

    def test_no_call_for_offline_uncertain_or_unconfigured(self):
        with patch.object(review, "handoff") as send:
            self.assertIs(self.finish(enabled=False), self.meta)
            self.assertEqual(self.audit["fieldgate"]["status"], "local_only")
            for language in ("unknown", "mixed", "ko", "en", "zh"):
                self.assertIs(self.finish(language=language), self.meta)
                expected = "missing_korean_source" if language == "ko" else "no_profile"
                self.assertEqual(self.audit["fieldgate"]["reason"], expected)
            send.assert_not_called()
        self.assertIs(self.finish(), self.meta)
        self.assertEqual(self.audit["fieldgate"]["status"], "unconfigured")
        self.assertEqual(self.audit["fieldgate"]["sent"], [])

    def test_manual_and_curated_fields_are_never_sent(self):
        with patch.object(review, "handoff") as send:
            for protected in [dict(source_review=dict(fields=dict(title=self.meta["title"]))),
                              dict(carried_curation={"title": "web_record"}),
                              dict(ru_extraction=dict(protected=["title"]))]:
                self.audit = protected
                self.assertIs(self.finish(), self.meta)
                self.assertEqual(self.audit["fieldgate"]["decisions"]["TITLE"], "protected")
            for source in ("manual", "odps_manual", "publisher_registry", "web_record", "source_review"):
                self.fixture(source=source)
                self.assertIs(self.finish(), self.meta)
            send.assert_not_called()

    def test_printed_conflict_requires_human_even_with_two_votes(self):
        self.fixture("ru", level="high", source="ru_printed_title")
        with patch.object(review, "handoff", side_effect=choose) as send:
            self.assertEqual(self.finish(), self.meta)
            self.assertTrue(json.loads(send.call_args.args[0])["tasks"]["TITLE"]["check_only"])
        ledger = self.audit["fieldgate"]
        self.assertEqual(ledger["log"]["TITLE"]["status"], "defer")
        self.assertEqual(ledger["log"]["TITLE"]["reason"], "printed_conflict")
        self.assertEqual(ledger["changed"], [])

    def test_noise_ties_duplicate_channels_and_bad_anchors_abstain(self):
        current = self.current
        with patch.object(review, "handoff") as send:
            for other in (current + "1", current + " author", current.upper(), current[2:],
                          "Different words", "<script>bad</script>", current + "?", " "):
                self.fixture(values=[current, other, other])
                self.assertIs(self.finish(), self.meta)
            self.fixture(values=[current, self.better])
            self.assertIs(self.finish(), self.meta)
            self.fixture(level="high")
            self.assertIs(self.finish(), self.meta)
            self.fixture()
            self.block["readings"][2]["ch"] = "dots"
            self.save()
            self.assertIs(self.finish(), self.meta)
            for prop, value in (("uid", "wrong"), ("page", 2), ("box", [0, 3, 2, 1])):
                self.fixture()
                self.block[prop] = value
                self.save()
                self.assertIs(self.finish(), self.meta)
            send.assert_not_called()

    def test_pdf_clip_breaks_tie_only_if_it_supports_the_reading(self):
        for printed in (self.current, self.better):
            self.fixture(level="high", values=[self.current, self.better])
            with fitz.open() as pdf:
                pdf.new_page().insert_text((12, 34), printed, fontsize=11)
                pdf.save(self.pdf)
            with patch.object(review, "handoff", side_effect=choose) as send:
                result = self.finish()
                self.assertEqual(result["title"]["value"], printed)
                self.assertEqual(send.call_count, int(printed == self.better))
                if send.called:
                    proof = self.audit["fieldgate"]["proof"]["TITLE"]
                    self.assertEqual([p["channel"] for p in proof], ["dots", "pdf"])
            self.pdf.unlink()

    def test_reject_extraneous_text_stale_ticket_or_bad_json(self):
        for change in ("ticket", "fields", "value", "channel", "duplicate", "empty"):
            def invalid(payload, **kwargs):
                r = reply(payload)
                if change == "ticket":
                    r["ticket"] = "unrelated"
                if change == "fields":
                    r["answers"]["AUTHOR"] = {"action": "keep"}
                if change == "value":
                    r["answers"]["TITLE"]["value"] = "invented"
                if change == "channel":
                    r["answers"]["TITLE"]["channel"] = "mineru"
                data = json.dumps(r)
                if change == "duplicate":
                    data = '{"answers":{},"answers":{}}'
                if change == "empty":
                    data = None
                return data, dict(status="received")
            with self.subTest(change=change), patch.object(review, "handoff", side_effect=invalid):
                self.assertIs(self.finish(), self.meta)
                self.assertIn(self.audit["fieldgate"]["status"], ("validation_failed", "invalid_json"))
                self.assertEqual(self.audit["fieldgate"]["changed"], [])

    def test_live_evidence_changes_during_request(self):
        def mutate(payload, **kwargs):
            self.block["readings"].pop()
            self.save()
            return choose(payload)
        with patch.object(review, "handoff", side_effect=mutate):
            self.assertIs(self.finish(), self.meta)
            self.assertEqual(self.audit["fieldgate"]["status"], "validation_failed")

    def test_errors_and_defer_never_rewrite_metadata_or_leak_provider_details(self):
        with patch.object(review, "handoff", side_effect=TimeoutError("secret provider info")):
            self.assertIs(self.finish(), self.meta)
            self.assertEqual(self.audit["fieldgate"]["status"], "unavailable")
            self.assertNotIn("secret", json.dumps(self.audit))
        for action in ("keep", "defer"):
            with patch.object(review, "handoff", side_effect=lambda p, **kw: (
                    json.dumps(reply(p, action=action)), dict(status="received"))):
                self.assertEqual(self.finish(), self.meta)
                self.assertEqual(self.audit["fieldgate"]["log"]["TITLE"]["status"], action)
        self.page.write_text("{")
        self.assertIs(self.finish(), self.meta)
        self.assertEqual(self.audit["fieldgate"]["status"], "gate_failed")

    def test_desktop_blocks_unclassified_review_even_with_a_real_discrepancy(self):
        import workbench_jobs as jobs
        import layoutx.compare
        from layoutx import extended, extract, fingerprint, source_boundaries
        from metapy.common import load_audit

        source = self.article / "merged"
        source.mkdir()
        (source / "page_0.json").write_text("{}")
        baseline = {**self.meta, "authors": [], "affiliations": [], "keywords_en": []}
        sid = stages.ACTIVE_METADATA_ID
        with ExitStack() as stack:
            # Exercise routing, the actual candidate writer, publication, and audit.
            # Stub only the parsers which would require a full journal issue.
            stack.enter_context(patch.object(extract, "configure"))
            stack.enter_context(patch.object(fingerprint, "configure"))
            stack.enter_context(patch.object(fingerprint, "fingerprint", return_value={}))
            stack.enter_context(patch.object(extract, "extract", return_value=baseline))
            stack.enter_context(patch.object(extended, "_recover_front_fields", return_value=baseline))
            for owner, name in [(extended, "_recover_references"), (extended, "_recover_scalar_fields"),
                                (extended.references, "extract_footnotes"), (extended.references, "extract_references"),
                                (extended.abstracts, "extract_abstracts"), (extended.masthead, "extract_masthead"),
                                (extended.citations, "extract_citations"), (source_boundaries, "reconcile")]:
                stack.enter_context(patch.object(owner, name, return_value=None))
            stack.enter_context(patch("final_output.sync_metadata"))
            send = stack.enter_context(patch.object(review, "handoff", side_effect=choose))
            for scope in (None, "multilingual", "binary"):
                job = dict(workbench=True, doc="paper", pdf=str(self.pdf), field_review=True,
                           review_scope=scope, force=True)
                with self.subTest(scope=scope), jobs.scope(self.article.parent, job):
                    result = stages.run("paper", [sid], out_root=str(self.article.parent),
                                        review_llm=CHANNEL, field_review=True, log=lambda message: None)
                    self.assertTrue(result["ok"], result)
                    details = result["results"][sid]["log_details"]["fieldgate"]
                    self.assertEqual(details["requested"], ["TITLE"])
                    self.assertEqual(details["sent"], [])
                    self.assertEqual(details["status"], "local_only")
                    send.assert_not_called()
            # The explicit Python adapter stays available for offline development.
            for enabled in (None, False, True):
                with self.subTest(enabled=enabled):
                    result = stages.run("paper", [sid], out_root=str(self.article.parent),
                                        review_llm=CHANNEL, field_review=enabled, log=lambda message: None)
                    self.assertTrue(result["ok"], result)
                    self.assertEqual(send.call_count, int(enabled is True))
                    details = result["results"][sid]["log_details"]["fieldgate"]
                    self.assertEqual(details["language"], "法语")
                    self.assertEqual(details["changed"], ["TITLE"] if enabled else [])
                    active = json.loads((self.article / "metadata.json").read_bytes())
                    audit = load_audit(self.article)
                    self.assertEqual(active["publish_id"], audit["publish_id"])
                    self.assertEqual(active["title"]["value"], self.better if enabled else self.current)
                    self.assertEqual(audit["fieldgate"]["language"], "fr")
                    self.assertEqual(audit["fieldgate"]["status"], "received" if enabled else "local_only")

    def test_publication_stops_if_human_review_changes_during_request(self):
        from layoutx import extended
        path = self.article / "metadata_audit.json"
        path.write_text("{}")

        def concurrent_edit(*args, **kw):
            path.write_text('{"source_review":{"verified":true}}')
            return {}, self.meta

        ctx = dict(doc="paper", out_root=str(self.article.parent), field_review=True, review_llm={},
                   log=lambda message: None)
        with patch.object(stages, "extract_layoutx_candidate", side_effect=concurrent_edit), \
                patch.object(extended, "publish_active") as publish:
            with self.assertRaisesRegex(RuntimeError, "未发布"):
                stages._st_layoutx(ctx)
            publish.assert_not_called()
            self.assertTrue(json.loads(path.read_bytes())["source_review"]["verified"])

    def test_new_and_old_desktop_queues_require_a_classifier(self):
        import workbench_jobs as jobs
        sid = stages.ACTIVE_METADATA_ID
        (self.article / "merged").mkdir()
        (self.article / "merged" / "page_0.json").write_text("{}")
        self.pdf.write_bytes(b"fixture")
        for scope in (None, "multilingual", "binary"):
            job = dict(workbench=True, doc="paper", pdf=str(self.pdf), field_review=True, force=True)
            if scope:
                job["review_scope"] = scope
            with self.subTest(scope=scope), jobs.scope(self.article.parent, job), \
                    patch.object(stages, "extract_layoutx_candidate", side_effect=RuntimeError("stop")) as run:
                result = stages.run("paper", [sid], pdf=str(self.pdf), out_root=str(self.article.parent),
                                    field_review=True, review_llm={}, log=lambda message: None)
                self.assertFalse(result["ok"])
                self.assertTrue(run.call_args.kwargs["classifier_only"])
