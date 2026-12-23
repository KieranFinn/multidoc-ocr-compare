"""Offline, synthetic checks of reference boundaries, transport and publication."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase

from layoutx import reference_roles as roles, references
from localblocks import reference_margins as margins, reference_numbers as numbers, reference_sections as sections
from localblocks.fieldgate import heading, reference_check as refs, review
from localblocks.fieldgate import reference_options as options
from localblocks.fieldgate.apply import _source_role, book_edit, key, validate_drop
from localblocks.hanging_references import _stitch
from odps import field_review
from tests.test_fieldgate import fixture, proof
from tests.test_heading_review import received, routed


PARA = ("작가의 첫 장편소설 『바다를 향한 마음』 (1931~1932)은 당시 사람들의 삶을 다룬 작품이었다. "
        "이와 같은 작품을 통해 작가가 당시의 사회상을 어떻게 이해했는지 살펴볼 수 있다.")
CITE = "홍길동(2021). 바다를 향한 마음. 문학연구, 24(1), 21-29."
STAMP = "논문접수일 : 2025년 3월 12일"
FUND = "6) This work was supported by a research grant from the National Research Foundation."


def unit(uid, text, box, role="Text"):
    return dict(uid=uid, main_text=text, box=box, type=role,
                readings=[dict(ch="dots", text=text)], cross_page={})


def source(heading=True, dense=True):
    pages = {p: dict(w=100, h=120, in_ref=p >= 7, unified=[]) for p in range(9)}
    if heading:
        pages[4]["unified"].append(unit("title", "참고문헌", [6, 20, 20, 23], "Section-header"))
    for p in (4, 5):
        lines = "\n".join(f"[{i}] {CITE}" for i in range(1, 7))
        if dense or p == 4:
            pages[p]["unified"].append(unit(f"book-{p}", lines, [8, 30, 80, 105]))
    pages[6]["unified"].append(unit("end", "[부록] 실험표", [6, 11, 53, 16], "Section-header"))
    pages[8]["unified"].append(unit("tail", "[Abstract]", [6, 11, 53, 16], "Section-header"))
    return pages


class ReferenceRoles(TestCase):
    def test_two_columns_are_read_in_order_even_with_a_date_inside_prose(self):
        head = unit("head", "참고문헌", [56, 10, 74, 18], "Section-header")
        before = unit("prose", PARA, [4, 53, 47, 78])
        many = unit("real", "\n".join(f"[{i}] {CITE}" for i in range(1, 6)), [4, 20, 46, 50])
        same = unit("right", CITE, [56, 26, 90, 30])
        pg = dict(w=100, h=100, unified=[head, same, before, many])
        self.assertTrue(roles.prose(PARA))
        self.assertEqual(references.first_page_body_uids({3: pg}, {3}, (3, "head", 10, 18)), {3: {"prose"}})
        self.assertEqual(references.first_page_body_uids({3: pg}, {3}, None), {})
        self.assertEqual(roles.reason(PARA, None, [PARA], before["box"], head["box"], 100, 100), "previous_column")
        for text, number, readings in ((PARA, 1, [PARA]), (CITE, None, [CITE]), (PARA, None, [CITE])):
            self.assertFalse(roles.reason(text, number, readings, before["box"], head["box"], 100, 100))

    def test_ambiguous_geometry_and_other_column_are_not_exclusions(self):
        label = [.55, .51, .78, .56]
        self.assertEqual(roles.before([.56, .1, .95, .45], label, 1, 1), "above_heading")
        for box in (None, [-.1, .1, .4, .6], [.56, .3, .9, .7], [.08, .4, .9, .6]):
            self.assertFalse(roles.before(box, label, 1, 1))
        self.assertFalse(roles.before([.6, .1, .96, .4], [.1, .64, .3, .71], 1, 1))
        self.assertFalse(roles.block_reason(PARA, [.1, .1, .4, .6], None, 1, 1))

    def test_date_record_and_citation_with_appended_history_have_distinct_actions(self):
        self.assertTrue(roles.notice(STAMP))
        self.assertFalse(roles.notice("김진(2024). 「학회지 논문접수일과 심사」. 출판사."))
        self.assertIsNone(roles.editorial_cut("Chan (2021). Received wisdom and revised theories."))
        value = "12. Smith, A. (2018). A history of the press. Example Journal."
        history = "\nReceived : 2 March, 2023\nRevised : 15 March, 2023\nAccepted : 1 April, 2023\n2인익명 심사필"
        row = dict(raw=value + history, num=12)
        self.assertEqual(roles.inspect_entry(row, [], None, None, 1, 1),
                         dict(action="trim", reason="editorial_suffix", after=value))
        self.assertIsNone(roles.editorial_cut(value + history + "\nSmith (2022). Additional material."))
        self.assertFalse(roles.reason("1차", None, ["1차"], None, None, 1, 1))

    def test_numbered_funding_requires_direct_footnote_evidence(self):
        ix = {(1, "u0_0"): dict(role="Text", box=[.1, .1, .9, .2], readings={"dots": FUND})}
        self.assertFalse(_source_role(FUND, ix, [proof()]))
        ix[1, "u0_0"]["role"] = "Footnote"
        self.assertEqual(_source_role(FUND, ix, [proof()]), "funding_notice")
        ix[1, "u0_0"]["readings"]["dots"] = CITE
        self.assertFalse(_source_role(FUND, ix, [proof()]))

    def test_pre_appendix_list_needs_an_explicit_heading_and_continuous_evidence(self):
        audit = {}
        selected, head = references.reference_region(source(), list(range(9)), audit=audit)
        self.assertEqual(selected, {4, 5})
        self.assertEqual(head[1], "title")
        self.assertEqual(audit["recovered_before_appendix"]["appendix"], "end")
        no_appendix = source()
        no_appendix[6]["unified"][0]["main_text"] = "자료"
        for pg in (source(False), source(dense=False), no_appendix):
            self.assertNotEqual(references.reference_region(pg, list(range(9)))[0], {4, 5})
        pg = source()
        pg[8]["unified"].extend(pg[5]["unified"])
        self.assertNotEqual(references.reference_region(pg, list(range(9)))[0], {4, 5})

    def test_joining_a_printed_line_preserves_real_word_breaks(self):
        self.assertEqual(_stitch([("Example Jour", []), ("nal", ["Example Journal", "Example Journal"])]),
                         "Example Journal")
        self.assertEqual(_stitch([("Two", []), ("words", [])]), "Two words")
        self.assertEqual(_stitch([("source ht", []), ("tps://example.org/", []), ("item", [])]),
                         "source https://example.org/item")

    def test_mixed_column_tail_requires_both_printed_ordinals(self):
        prefix = "8. Kim (2016). History of"
        rows = [dict(raw=prefix, num=8, uid="first", page=4), dict(raw="9. Wu (2017).", num=9, page=4)]
        events = [dict(reason="editorial_suffix", action="trim", after=prefix, page=4)]
        lines = [(.11, .78, .46, .85, prefix), (.51, .17, .9, .22, "the book."),
                 (.52, .26, .94, .32, "9. Wu (2017).")]
        found = sections.editorial_columns(rows, events, lambda p: lines)
        self.assertEqual(found[0]["after"], prefix + " the book.")
        self.assertFalse(sections.editorial_columns(rows, events, lambda p: lines[:-1]))
        self.assertFalse(sections.editorial_columns(rows[:1], events, lambda p: lines))

    def test_source_checked_does_not_count_as_a_model_request(self):
        counts = field_review.counts({"references": dict(applied=True, action="source_checked")})
        self.assertEqual((counts["requested"], counts["applied"]), (0, 1))


class ReferenceReviewTests(TestCase):
    def prepared(self, candidate=PARA):
        m = {"references": [dict(page=1, uid="u0_2", raw=candidate),
                            dict(page=1, uid="u0_3", raw=CITE)]}
        text = [["Unrelated body on page", "참고문헌", {"mineru": candidate, "dots": candidate},
                 CITE, "Unrelated footer material"]]
        z = fixture(m, {"REFERENCE": [1]}, text, anchors={0: (1, "u0_2"), 1: (1, "u0_3")})
        blocks = z.request["views"][1]["blocks"]
        blocks[1].update(role="Section-header", box=[.56, .13, .89, .18])
        blocks[2].update(box=[.1, .33, .44, .51])
        blocks[3].update(box=[.57, .27, .92, .51])
        return m, replace(z, packed=True)

    @staticmethod
    def evidence(msg, uid):
        return next(r[0] for b in msg["views"]["1"] if b[0] == uid for r in b[3])

    def test_evidence_catalog_uses_only_visible_blocks_and_seals_read_only_neighbor(self):
        m, z = self.prepared()
        part = heading.select(z, ["REFERENCE"])
        msg = json.loads(part.payload())
        self.assertEqual(review.system_prompt(part.payload(), True), refs.PROMPT)
        self.assertEqual(msg["tasks"]["REFERENCE"]["check"], [0])
        self.assertEqual([v["index"] for v in msg["tasks"]["REFERENCE"]["current"]], [0, 1])
        self.assertEqual({u[0] for u in msg["views"]["1"]}, {"u0_1", "u0_2", "u0_3"})
        target = next(b for b in msg["views"]["1"] if b[0] == "u0_2")
        self.assertEqual(len(target[3]), 1)
        self.assertEqual(set(target[3][0][1].split("+")), {"mineru", "dots"})
        self.assertNotIn(PARA, refs.PROMPT)
        self.assertEqual(len(z.request["views"][1]["blocks"]), 5)

    def test_unrequested_neighbor_cannot_cancel_an_independently_proven_exclusion(self):
        m, z = self.prepared()

        def send(body):
            msg = json.loads(body)
            rows = [dict(index=i, op="exclude", via=[self.evidence(msg, f"u0_{i + 2}")]) for i in (0, 1)]
            return received(body, {"REFERENCE": {"checks": rows}})

        value, ledger = routed(m, z, send)
        self.assertEqual(value["references"], m["references"][1:])
        log = ledger["log"]["REFERENCE"]
        self.assertEqual(log["status"], "partial")
        self.assertEqual(log["checks"][1]["error"], "unrequested_index")
        self.assertEqual(ledger["transport"]["parts"][0]["context"], "reference_items")

    def test_invalid_evidence_or_replayed_ticket_cannot_change_reference(self):
        for mode in ("wrong_uid", "out_of_view", "stale", "double", "value"):
            with self.subTest(mode=mode):
                m, z = self.prepared()

                def send(body):
                    msg = json.loads(body)
                    via = self.evidence(msg, "u0_3" if mode == "wrong_uid" else "u0_2")
                    edit = dict(op="exclude", index=0, via=[9999 if mode == "out_of_view" else via])
                    if mode == "value":
                        edit.update(value="not requested")
                    items = [edit] * (2 if mode == "double" else 1)
                    reply, info = received(body, {"REFERENCE": {"checks": items}})
                    return (reply.replace(msg["ticket"], "old") if mode == "stale" else reply), info

                value, ledger = routed(m, z, send)
                self.assertEqual(value, m)
                self.assertEqual(ledger["log"]["REFERENCE"]["status"], "rejected")

    def test_preserves_the_actual_citation_in_a_mixed_block(self):
        combined = CITE + "\nReceived : 2 March, 2023\nAccepted : 12 May, 2023\n2인익명 심사필"
        for op in ("exclude", "trim"):
            m, z = self.prepared(combined)
            # Use another row here so an accidental duplicate cannot mask the trim.
            m["references"][1]["raw"] = "박형준(2020). 독서문화의 변화. 12(3), 13-32."
            z.bundle.original["REFERENCE"][1] = m["references"][1]["raw"]
            z.request["tasks"]["REFERENCE"]["current"][1]["text"] = m["references"][1]["raw"]
            z.request["views"][1]["blocks"][3]["readings"]["dots"] = m["references"][1]["raw"]
            z = replace(z)

            def send(body):
                ev = self.evidence(json.loads(body), "u0_2")
                return received(body, {"REFERENCE": dict(checks=[dict(index=0, op=op, via=[ev])])})

            value, ledger = routed(m, z, send)
            self.assertEqual(len(value["references"]), 2)
            self.assertEqual(value["references"][0]["raw"], CITE if op == "trim" else combined)

    def test_window_is_contiguous_and_falls_back_if_text_is_uncertain(self):
        lines = [f"Citation {i:03d} with a lengthy title, text ends in {i:03d}." for i in range(75)]
        block = "\n".join(lines)
        cut = refs._window(block, [lines[23], lines[42]], None)
        self.assertIn(cut, block)
        self.assertIn(lines[32], cut)
        self.assertNotIn(lines[0], cut)
        self.assertEqual(refs._window(block, ["Entirely missing reference"], None), block)
        self.assertIn(lines[0], refs._window(block, [], "start"))
        self.assertIn(lines[-1], refs._window(block, [], "end"))

    def test_missing_and_invalid_indices_are_local_to_one_reply(self):
        m, z = self.prepared()
        z.decisions["REFERENCE"]["locators"] = [0, 1]

        def send(body):
            via = self.evidence(json.loads(body), "u0_2")
            checks = [dict(index=0, op="exclude", via=[via]), dict(index=False, op="exclude", via=[via])]
            return received(body, {"REFERENCE": dict(checks=checks)})

        value, ledger = routed(m, z, send)
        self.assertEqual(value["references"], m["references"][1:])
        log = ledger["log"]["REFERENCE"]
        self.assertEqual(log["status"], "partial")
        self.assertEqual({q.get("error") for q in log["checks"]}, {None, "invalid_index", "missing_index"})

    def test_empty_visible_list_keeps_its_own_prompt(self):
        m = {"references": []}
        z = replace(fixture(m, {"REFERENCE": [1]}, [["참고문헌", "supplement"]]), packed=True)

        def send(body):
            prompt = review.system_prompt(body, True)
            self.assertIn(refs.NO_INDEX, prompt)
            self.assertNotIn("ABSTRACT", prompt)
            return received(body, {"REFERENCE": dict(action="defer", reason="无条号", evidence=[proof()])})

        value, ledger = routed(m, z, send)
        self.assertEqual(value, m)
        self.assertEqual(ledger["log"]["REFERENCE"]["status"], "defer")


    def test_only_a_sealed_and_corroborated_suggestion_can_be_accepted(self):
        current = "Park, J. (2014). Teaching in schools and the . Research into language learning, 5, 1-9."
        printed = current.replace("the .", "the community.")
        for extra in ({}, {"value": "Invented"}, {"via": [999]}, {"peer": 1}):
            with self.subTest(extra=extra):
                m = {"references": [dict(page=1, uid="u0_0", raw=current)]}
                votes = dict(mineru=printed, dots=current, paddle=printed)
                z = replace(fixture(m, {"REFERENCE": [1]}, [[votes]]), packed=True)

                def send(body):
                    msg = json.loads(body)
                    suggestion, = msg["tasks"]["REFERENCE"]["options"]
                    self.assertEqual(suggestion["value"], printed)
                    self.assertIn(refs.OPTIONS, review.system_prompt(body, True))
                    edit = dict(index=0, op="accept", **extra)
                    return received(body, {"REFERENCE": dict(checks=[edit])})

                result, ledger = routed(m, z, send)
                self.assertEqual(result["references"][0]["raw"], current if extra else printed)
                log = ledger["log"]["REFERENCE"]
                self.assertEqual(log["status"], "rejected" if extra else "repaired")

    def test_boundary_task_excludes_competing_suggestions(self):
        current = "Park, J. (2014). Teaching in schools and the . Research into language learning, 5, 1-9."
        printed = current.replace("the .", "the community.")
        rows = [dict(page=1, uid=f"u0_{i}", raw=r) for i, r in enumerate((STAMP, current))]
        votes = dict(mineru=printed, dots=current, paddle=printed)
        z = fixture({"references": rows}, {"REFERENCE": [1]}, [[STAMP, votes]], risks={0: "editorial_dates"})
        sub = heading.select(replace(z, packed=True), ["REFERENCE"])
        self.assertEqual(sub.request["tasks"]["REFERENCE"]["check"], [0])
        self.assertNotIn("options", sub.request["tasks"]["REFERENCE"])
        self.assertNotIn(refs.OPTIONS, review.system_prompt(sub.payload(), True))

    def test_peer_cannot_be_an_entire_column(self):
        edit = dict(index=0, peer=1, cause="fragment", evidence=[proof()])
        other = "Kim, S. (2020). Separate bibliography entry. Academic Press."
        portion = CITE[:30]
        for retained in (CITE, CITE + " " + other, CITE + "x" * 810):
            with self.subTest(retained=retained[:80]):
                originals = [portion, retained, other]
                rows = {j: dict(page=1, uid="u0_0", text=text) for j, text in enumerate(originals)}
                if retained == CITE:
                    validate_drop(edit, rows, {}, originals)
                else:
                    with self.assertRaisesRegex(ValueError, "merged_peer"):
                        validate_drop(edit, rows, {}, originals)

    def test_letter_suggestion_preserves_format_and_protects_dates_and_urls(self):
        bad = CITE.replace("길", "칠")
        self.assertEqual(options._replacement(bad, CITE.replace(" ", "")), CITE)
        self.assertIsNone(options._replacement(CITE, CITE.replace("2021", "2022")))
        self.assertIsNone(options._replacement(CITE + " https://example.org/길", CITE + " https://example.org/칠"))
        self.assertIsNone(options._replacement(CITE, CITE + "Second independent reference."))


class ReferenceMarginsTests(TestCase):
    @staticmethod
    def page(text, y=91):
        def get_text(kind, **kw):
            if kind == "dict":
                return {"blocks": []}
            return [(3, y, 61, y + 3, text, 0, 0)] if kind == "blocks" else text
        return SimpleNamespace(rect=SimpleNamespace(width=100, height=100), rotation=0, get_text=get_text)

    def test_printed_folio_needs_another_margin_and_the_correct_page_step(self):
        label = "한국문학연구 제3권 제2호 (2024년 3월)"
        row = dict(page=1, uid="u0_1", raw=label + " 41")
        one = self.page(row["raw"])
        two = self.page("42 " + label)
        found, = margins.changes([row], None, [one, two])
        self.assertEqual((found["reason"], found["peer_page"], found["peer_folio"]), ("running_folio", 2, 42))
        for pdf in ([one], [one, self.page(label + " 44")], [one, self.page(label + " 42", 53)],
                    [one, self.page("42 " + label.replace("3월", "2월"))]):
            self.assertFalse(list(margins.changes([row], None, pdf)))
        self.assertFalse(list(margins.changes([dict(row, style="footnote")], None, [one, two])))

    def test_repeated_tail_requires_every_letter_and_multiple_independent_rows(self):
        head = "Kim, Y. (2023). Collection of works. Literary Press."
        other = [f"Han, J. (200{i}). Article {i}. " + "A long title " * 15 for i in range(3)]
        def row(value):
            return dict(page=1, uid="u0_1", raw=value)
        giant = " ".join([head] + other)
        rows = [row(giant)] + list(map(row, other))
        pdf = [self.page(giant)]
        views = [dict(ch=ch, text=head + "\n" + "\n".join(other)) for ch in ("dots", "paddle")]
        def page(p):
            return dict(unified=[dict(uid="u0_1", readings=views)])
        found, = margins.changes(rows, page, pdf)
        self.assertEqual((found["after"], found["through"]), (head, 3))
        self.assertFalse(list(margins.changes(rows[:-1], page, pdf)))
        self.assertFalse(list(margins.changes([row(giant + " missing words.")] + rows[1:], page, pdf)))
        self.assertFalse(list(margins.changes(rows, page, [self.page("other")])))
        views.pop()
        self.assertFalse(list(margins.changes(rows, page, pdf)))


class ReferenceNumberTests(TestCase):
    def test_ai_cannot_erase_a_numbered_continuation_by_citing_only_the_prefix(self):
        prefix = "12. Cho, H. (2022). Educational research in"
        entry = prefix + " two cities. Regional Review, 34(1): 63-74."
        base = dict(page=1, uid="u0_0", index=0, text=entry)
        edit = dict(index=0, op="set", evidence=[proof()], value=prefix)
        ix = {(1, "u0_0"): dict(role="Text", box=[.1, .1, .8, .2], readings={"dots": prefix})}
        with self.assertRaisesRegex(ValueError, "unproven_numbered_cut"):
            book_edit(edit, ix, [1], {0: base}, [entry], {}, {})

    @staticmethod
    def grid():
        left = [(.81, .10, "7. Park (2019). An introduction to")]
        right = [(.12, .57, "public parks. Seoul Press."), (.14, .54, "8. Lee (2020). Maps.")]
        return [left, right]

    def test_column_continuation_requires_a_printed_head_indent_and_next_number(self):
        grid = self.grid()
        prefix = grid[0][0][2]
        self.assertEqual(numbers._continuation(prefix, 7, grid, grid, False), "public parks. Seoul Press.")
        self.assertFalse(numbers._continuation(prefix + " more", 7, grid, grid, False))
        self.assertFalse(numbers._continuation(prefix, 7, grid, grid, True))
        for change in ((.14, .54, "9. Yang"), (.14, .57, "8. Lee")):
            altered = self.grid()
            altered[1][1] = change
            self.assertFalse(numbers._continuation(prefix, 7, altered, altered, False))

    @staticmethod
    def witnesses(lines):
        return dict(unified=[dict(uid="u0_1", readings=[dict(ch=ch, text=line)
                                                        for ch, line in zip(("dots", "paddle", "mineru"), lines)])])

    def test_cross_page_reading_needs_consensus_and_keeps_korean_spacing(self):
        native = "북대학교대학원박사학위논문."
        spaced = "북대학교 대학원 박사학위논문."
        self.assertFalse(numbers._witness(native, self.witnesses([spaced])))
        witness = numbers._witness(native, self.witnesses([spaced, native]))
        self.assertEqual(numbers._text("경", native, witness[1]), "경" + spaced)
        self.assertEqual(numbers._text("정책 및", "도시계획.", "도시 계획."), "정책 및 도시 계획.")
        self.assertFalse(numbers._stitched("https://example.org/page", "Title of a work."))

    def test_splitting_two_consecutive_numbers_needs_two_ocr_sources(self):
        first = "18. 김해주(2010) 우리 도시의 형성과 변천. 서울."
        second = "19. 박지원(2014) 도시의 건축과 역사. 대전."
        raw = first + "\n" + second.replace(" ", "")
        row = dict(num=18, page=1, uid="u0_1", raw=raw)
        view = self.witnesses([raw, first + "\n" + second])
        a, b = numbers._split(row, 18, key(raw), view)
        self.assertEqual((a, b["num"], b["raw"]), (first, 19, second))
        self.assertFalse(numbers._split(row, 18, key(first), view))
        self.assertFalse(numbers._split(row, 18, key(raw), self.witnesses([raw])))

    def test_repeated_continuation_needs_independent_evidence_and_a_retained_peer(self):
        tail = "Urban Science 21(4), 113-128."
        head = "4. Choi (2014). A history of university gardens."
        nxt = "5. Han (2023). Seoul horticulture. Korea Press."
        rows = [dict(page=1, uid="u0_4", num=4, raw=head + " " + tail),
                dict(page=2, uid="u1_0", num=5, raw=nxt),
                dict(page=2, uid="u0_1", num=None, raw=tail)]
        pdf = [ReferenceMarginsTests.page(head), ReferenceMarginsTests.page(tail + "\n" + nxt)]
        view = self.witnesses([tail + "\n" + nxt, tail])
        edits = numbers.changes(rows, lambda _: view, pdf)
        self.assertEqual([(e["index"], e["peer"]) for e in edits], [(2, 0)])
        self.assertFalse(numbers.changes(rows[:-1], lambda _: view, pdf))
        self.assertFalse(numbers.changes([dict(rows[0], raw=head)] + rows[1:], lambda _: view, pdf))
        pdf[1] = ReferenceMarginsTests.page(tail + "\n" + nxt + "\n" + tail)
        self.assertFalse(numbers.changes(rows, lambda _: view, pdf))


    def test_reassigns_a_cycle_only_if_all_displaced_endings_survive(self):
        heads = ["9. Park (2010). History of", "20. Han (2012). Essays about",
                 "32. Kim (2016). Notes from"]
        tails = ["ecology. Journal of Science, 12-18.", "law. Seoul University Press.",
                 "a village. Seoul Editions."]
        footer = "Journal of Social Studies Vol.11, No.1 (April 2025) 177"
        rows = []
        views = {1: [], 2: [], 3: []}
        grid = {1: [[], []], 2: [[], []], 3: [[], []]}
        for i, n in enumerate((9, 20, 32)):
            p, q = [(1, 2), (2, 2), (2, 3)][i]
            prefix, suffix = heads[i], tails[i]
            head_uid, tail_uid = f"head{i}", f"tail{i}"
            current = prefix + ("\n" + footer if i == 2 else "") + " " + tails[(i + 1) % 3]
            row = dict(page=p, uid=head_uid, raw=current, num=n)
            following = f"{n+1}. Lee (2018). Studies in literature."
            rows.extend([row, dict(page=q, uid=tail_uid, raw=following, num=n+1)])
            grid[p][int(p != q)].append((.81, .1, prefix))
            grid[q][int(p == q)].extend([(.13, .14, suffix), (.17, .10, following)])
            for pg, uid, text in [(p, head_uid, prefix), (q, tail_uid, suffix + "\n" + following)]:
                votes = [dict(ch=ch, text=text) for ch in ("dots", "mineru")]
                views[pg].append(dict(uid=uid, readings=votes))

        def proposals():
            updates = {}
            def event(i, action, reason, **more):
                return dict(index=i, action=action, reason=reason, **more)
            numbers._proven_runs(rows, updates, lambda p: dict(unified=views[p]),
                                 [None] * 3, grid.get, {2: {key(footer)}}, event)
            return updates

        actual = proposals()
        self.assertEqual(set(actual), {0, 2, 4})
        for i, index in enumerate((0, 2, 4)):
            self.assertEqual(actual[index]["after"], heads[i] + " " + tails[i])
        for blocks in views.values():
            for item in blocks:
                with self.subTest(insufficient=item["uid"]):
                    votes = item["readings"]
                    witness = votes.pop()
                    self.assertFalse(proposals())
                    votes.append(witness)

    def test_printed_line_break_does_not_split_url_or_create_a_new_parameter(self):
        lead = "2020. Resource, https://example.org/page."
        tail = "jsp?id=13"
        correct = lead + tail
        witness = numbers._witness(lead + " " + tail, self.witnesses([lead + "\n" + tail, correct]))
        self.assertEqual(witness[1], correct)
        self.assertFalse(numbers._witness(lead + " " + tail, self.witnesses([correct, lead + "jsp?id=23"])))

    def test_duplicated_phrase_must_already_be_in_the_full_entry(self):
        original = "beforethestartandafterthemiddleofabook"
        self.assertTrue(numbers._duplicated_span(original[:14] + original[-12:] + original[14:], original))
        self.assertFalse(numbers._duplicated_span(original[:14] + "differentwords" + original[14:], original))


    def test_book_ending_in_a_year_can_still_be_separated_from_a_proven_biography(self):
        keep = "[7] Park, H. Field surveys and their uses, Academic Press, 2021"
        bio = " 2022년 2월 : 도서대학교 교육학과 (교육학사)\n2023년 3월~현재 : 동해대학교 과학과(이학석사)"
        row = dict(page=1, uid="u0_0", index=0, text=keep + bio)
        edit = dict(index=0, op="set", evidence=[proof()], value=keep)
        ix = {(1, "u0_0"): dict(role="Text", box=[.1, .1, .8, .2], readings={"dots": keep + bio})}
        self.assertEqual(book_edit(edit, ix, [1], {0: row}, [keep + bio], {}, {}), [keep])
        with self.assertRaisesRegex(ValueError, "unproven_numbered_cut"):
            book_edit(dict(edit, value=keep[:-6]), ix, [1], {0: row}, [keep + bio], {}, {})


    def test_number_search_can_look_across_an_intervening_fragment_without_modifying_it(self):
        rows = [dict(num=19, raw="[19] Park, J. Title."), dict(num=None, raw="Fragment from another column."),
                dict(num=20, raw="[20] Li, K. A second title.")]
        self.assertFalse(list(numbers._pairs(rows)))
        pair, = numbers._pairs(rows, bridge=True)
        self.assertEqual(pair[:4], (0, 19, 2, 20))
        self.assertEqual(rows[1]["raw"], "Fragment from another column.")
        self.assertFalse(list(numbers._pairs(rows + [dict(rows[-1])], bridge=True)))


    def test_a_year_only_degree_needs_print_and_two_readings_on_the_next_page(self):
        start = "[4] A. Park, Learning in schools. Education Research,"
        tail = "Vol. 22, pp. 12-21, 2020."
        degree = "ㆍ2004년 : 한빛대학교 정보통계학과(이학학사)"
        following = "[5] Kim, S. (2006). Literature."
        rows = [dict(page=1, uid="a", num=4, raw=start + " " + degree),
                dict(page=1, uid="b", num=5, raw=following),
                dict(page=1, uid="b", num=None, raw=tail)]
        views = {1: dict(unified=[]), 2: dict(unified=[])}
        for p, label, text in [(1, "a", start), (1, "b", tail + "\n" + following), (2, "d", degree)]:
            views[p]["unified"].append(dict(uid=label, readings=[dict(ch=ch, text=text) for ch in ("dots", "mineru")]))
        pdf = [ReferenceMarginsTests.page(start), ReferenceMarginsTests.page(degree)]
        grid = [[(.80, .13, start)], [(.13, .61, tail), (.16, .54, following)]]

        def check():
            out = {}
            def event(i, op, reason, **data):
                return dict(index=i, action=op, reason=reason, **data)
            numbers._proven_runs(rows, out, views.get, pdf, lambda _: grid, {}, event)
            return out

        self.assertEqual(check()[0]["after"], start + " " + tail)
        pdf[1] = ReferenceMarginsTests.page("Unrelated text")
        self.assertFalse(check())
        pdf[1] = ReferenceMarginsTests.page(degree)
        views[2]["unified"][0]["readings"].pop()
        self.assertFalse(check())


class ReferenceProfileTests(TestCase):
    entry = "[1] Park, Measuring population changes. City Review, 2018."
    degree = "ㆍ2003년 : 새봄대학교 건강정보학과 (이학사)"
    marker = "저 자 소 개\n박 하나(Hana Park)\n"
    interest = "\n<관심분야> 지역 통계"

    @staticmethod
    def row(text, number=None, block="x", p=1):
        return dict(page=p, raw=text, uid=block, num=number, style="bracketed")

    @staticmethod
    def run_edits(rows, pages, channels=("dots", "paddle"), ocr=None):
        from localblocks import reference_profiles
        def view(p):
            readings = (ocr or pages)[p-1].splitlines()
            return dict(unified=[dict(uid=str(j), readings=[dict(ch=c, text=line) for c in channels])
                                 for j, line in enumerate(readings)])
        return reference_profiles.changes(rows, view, [ReferenceMarginsTests.page(t) for t in pages])

    def test_dated_degree_on_author_page_needs_two_ocr_channels_and_a_print_boundary(self):
        rows = [self.row(self.entry, 1), self.row(self.degree, p=2)]
        profile = self.marker + self.degree + self.interest
        edit, = self.run_edits(rows, [self.entry, profile])
        self.assertEqual((edit["reason"], edit["index"], edit["profile_page"]), ("profile_row", 1, 2))
        self.assertFalse(self.run_edits(rows, [self.entry, profile], ("dots", "dots")))
        self.assertFalse(self.run_edits(rows, [self.entry, self.degree + self.interest]))
        self.assertFalse(self.run_edits(rows, [self.entry, self.marker + self.degree]))
        self.assertFalse(self.run_edits(rows, [self.entry, profile], ocr=[self.entry, self.marker + self.degree]))
        self.assertFalse(self.run_edits(rows, [self.entry, profile.replace("2003", "2001")]))
        self.assertFalse(self.run_edits(rows, [self.entry, self.degree + "\n" + profile]))

    def test_dissertation_and_footnote_in_same_issue_survive_profile_filter(self):
        for text in ("2024년 한빛대학교 대학원 박사학위논문", "2024년 한빛대학교 https://college.example",
                     "2024년 한빛대학교 연구소 학술대회", "2024년 한빛대학교 「교수법」"):
            with self.subTest(text=text):
                rows = [self.row(self.entry, 1), self.row(text)]
                self.assertFalse(self.run_edits(rows, [self.entry + "\n" + self.marker + text + self.interest]))
        rows = [self.row(self.entry, 1), dict(self.row(self.degree), style="footnote")]
        self.assertFalse(self.run_edits(rows, [self.entry + "\n" + self.marker + self.degree + self.interest]))

    def test_attached_name_preserves_url_and_exact_numbered_prefix(self):
        head = "[1] Source, https://school.example/a-year-"
        name = "박 하나(Hana Park)"
        printed = head + "\n" + name + " [정회원]\n" + self.degree + self.interest
        edit, = self.run_edits([self.row(head + " " + name, 1)], [printed])
        self.assertEqual((edit["action"], edit["after"]), ("trim", head))
        self.assertFalse(self.run_edits([self.row(head, 1)], [printed]))
        self.assertFalse(self.run_edits([self.row(head + " " + name + "\nUnknown words.", 1)], [printed]))

    def test_restore_full_continuation_before_removing_duplicate(self):
        head = "[1] Choi, H. A study of local"
        tail = "development in two provinces. Regional Studies 3, 2021."
        printed = head + "\n" + tail + "\n" + self.marker + self.degree + self.interest
        rows = [self.row(head + " " + self.degree, 1, "0"), self.row(tail, block="1")]
        keep, drop = self.run_edits(rows, [printed])
        self.assertEqual(keep["after"], head + " " + tail)
        self.assertEqual((drop["reason"], drop["peer"]), ("profile_continuation", 0))
        self.assertFalse(self.run_edits(rows, [printed], ocr=[printed.replace(tail, "Other reading")]))
        other, = self.run_edits([rows[0], dict(rows[1], uid="3")], [printed])
        self.assertEqual(other["action"], "replace")

    def test_number_order_requires_complete_agreement_with_printed_sequence(self):
        second = "[2] Lim. Analysis, 2021."
        rows = [self.row(second, 2, "b"), self.row(self.entry, 1, "a"), self.row(self.degree)]
        printed = self.entry + "\n" + second + "\n" + self.marker + self.degree + self.interest
        edit, = self.run_edits(rows, [printed])
        self.assertEqual(edit["printed_order"], [1, 2])
        meta, audit = dict(references=rows), dict(references=[dict(uid=v["uid"]) for v in rows])
        sections._apply_changes(meta, audit, [edit])
        for d in (meta, audit):
            self.assertEqual([q["uid"] for q in d["references"]], ["a", "b"])
        self.assertFalse(self.run_edits(meta["references"], [printed]))
        for bad in (printed.replace("[2]", "[3]"), printed.replace("[2]", "[1]")):
            self.assertNotIn("printed_order", self.run_edits(rows, [bad])[0])


    def test_wrapped_url_needs_a_native_break_and_two_whole_ocr_urls(self):
        head = "[1] Field guide, https://library.example/catalog/inde x.html"
        clean = head.replace("inde x", "index")
        name = "박 하나(Hana Park)"
        row = self.row(head + "\n" + name, 1)
        suffix = "\n" + name + " [정회원]\n" + self.degree + self.interest
        printed = head.replace("inde x", "inde\nx") + suffix
        found, = self.run_edits([row], [printed], ocr=[clean + suffix])
        self.assertEqual((found["after"], found["url_voices"]), (clean, ["dots", "paddle"]))
        self.assertEqual(self.run_edits([row], [printed], ocr=[head + suffix])[0]["after"], head)
        self.assertEqual(self.run_edits([row], [head + suffix], ocr=[clean + suffix])[0]["after"], head)



class ReferenceBracketTests(TestCase):
    first = "[1] Li, H., First report. Science Review, 2020."
    second = "[2] Park, K., Second report. Science Review, 2021."
    third = "[3] Han, G., Third report. Science Review, 2022."
    fourth = "[4] Lee, S., Fourth report. Science Review, 2023."
    fifth = "[5] Sun, H., Fifth report. Science Review, 2024."
    heading = "참고문헌\n"
    row = staticmethod(ReferenceProfileTests.row)

    def setUp(self):
        self.rows = [self.row(self.first, 1), self.row(self.third, 3), self.row(self.fourth, 4)]
        self.text = self.heading + "\n".join((self.first, self.second, self.third, self.fourth))

    @staticmethod
    def check(rows, pages, readings=None, channels=("dots", "mineru")):
        from localblocks import reference_brackets
        def view(p):
            return dict(unified=[dict(uid=("x" if p == 1 else "y"), type="Text", box=[1, 2, 3, 4],
                                      readings=[dict(ch=c, text=readings[c][p-1] if readings else pages[p-1])
                                                for c in channels])])
        return reference_brackets.changes(rows, view, [ReferenceMarginsTests.page(t) for t in pages])

    def test_restore_numbered_work_in_place_and_keep_audit_anchors(self):
        event, = self.check(self.rows, [self.text])
        self.assertEqual(event["insert"][0]["raw"], self.second)
        self.assertEqual(event["witnesses"][0]["voices"], ["dots", "mineru"])
        meta = dict(references=self.rows)
        audit = dict(references=[dict(uid=q["uid"], num=q["num"]) for q in self.rows])
        sections._apply_changes(meta, audit, [event])
        self.assertIs(meta["references"][0], self.rows[0])
        for doc in (meta, audit):
            self.assertEqual([q["num"] for q in doc["references"]], [1, 2, 3, 4])
            self.assertEqual(doc["references"][1]["uid"], "x")
        self.assertFalse(self.check(meta["references"], [self.text]))

    def test_require_unique_sequence_and_bibliography_heading(self):
        for bad in (self.text.replace(self.second, ""), self.text + "\n" + self.second,
                    self.text.replace(self.heading, ""), self.text.replace(self.heading, "부록\n" + self.heading)):
            with self.subTest(bad=bad):
                self.assertFalse(self.check(self.rows, [bad]))
        self.assertFalse(self.check(self.rows + [self.rows[1]], [self.text]))
        self.assertFalse(self.check(self.rows[:2], [self.text]))

    def test_reading_consensus_needs_distinct_channels_and_agreement_on_digits(self):
        for channels in (("dots",), ("dots", "dots")):
            self.assertFalse(self.check(self.rows, [self.text], channels=channels))
        sources = dict(dots=[self.text], mineru=[self.text.replace("2021", "2011")])
        self.assertFalse(self.check(self.rows, [self.text], readings=sources))
        body = self.second.replace("Second", "Second interdisciplinary comparative investigation")
        text = self.text.replace(self.second, body)
        altered = text.replace("2021", "2031")
        self.assertFalse(self.check(self.rows, [text], readings=dict(dots=[text], mineru=[altered])))

    def test_prepend_and_intermediate_gap_share_an_anchor(self):
        rows = [self.row(self.second, 2), self.row(self.fourth, 4), self.row(self.fifth, 5)]
        edits = self.check(rows, [self.text + "\n" + self.fifth])
        self.assertEqual(len(edits), 1)
        meta, audit = dict(references=rows), {}
        sections._apply_changes(meta, audit, edits)
        for m in (meta, audit):
            self.assertEqual([q["num"] for q in m["references"]], [1, 2, 3, 4, 5])
        self.assertIs(meta["references"][1], rows[0])

    def test_distinct_ordinals_allow_identical_works(self):
        repeated = self.first.replace("[1]", "[2]")
        text = self.text.replace(self.second, repeated)
        event, = self.check(self.rows, [text])
        self.assertEqual(event["insert"][0]["raw"], repeated)
        self.assertFalse(self.check(self.rows, [text.replace(self.first, "[1] Different book, 2019.")]))

    def test_page_turn_keeps_the_url_and_its_query_only_once(self):
        start = "[2] Technology Assistant"
        tail = "Jobs, https://example.org/q-teaching?id=33 (visited 2. 19. 2023)."
        left = self.heading + self.first + "\n" + start
        right = "- 54 -\n" + tail + "\n" + self.third + "\n" + self.fourth
        rows = [self.rows[0], dict(self.rows[1], page=2, uid="y"), dict(self.rows[2], page=2, uid="y")]
        source = [left + " Jobs,", right.split("\n", 1)[1]]
        event, = self.check(rows, [left, right], dict(dots=source, mineru=source))
        self.assertEqual(event["insert"][0]["raw"], start + " " + tail)
        self.assertEqual(event["witnesses"][0]["continuation_uid"], "y")
        self.assertEqual(event["witnesses"][0]["pages"], [1, 2])
        bad = [source[0], source[1].replace("?id=", "/id/")]
        self.assertFalse(self.check(rows, [left, right], dict(dots=bad, mineru=bad)))
