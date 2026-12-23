"""Offline, synthetic checks of per-field transport, attribution and publication."""
from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

from localblocks.fieldgate import compact, heading, reference_check, review, scan_heading
from localblocks.fieldgate.apply import ticket
from localblocks.fieldgate.publish import chain_retry, publish, restore_base
from odps import build_report as br
from tests.test_fieldgate import answer, fixture, proof
from tests.test_printed_byline import make_page, paper, rendered


def received(body, answers, **rest):
    msg = dict(ticket=json.loads(body)["ticket"], answers=answers, **rest)
    return json.dumps(msg), dict(status="received", usage=dict(prompt_tokens=17))


def routed(meta, unit, send):
    result, gate = publish(meta, unit, unit.dispatch(True, send))
    assert restore_base(result, gate) == meta
    return result, gate


class HeadingTransportTests(TestCase):
    def test_mixed_request_separates_reference_checks_and_preserves_summary_page(self):
        m = paper("김지연")
        m["references"] = [dict(raw="Citation text", uid="u1_0", page=2)]
        tasks = {"AUTHOR": [1], "TITLE": [1], "REFERENCE": [1, 2], "ABSTRACT": [1]}
        texts = [["실험 논문", "김지연", "국문초록", "본문", "more", "only long"], ["Citation text"]]
        z = replace(fixture(m, tasks, texts, anchors={0: (2, "u1_0")}), packed=True)
        initial = deepcopy(z.request)
        seen = []

        def send(body):
            msg = json.loads(body)
            if set(msg["tasks"]) == {"REFERENCE"}:
                seen.append({"REFERENCE"})
                self.assertEqual(msg["tasks"]["REFERENCE"]["mode"], reference_check.MODE)
                self.assertEqual(msg["tasks"]["REFERENCE"]["check"], [0])
                self.assertEqual(review.system_prompt(body, True), reference_check.PROMPT)
                via = next(r[0] for b in msg["views"]["2"] for r in b[3] if r[2] == "Citation text")
                checks = [dict(index=0, op="keep", via=[via])]
                return received(body, {"REFERENCE": dict(checks=checks)})
            pages = {int(p): compact.expand(v) for p, v in msg["views"].items()}
            self.assertEqual(ticket(dict(tasks=msg["tasks"], views=pages)), msg["ticket"])
            fields = set(msg["tasks"])
            seen.append(fields)
            if fields & heading.SHORT:
                self.assertEqual(len(fields), 1)
                self.assertEqual(list(pages), [1])
                self.assertEqual(pages[1]["blocks"], initial["views"][1]["blocks"][:2])
                self.assertNotIn("REFERENCE", review.system_prompt(body, True))
            else:
                self.assertEqual(pages, {1: initial["views"][1]})
                self.assertNotIn("REFERENCE", review.system_prompt(body, True))
            return received(body, {k: answer(action="keep") for k in fields})

        result, gate = routed(m, z, send)
        self.assertEqual((result, z.request), (m, initial))
        self.assertEqual(len(seen), 4)
        self.assertEqual(seen[-2:], [{"REFERENCE"}, {"ABSTRACT"}])
        self.assertEqual(gate["log"]["REFERENCE"]["status"], "keep")
        self.assertEqual(set(gate["sent"]), set(tasks))
        status = gate["transport"]
        self.assertEqual(len({p["ticket"] for p in status["parts"]}), 4)
        self.assertEqual(status["usage"], {"prompt_tokens": 68})
        self.assertEqual([p["context"] for p in status["parts"]],
                         ["heading", "heading", "reference_items", "full"])

    def test_no_hidden_evidence_or_cross_task_answers(self):
        m = paper("김지연")
        z = fixture(m, {"AUTHOR": [1], "TITLE": [1]}, [["실험 논문", "김지연", "목차", "후보 제목"]])

        def send(body):
            if "AUTHOR" in json.loads(body)["tasks"]:
                return received(body, {"TITLE": answer(action="keep")})
            return received(body, {"TITLE": answer("후보 제목", evidence=[proof(1, "u0_3")])})

        result, g = routed(m, z, send)
        self.assertEqual(result, m)
        self.assertEqual(g["log"]["TITLE"]["error"], "unknown_channel_or_uid")
        self.assertEqual(g["log"]["AUTHOR"]["error"], "unrequested_field")

    def test_stale_snapshot_and_parent_ticket_are_refused(self):
        m = paper("김지연")
        z = fixture(m, {"TITLE": [1]}, [["실험 논문", "김지연", "목차", "내용"]])
        wrong = json.dumps(dict(ticket=z.digest, answers=dict(TITLE=answer(action="keep"))))
        _, g = routed(m, z, lambda _: (wrong, dict(status="received")))
        self.assertEqual(g["log"]["TITLE"]["error"], "stale_reply")
        z.request["tasks"]["TITLE"]["current"] = "changed"
        with self.assertRaisesRegex(ValueError, "stale_request"):
            z.dispatch(True, lambda _: self.fail("stale request escaped"))

    def test_one_timeout_does_not_discard_the_other_verified_field(self):
        m = paper("김지연")
        z = fixture(m, {"AUTHOR": [1], "TITLE": [1]}, [["실험 논문 부제", "김지연"]])

        def send(body):
            if "AUTHOR" in json.loads(body)["tasks"]:
                raise TimeoutError("do not log this")
            return received(body, {"TITLE": answer("실험 논문 부제")})

        new, g = routed(m, z, send)
        self.assertEqual(new["title"]["value"], "실험 논문 부제")
        self.assertEqual(g["status"], "partial")
        self.assertEqual(g["log"]["AUTHOR"]["status"], "no_response")
        self.assertEqual(set(g["sent"]), {"TITLE", "AUTHOR"})
        self.assertNotIn("do not log this", str(g))

    def test_fallback_when_only_support_is_below_the_cut(self):
        m = paper("김지연")
        z = fixture(m, {"AUTHOR": [1]}, [["실험 논문", "제목", "목차", "별도 서명 김지연"]])
        self.assertEqual(heading.select(z, ["AUTHOR"]).request, z.request)
        _, gate = routed(m, z, lambda _: (None, dict(status="unconfigured")))
        self.assertEqual(gate["sent"], [])
        self.assertEqual(gate["transport"]["parts"][0]["context"], "full")
        self.assertEqual(z.dispatch(False, self.fail)[-1], {"status": "local_only"})

    def test_preserve_name_annotations_only_for_relevant_fields(self):
        m = paper("김미정(金美正)")
        line = "김미정(金美正) / 이현수 옮김"
        z = fixture(m, {"AUTHOR": [1], "TITLE": [1]}, [[line]])
        body = heading.select(z, ["AUTHOR"]).payload()
        prompt = review.system_prompt(body, True)
        self.assertIn("汉字原名", prompt)
        self.assertIn("斜线", prompt)
        self.assertNotIn("김미정", prompt)
        title = review.system_prompt(heading.select(z, ["TITLE"]).payload(), True)
        self.assertNotIn("斜线", title)
        self.assertNotIn("汉字原名", title)
        self.assertIn("副题", title)


class PublicationTests(TestCase):
    def test_corroboration_preserves_roman_and_institution_bindings(self):
        m = paper("서지수")
        m["authors"][0].update(roman="Jisu Seo", role="교신저자")
        texts = ["홍길동**⋅서지수***", "** 제1저자, 한국대학교 언어학과 박사", "*** 교신저자, 한국대학교 언어학부 교수"]
        z = fixture(m, {"AUTHOR": [1]}, [texts])
        z.printed = make_page(*texts)
        updated, g = routed(m, z, lambda body: received(body, {"AUTHOR": answer(["홍길동", "서지수"])}))
        self.assertEqual(g["log"]["AUTHOR"]["status"], "corroborated")
        self.assertEqual(g["corroborated"]["AUTHOR"]["evidence"], [proof()])
        self.assertEqual(rendered(updated), ["홍길동", "서지수"])
        self.assertEqual(updated["authors"][1]["roman"], "Jisu Seo")
        self.assertEqual([a["affiliation"] for a in updated["authors"]], ["한국대학교 언어학과", "한국대학교 언어학부"])
        _, conflict = routed(m, z, lambda body: received(body, {"AUTHOR": answer(["서지수", "홍길동"])}))
        self.assertEqual(conflict["log"]["AUTHOR"]["error"], "printed_byline_conflict")

    def test_affiliations_see_verified_author_order_and_do_not_share_reference_actions(self):
        m = paper("서지수")
        m.update(affiliations=["한국대학교"], references=[dict(page=2, uid="u1_0", raw="Citation A")])
        selected = {"AUTHOR": [1], "AFFILIATION": [1], "REFERENCE": [2]}
        z = fixture(m, selected, [["홍길동 · 서지수", "한국대학교"], ["Citation A"]], anchors={0:(2, "u1_0")})
        z.packed = True
        names = ["홍길동", "서지수"]
        calls = []

        def send(body):
            req = json.loads(body)
            f, = req["tasks"]
            calls.append(f)
            if f == "AUTHOR":
                return received(body, {f: answer(names)})
            if f == "AFFILIATION":
                self.assertEqual(req["tasks"][f]["authors"], names)
                self.assertEqual(list(req["views"]), ["1"])
                self.assertNotIn("REFERENCE", review.system_prompt(body, True))
                self.assertIn("relations", review.system_prompt(body, True))
                links = [dict(author=n, aff_indices=[0], evidence=[proof(), proof(1, "u0_1")]) for n in names]
                return received(body, {f: answer(action="keep", evidence=[proof(1, "u0_1")])}, relations=links)
            via = req["views"]["2"][0][3][0][0]
            return received(body, {f: dict(checks=[dict(index=0, op="keep", via=[via])])})

        new, gate = routed(m, z, send)
        self.assertEqual(calls, ["AUTHOR", "AFFILIATION", "REFERENCE"])
        self.assertEqual(gate["log"]["REFERENCE"]["status"], "keep")
        self.assertEqual(z.request["tasks"]["AFFILIATION"]["authors"], ["서지수"])
        self.assertEqual([a["affiliation"] for a in new["authors"]], ["한국대학교", "한국대학교"])
        self.assertEqual(gate["transport"]["parts"][1]["byline_ticket"], gate["transport"]["parts"][0]["ticket"])
        self.assertEqual(new["references"], m["references"])

    def test_invalid_or_incomplete_roman_does_not_destroy_a_valid_roster(self):
        m = paper("서지수")
        z = fixture(m, {"AUTHOR": [1], "AUTHOR_EN": [1]}, [["홍길동 · 서지수", "Jisu Seo"]])

        def send(body):
            f, = json.loads(body)["tasks"]
            value = answer(["홍길동", "서지수"]) if f == "AUTHOR" else answer(["Jisu Seo"], evidence=[proof(1, "u0_1")])
            return received(body, {f: value})

        new, g = routed(m, z, send)
        self.assertEqual(rendered(new), ["홍길동", "서지수"])
        self.assertEqual(g["log"]["AUTHOR_EN"]["error"], "roman_alignment")

    def test_retry_is_local_to_the_document_and_preserves_source_abstention(self):
        m = dict(paper("김지연"), doc="one")
        d = make_page("김지연 · 이현수")
        z = replace(fixture(m, {}, [["김지연 · 이현수"]]), printed=d, article="one")
        z.decisions["AUTHOR"]["score"] = .04
        retry = heading.retry(z, m, d, {}, ["AUTHOR"])
        self.assertEqual(retry.decisions["AUTHOR"]["score"], .04)
        self.assertTrue(retry.decisions["AUTHOR"]["retry"])
        self.assertFalse(retry.decisions["AUTHOR"]["previously_sent"])
        self.assertEqual(z.request["tasks"], {})
        for args in ((dict(m, doc="two"), d, ["AUTHOR"]), (m, make_page("김지연"), ["AUTHOR"]),
                     (m, d, ["REFERENCE"])):
            with self.assertRaises(ValueError):
                heading.retry(z, args[0], args[1], {}, args[2])
        z.bundle.info["upstream_abstain"] = True
        with self.assertRaisesRegex(ValueError, "upstream_abstain"):
            heading.retry(z, m, d, {}, ["AUTHOR"])
        trial = heading.retry(z, m, d, {}, ["AUTHOR"], diagnostic=True)
        decision = trial.dispatch(True, lambda body: received(body, {"AUTHOR": answer(["김지연", "이현수"])}))
        self.assertEqual(decision[1]["AUTHOR"]["error"], "upstream_abstain")
        self.assertEqual(decision[0]["AUTHOR"], ["김지연"])
        held, audit = publish(m, trial, decision)
        self.assertEqual(held, m)
        self.assertNotIn("printed_byline", audit)

    def test_multiple_publications_restore_to_first_input_and_verify_previous_audit(self):
        m = paper("김지연")
        z = fixture(m, {"TITLE": [1]}, [["실험 논문 요약"]])
        first, a = routed(m, z, lambda b: received(b, {"TITLE": answer("실험 논문 요약")}))
        z = fixture(first, {"TITLE": [1]}, [["실험 논문 요약 부제"]])
        last, b = routed(first, z, lambda s: received(s, {"TITLE": answer("실험 논문 요약 부제")}))
        c = chain_retry(b, a)
        self.assertEqual(restore_base(last, c), m)
        self.assertEqual(restore_base(last, b), first)
        with self.assertRaisesRegex(ValueError, "broken_lineage"):
            chain_retry(a, b)
        c["previous_review"]["changed"] = []
        with self.assertRaisesRegex(ValueError, "broken_lineage"):
            restore_base(last, c)


class HeadingBoundaryTests(TestCase):
    def test_subtitle_continuation_does_not_include_the_authors(self):
        current = "도시의 변화 - 한국 문학 작품 속의 기록과"
        truncated = "- 한국 문학 작품 속의 기록과\n「지역의 현황과 산업사」의 연구\n박연정**"
        credit = "- 한국 문학 작품 속의 기록과\n이성진 · 박지수 · 김선영 · 김영우"
        for text, expected in [(truncated, True), (credit, False)]:
            blocks = [dict(role="Text", box=[.2, .22, .85, .32], readings=dict(dots=text, mineru=text))]
            self.assertEqual(heading._cut_subtitle(current, blocks), expected)
            blocks[0]["readings"].pop("dots")
            self.assertFalse(heading._cut_subtitle(current, blocks))

    def test_displaced_title_requires_independent_heading(self):
        d = make_page("A study of the international economy")
        b = d["pages"]["1"]["blocks"][0]
        byline = "Jun Seo · Sung Kim"
        self.assertFalse(heading._displaced_title(byline, [1], d))
        b["kind"] = "Section-header"
        self.assertTrue(heading._displaced_title(byline, [1], d))
        self.assertFalse(heading._displaced_title("A study of international markets", [1], d))
        b["votes"] = b["votes"][:1]
        self.assertFalse(heading._displaced_title(byline, [1], d))

    def test_english_abstract_title_and_body_guards(self):
        m = dict(paper("김예은"), title_en=dict(value="This work was supported by grants."))
        z = fixture(m, {"TITLE_EN": [1]}, [["This work was supported by grants.", "한국어 제목"]])
        _, gate = routed(m, z, lambda b: received(b, {"TITLE_EN": answer(action="keep")}))
        self.assertEqual(gate["log"]["TITLE_EN"]["status"], "defer")
        reading = answer("한국어 제목", evidence=[proof(1, "u0_1")])
        new, gate = routed(m, z, lambda b: received(b, {"TITLE_EN": reading}))
        self.assertEqual(gate["log"]["TITLE_EN"]["error"], "not_english_title")
        self.assertEqual(new, m)

    def test_review_book_illustration_is_not_an_article_heading(self):
        m = dict(paper("홍길동"), title_en=dict(value="Journal of History"))
        z = fixture(m, {"TITLE_EN": [1]}, [["서평", "Cover", "A book on urban life"]])
        z.request["views"][1]["blocks"][1]["role"] = "Picture"
        z = replace(z)
        a = answer("A book on urban life", evidence=[proof(1, "u0_2")])
        new, g = routed(m, z, lambda b: received(b, {"TITLE_EN": a}))
        self.assertEqual(new, m)
        self.assertEqual(g["log"]["TITLE_EN"]["error"], "book_cover_only")

    def test_pdf_repetition_needs_multiple_cited_readings(self):
        raw = "The study of the the winter festival"
        shortened = "The study of the winter festival"
        z = fixture({}, {"TITLE_EN": [1]}, [[dict(mineru=raw, dots=raw)]])
        z.printed = make_page(raw)
        dots, mineru = proof(), proof(channel="mineru")
        self.assertEqual(heading._printed_repetition(z, shortened, [dots]), (shortened, None))
        self.assertEqual(heading._printed_repetition(z, shortened, [dots, mineru])[0], raw)
        z.printed = make_page(shortened)
        self.assertEqual(heading._printed_repetition(z, shortened, [dots, mineru]), (shortened, None))

    def test_compact_roman_requires_the_matching_person_and_never_converts_to_another_spelling(self):
        for name, roman in [("정진우", "Jin·Woo Jeong"), ("김가영", "KayoungKim"), ("박아르마", "Arma-Park")]:
            self.assertEqual(br.english_author_name(dict(name=name, roman=roman)), roman)
        for roman in ["Jin·Woo Jeong", "University-of-Korea", "DepartmentOfScience", "5th"]:
            self.assertEqual(br.english_author_name(dict(name="김가영", roman=roman)), "")

    def test_visual_candidate_is_new_and_repeated_and_every_hit_must_match(self):
        from PIL import Image

        word = "힘센여"
        self.assertEqual(list(scan_heading._candidates(word, "")), [])
        self.assertEqual(list(scan_heading._candidates(word + " " + word, word)), [])
        self.assertEqual(list(scan_heading._candidates(word + " " + word, "")), [(word, "쎈")])

        def render(text):
            image = Image.new("L", (320, 36))
            for i, char in enumerate(text):
                image.paste(scan_heading._sample(char), (2 + 38*i + (45 if i >= 3 else 0), 2))
            return image.point(lambda x: 255 if x > 128 else 0)

        for sample in ["힘센여힘센여", "힘센여힘쎈여", "가쎈여가쎈여"]:
            self.assertFalse(scan_heading._matches(render(sample), word, "쎈"))
        self.assertEqual(len(scan_heading._matches(render("힘쎈여힘쎈여"), word, "쎈")), 2)

    def test_ink_check_requires_corroborating_bands_and_same_pdf(self):
        from pathlib import Path

        word = "힘센여"
        line = word + " " + word
        doc = make_page(line, scan=True)
        doc["source"] = "not-the-test-file"
        items = [dict(uid="u0_0", channel=ch, role="Section-header", bands=[dict(box=(1, 2, 80, 11))],
                      text=line) for ch in ("dots", "mineru")]
        doc["pages"]["1"]["ink"] = dict(cells=items[:1])
        self.assertEqual(scan_heading._bands(doc, [proof()], word, line), [])
        doc["pages"]["1"]["ink"]["cells"] = items
        self.assertEqual(len(scan_heading._bands(doc, [proof()], word, line)), 1)
        self.assertIsNone(scan_heading.verify(doc, Path(__file__), [proof()], line, ""))
