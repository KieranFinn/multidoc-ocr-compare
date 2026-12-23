"""Korean abstract regressions using artificial OCR passages and PDF rows."""
import json
import unittest
from dataclasses import replace

from localblocks.fieldgate import heading, policy, review
from localblocks.fieldgate import korean_extract as reader
from localblocks.fieldgate import korean_window as window
from localblocks.fieldgate import korean_printed as printed
from localblocks.fieldgate.abstract_extract import Segment
from localblocks.fieldgate.apply import index_block, key
from localblocks.fieldgate.publish import publish, restore_base
from tests.test_fieldgate import fixture

F = window.FIELD
START = "이 연구는 지역 기록관을 이용하는 학생들이 자신의 지역에서 발견한 역사를 어떻게 해석하는지 탐구하였다."
MID = "우리는 처음 두 달 동안 학생들이 도서관 자료의 출처와 작성자의 입장을 어떤 방법으로 확인하는지 관찰하였다."
MID2 = "이어서 연구진은 교사와 학생의 동의를 얻은 뒤 토론 과정에서 새롭게 제시하는 질문을 기록하였다."
END = "그 결과 두 집단의 학생들이 서로 다른 시각에서 자료의 의미를 해석하고 새로운 질문을 만들었다는 점을 확인하였다."
TERMS = "주제어: 교육, 자료, 관찰"
OLD = START + "\n" + END
FULL = "\n".join([START, MID, MID2, END])


def table(*texts):
    return "<table>" + "".join("<tr><td>" + t + "</td></tr>" for t in texts) + "</table>"


def mixed():
    return dict(mineru="국문요약 " + OLD + "\n" + TERMS,
                dots="**국문요약** " + "\n".join([START, MID + " " + MID2, END, TERMS]),
                paddle=table("국문요약", START, MID, MID2, END, "주제어", "교육, 자료, 관찰"))


def prepare(rows, old=OLD, doc=None, extras=()):
    meta = dict(abstract=dict(value=old, page=1), title=dict(value="토론과 기록", page=1))
    flags = {f: [1] for f in extras}
    flags[F] = list(range(1, len(rows) + 1))
    item = fixture(meta, flags, rows)
    item.decisions[F].update(summary_pages=flags[F], eligible=True, score=.2)
    return meta, replace(item, printed=doc, packed=True)


def run_review(item, *choices, stale=False):
    sent = []

    def send(payload):
        q = json.loads(payload)
        choice = choices[len(sent)]
        sent.append(q)
        field = next(iter(q["tasks"]))
        answer = choice if isinstance(choice, dict) else dict(action="extract", parts=choice, reason="段落连续")
        return json.dumps(dict(ticket="stale" if stale else q["ticket"], answers={field: answer})), dict(status="received")

    result = item.dispatch(True, send)
    return sent, result


def handles(item):
    task = heading.select(item, [F])
    data, _ = reader.catalog(index_block(task.request["views"]), task.request["tasks"][F]["pages"])
    return {e.text: i for i, e in data.items()}


def page(readings, lines=()):
    blocks = [dict(uid=f"u0_{j}", kind="Text", box=[5, j * 12 + 5, 95, j * 12 + 12],
                   votes=list(r.items()) if isinstance(r, dict) else [("dots", r)]) for j, r in enumerate(readings)]
    return dict(width=100, height=150, page=1, blocks=blocks,
                rows=[dict(text=s, box=[12, i * 12 + 20, 90, i * 12 + 27]) for i, s in enumerate(lines)])


def document(readings, lines=()):
    return dict(pages={"1": page(readings, lines)}, count=1, source="text")


class KoreanReview(unittest.TestCase):
    def test_middle_gap_nomination_uses_original_score(self):
        meta, item = prepare([[mixed()]])
        row = item.decisions[F]
        row.update(send=False, pages=[])
        row.pop("summary_pages")
        window.nominate(meta, document([mixed()]), {}, item.bundle, item.decisions, {1}, 6, policy.DEFAULT)
        self.assertTrue(row["send"])
        self.assertEqual(row["review_reason"], "korean_abstract_gap")
        self.assertEqual(row["score"], .2)

    def test_not_one_vote_or_body_after_keyword(self):
        meta, _ = prepare([[mixed()]])
        single = mixed()
        single.pop("paddle")
        self.assertFalse(window.find(meta, document([single]), {}, [1]).reason)
        other = "국문초록\n" + OLD + "\n" + TERMS + "\n" + MID
        self.assertFalse(window.find(meta, document([dict(dots=other, mineru=other)]), {}, [1]).reason)

    def test_missing_middle_rechecks_once_and_recovers_rows(self):
        meta, item = prepare([[mixed()]])
        h = handles(item)
        old = [h[START], h[END]]
        full = [h[START], h[MID + " " + MID2], h[END]]
        sent, decision = run_review(item, old, full)
        self.assertEqual(len(sent), 2)
        self.assertNotIn("current", sent[0]["tasks"][F])
        self.assertIn("原始段序", json.dumps(sent[0]["views"], ensure_ascii=False))
        self.assertNotEqual(sent[0]["ticket"], sent[1]["ticket"])
        self.assertIn(h[MID], sent[1]["tasks"][F]["check"]["look"])
        self.assertEqual(review.system_prompt(json.dumps(sent[1]), True), reader.FOLLOWUP)
        new, ledger = publish(meta, item, decision)
        self.assertEqual(new["abstract"]["value"], FULL)
        self.assertEqual(ledger["changed"], [F])
        self.assertEqual(restore_base(new, ledger), meta)

    def test_two_bad_choices_cannot_publish_partial_body(self):
        meta, item = prepare([[mixed()]])
        h = handles(item)
        bad = [h[START], h[END]]
        sent, decision = run_review(item, bad, bad)
        self.assertEqual(len(sent), 2)
        self.assertEqual(decision[1][F]["error"], "unselected_prose")
        self.assertEqual(publish(meta, item, decision)[0], meta)

    def test_bilingual_requests_are_separate(self):
        _, item = prepare([[mixed()]], extras=["ABSTRACT_EN"])
        item.decisions["ABSTRACT_EN"]["summary_pages"] = [1]
        defer = dict(action="defer", parts=[], reason="没有适用证据")
        sent, _ = run_review(item, defer, defer)
        self.assertEqual([list(r["tasks"]) for r in sent], [["ABSTRACT_EN"], [F]])
        self.assertNotEqual(sent[0]["ticket"], sent[1]["ticket"])

    def test_unknown_handle_or_edited_answer_fails(self):
        _, item = prepare([[mixed()]])
        for bad in [[True], [999], dict(action="extract", parts=[1], reason="x", value=FULL)]:
            _, decision = run_review(item, bad)
            self.assertEqual(decision[1][F]["status"], "rejected")
            self.assertEqual(decision[0][F], OLD)

    def test_correct_hanja_has_a_second_witness(self):
        t = "연구에서 사용된 고문서에서 당시 학자들이 참가했던 지역기관(地域기關) 모임의 기록과 그 의미를 찾아보았다."
        _, item = prepare([[START, dict(mineru=t, dots=t.replace("地域기關", "地域機關")), END]])
        _, output = run_review(item, [1, 2, 4])
        self.assertIn("地域機關", output[0][F])
        self.assertEqual(output[1][F]["hanja_witnesses"][0]["witness"]["channel"], "dots")

    def test_clashing_hanja_readings_never_create_an_alternative(self):
        t = "연구에서 사용된 고문서에서 당시 학자들이 참가했던 지역기관(地域기關) 모임의 기록과 그 의미를 찾아보았다."
        _, item = prepare([[START, dict(mineru=t, dots=t.replace("기關", "機關"), paddle=t.replace("기關", "記關")), END]])
        _, output = run_review(item, [1, 2, 5])
        self.assertIn("地域기關", output[0][F])

    def test_cross_page_order(self):
        _, item = prepare([[START, MID], [MID2, END]])
        sent, decision = run_review(item, [3, 1, 2, 4], [1, 2, 3, 4])
        self.assertEqual(len(sent), 2)
        self.assertEqual(decision[0][F], FULL)

    def test_printed_order_excludes_foreign_paragraph(self):
        intruder = "첫째 학생들은 자신의 견해를 미리 정리하고 앞으로 발표할 자료를 도서관에서 찾아보았다."
        texts = [START, MID, intruder, MID2, END]
        doc = document(texts, ["국문초록", START, MID, MID2, END, TERMS, intruder])
        _, item = prepare([texts], doc=doc)
        _, decision = run_review(item, [1, 2, 3, 4, 5])
        self.assertEqual(decision[0][F], FULL)
        self.assertTrue(decision[1][F]["realigned"])

    def test_never_reconstruct_from_unselected_stale_or_deferred(self):
        texts = [START, MID, MID2, END]
        doc = document(texts, ["국문요약", *texts, TERMS])
        _, item = prepare([texts], doc=doc)
        for choice, stale in ((dict(action="defer", parts=[], reason="缺证"), False), ([1, 4], True), ([999], False)):
            _, decision = run_review(item, choice, stale=stale)
            self.assertEqual(decision[0][F], OLD)

    def test_printed_layer_cannot_contribute_new_text(self):
        texts = [START, MID, END]
        doc = document(texts, ["국문요약", *FULL.splitlines(), TERMS])
        _, item = prepare([texts], doc=doc)
        _, decision = run_review(item, [1, 2, 3])
        self.assertNotIn(MID2, decision[0][F])

    def test_no_replacement_when_full_original_matches_print(self):
        readings = [START, MID2, END, MID]
        doc = document(readings, ["국문요약", START, MID, END, TERMS, MID2])
        old = "\n".join([START, MID, END])
        _, item = prepare([readings], old=old, doc=doc)
        _, decision = run_review(item, [1, 4, 2, 3])
        self.assertEqual(decision[0][F], old)
        self.assertEqual(decision[1][F]["status"], "keep")

    def test_two_columns_closed_by_english_label(self):
        rows = [(8, 82, "초록"), (11, 88, START), (11, 101, MID), (56, 53, MID2), (56, 62, END),
                (54, 71, "Abstract"), (54, 84, "Another section.")]
        raw = dict(width=100, height=120, rows=[
            dict(text=t, box=[x, y, x + 30, y + 4]) for x, y, t in rows])
        self.assertEqual(printed.columns(raw), key(FULL))

    def test_empty_or_ambiguous_printed_boundaries(self):
        self.assertFalse(printed.boundary(document([], [START, MID, END]), [1]))
        self.assertFalse(printed.boundary(document([], ["초록", START, "초록", MID, END, TERMS]), [1]))

    def test_english_heading_needs_korean_prose_before_the_terms(self):
        old = "The study compares different methods of teaching students about history. " * 4
        # The only Korean prose is below the keywords, not part of the abstract.
        for boundary in ("Keywords: Education", TERMS):
            texts = ["Abstract", old, boundary, FULL]
            meta, _ = prepare([texts], old=old)
            self.assertFalse(window.find(meta, document(texts), {}, [1]).reason)
        texts = ["Abstract", START, MID, END, "Key words : History"]
        meta, item = prepare([texts], old=old)
        self.assertEqual(window.find(meta, document(texts), {}, [1]).reason, "korean_abstract_role")
        h = handles(item)
        _, result = run_review(item, [h[START], h[MID], h[END]])
        self.assertEqual(key(result[0][F]), key(START + MID + END))

    def test_foreign_only_abstract_cannot_authorize_korean_body_after_it(self):
        old = ("This study investigates how students compare historical records in archives. " * 4).strip()
        _, item = prepare([["Abstract", old, "Keywords: Education", START, MID, END]], old=old)
        h = handles(item)
        _, decision = run_review(item, [h[START], h[MID], h[END]])
        self.assertEqual(decision[1][F]["error"], "no_summary_label")
        self.assertEqual(decision[0][F], old)

    def test_measurements_and_dates_do_not_create_contact_or_contents_flags(self):
        self.assertFalse(window.wrong_role(START + " 10.26 사건 12.12 군사 5.18 민주 @AP0.5 80.0% " + END))
        self.assertTrue(window.wrong_role(START + " author@local.example.org " + END))
        self.assertTrue(window.wrong_role(START + " 3.1. 학생 3.2. 교사 3.3.1 결과 " + END))

    def test_only_a_separated_footnote_is_removed_between_pages(self):
        disclaimer = "이 논문은 자료의 수집을 위해 교육부의 지원을 받았다."
        for last, include in ((disclaimer, False), (START, True)):
            one = page([], ["국문초록", START, MID, last])
            one["rows"][-1]["box"] = [8, 123, 90, 130]
            two = page([], [MID2, END, TERMS])
            two["page"] = 2
            actual = printed.boundary(dict(pages={"1": one, "2": two}), [1, 2])
            self.assertEqual(actual, key(START + MID + (last if include else "") + MID2 + END))

    def test_repeated_ocr_passage_does_not_trigger_when_native_span_confirms_current(self):
        meta, item = prepare([[mixed()]])
        row = item.decisions[F]
        row.update(send=False, pages=[])
        row.pop("summary_pages")
        doc = document([mixed()], ["국문초록", START, END, TERMS])
        self.assertEqual(printed.boundary(doc, [1]), key(OLD))
        window.nominate(meta, doc, {}, item.bundle, item.decisions, {1}, 6, policy.DEFAULT)
        self.assertFalse(row["send"])

    def test_scan_repair_needs_two_additional_channels_in_one_block(self):
        bad = MID.replace("도서관", "도세관")
        readings = [START, dict(mineru=bad, paddle=MID, dots=MID), END]
        _, item = prepare([readings], doc=document(readings))
        h = handles(item)
        _, result = run_review(item, [h[START], h[bad], h[END]])
        self.assertEqual(key(result[0][F]), key(START + MID + END))
        entry, = result[1][F]["korean_spellings"]
        self.assertFalse(entry["native"])
        self.assertEqual((entry["before"], entry["after"]), ("세", "서"))
        self.assertEqual({e["channel"] for e in entry["witnesses"]}, {"paddle", "dots"})
        self.assertTrue(all(e in result[1][F]["evidence"] for e in entry["witnesses"]))

    def test_no_minor_vote_can_overrule_printed_text_or_other_block(self):
        bad = MID.replace("도서관", "도세관")
        for readings, native in (([dict(mineru=bad, dots=MID)], []),
                                 ([dict(mineru=bad), dict(dots=MID, paddle=MID)], []),
                                 ([dict(mineru=bad, dots=MID, paddle=MID)], [bad]),
                                 ([dict(mineru=bad, dots=MID, paddle=MID)], [MID, MID])):
            _, item = prepare([readings], doc=document(readings, native))
            log = dict(parts=[1], changed=True, evidence=[dict(page=1, uid="u0_0", channel="mineru")])
            value, checked = printed.spellings(item, bad, log)
            self.assertEqual(value, bad)
            self.assertNotIn("korean_spellings", checked)

    def test_native_confirmation_requires_same_position_in_ocr(self):
        bad = MID.replace("도서관", "도세관")
        readings = [dict(mineru=bad, dots=MID)]
        _, item = prepare([readings], doc=document(readings, [MID]))
        log = dict(parts=[1], changed=True, evidence=[dict(page=1, uid="u0_0", channel="mineru")])
        value, checked = printed.spellings(item, bad, log)
        self.assertEqual(value, MID)
        self.assertTrue(checked["korean_spellings"][0]["native"])
        self.assertEqual(len(log["evidence"]), 1)
        self.assertEqual(printed.spellings(item, bad, dict(log, changed=False))[0], bad)

    def test_keyword_sentence_is_prose(self):
        self.assertIsNone(window.TERMS.match("키워드 분석 결과 학생들의 활동 내용이 드러났다."))
        self.assertIsNone(window.TERMS.match("키워드 네트워크를 분석한 결과는 다음과 같다."))
        self.assertTrue(window.TERMS.match("키워드 : 도서관, 학생, 토론"))

    def test_reordered_body_can_be_repaired_even_when_length_is_unchanged(self):
        texts = [START, MID, END]
        doc = document(texts, ["국문초록", *texts, TERMS])
        old = "\n".join([END, START, MID])
        _, item = prepare([texts], old=old, doc=doc)
        _, decision = run_review(item, [1, 2, 3])
        self.assertEqual(key(decision[0][F]), key(START + MID + END))

    def test_interior_bridge_requires_same_block_and_different_channel(self):
        first = Segment(1, "u0_1", ("mineru",), OLD)
        other = Segment(1, "u0_1", ("paddle",), START[6:] + "\n" + MID + "\n" + END[:-6])
        selected = [(1, first, OLD)]
        target = key(START + MID + END)
        chain, source = printed.bridge({1: first, 2: other}, selected, target)
        self.assertEqual(source, 2)
        self.assertEqual(key(chain[0][1]), target)
        for mismatch in (replace(other, page=2), replace(other, uid="u0_2"),
                         replace(other, channels=("mineru",)), replace(other, text=START + MID2 + END)):
            self.assertIsNone(printed.bridge({1: first, 2: mismatch}, selected, target))

    def test_mutation_between_selection_and_dispatch_is_detected(self):
        _, item = prepare([[START, MID, END]])
        item.request["views"][1]["blocks"][0]["readings"]["dots"] = MID2
        with self.assertRaisesRegex(ValueError, "stale_request"):
            item.dispatch(True, None)


if __name__ == "__main__":
    unittest.main()
