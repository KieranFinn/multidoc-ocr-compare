"""Offline regressions for OCR passage selection. No corpus files, credentials, or network."""
import copy
import json
import unittest
from dataclasses import replace

from localblocks.fieldgate import abstract_extract as extract
from localblocks.fieldgate import abstract_window as window
from localblocks.fieldgate import heading, policy, review
from localblocks.fieldgate.apply import finalize, key
from localblocks.fieldgate.publish import publish, restore_base
from tests.test_fieldgate import fixture

FIELD = "ABSTRACT_EN"
FIRST = ("The purpose of this paper is to examine the role of public archives in the education "
         "of students who have not previously had access to the original sources.")
BODY = ("The students developed their own questions about the sources, and the teachers used "
        "these questions to guide their later discussions in the classroom.")
LAST = ("Our findings suggest that the students who worked together in a small group were "
        "more likely to compare the sources before writing a report.")
TITLE = "Public Archives in Education"


def voted(text):
    return dict(mineru=text, dots=text, paddle=text)


def unit(pages, old=BODY, fields=None):
    meta = dict(abstract_en=dict(value=old, page=1), title_en=dict(value=TITLE, page=1))
    numbers = list(range(1, len(pages) + 1))
    prepared = fixture(meta, fields or {FIELD: numbers}, pages)
    prepared.decisions[FIELD]["summary_pages"] = numbers
    return meta, replace(prepared, packed=True)


def trial(item, *answers):
    sent = []

    def send(body):
        request = json.loads(body)
        i = len(sent)
        sent.append(request)
        parts = answers[i]
        answer = parts if isinstance(parts, dict) else dict(action="extract", reason="连续正文", parts=parts)
        reply = dict(ticket=request["ticket"], answers={FIELD: answer})
        return json.dumps(reply), dict(status="received", usage=dict(total_tokens=10))

    result = item.dispatch(True, send)
    return sent, result


def paper(rows):
    doc = dict(count=len(rows), pages={})
    for p, texts in enumerate(rows, 1):
        blocks = [dict(uid=f"u{p-1}_{j}", box=[10, j * 100 + 25, 90, j * 100 + 95],
                       kind="Section-header" if not j else "Text", votes=list(voted(t).items()))
                  for j, t in enumerate(texts)]
        doc["pages"][str(p)] = dict(page=p, width=100, height=900, blocks=blocks)
    return doc


class AbstractSelection(unittest.TestCase):
    def test_first_paragraph_inside_heading(self):
        meta, item = unit([[voted(TITLE + "\nKim | A University\n" + FIRST), voted(BODY), "Keywords: Archives"]])
        sent, result = trial(item, [3, 4])
        self.assertEqual(len(sent), 1)
        self.assertNotIn("current", sent[0]["tasks"][FIELD])
        self.assertEqual(review.system_prompt(json.dumps(sent[0]), True), extract.PROMPT)
        self.assertEqual(sent[0]["views"][0][-1][2][1], "mineru+dots+paddle")
        fixed, ledger = publish(meta, item, result)
        self.assertEqual(fixed["abstract_en"]["value"], FIRST + "\n" + BODY)
        self.assertEqual(fixed["abstract_en"]["confidence"]["body_uids"], ["u0_0", "u0_1"])
        self.assertEqual(ledger["changed"], [FIELD])
        self.assertEqual(restore_base(fixed, ledger), meta)

    def test_two_columns_and_duplicated_cross_page_continuation(self):
        _, item = unit([[voted(LAST), voted("Abstract"), FIRST, BODY]])
        _, result = trial(item, [3, 4, 1])
        self.assertEqual(result[0][FIELD], "\n".join([FIRST, BODY, LAST]))
        _, item = unit([[FIRST, BODY + " " + LAST], [voted(LAST)]])
        _, result = trial(item, [1, 2, 3])
        self.assertEqual(key(result[0][FIELD]), key(FIRST + BODY + LAST))
        self.assertEqual([e["page"] for e in result[1][FIELD]["evidence"]], [1, 1, 2])

    def test_channel_with_duplicate_is_not_counted_twice(self):
        duplicated = dict(mineru=FIRST + " " + LAST + " " + LAST, dots=FIRST + " " + LAST,
                          paddle=FIRST + " " + LAST)
        _, item = unit([[duplicated]], old=FIRST)
        _, result = trial(item, [1])
        self.assertEqual(result[0][FIELD], FIRST + " " + LAST)
        self.assertEqual(result[3][FIELD]["evidence"][0]["channel"], "dots")

    def test_incomplete_answer_gets_one_distinct_bound_request(self):
        _, item = unit([[voted(FIRST), voted(BODY)], [voted(LAST)]], old=FIRST)
        sent, result = trial(item, [1, 3], [1, 2, 3])
        self.assertEqual(len(sent), 2)
        self.assertNotEqual(sent[0]["ticket"], sent[1]["ticket"])
        self.assertEqual(sent[1]["tasks"][FIELD]["check"]["look"], [2])
        self.assertEqual(review.system_prompt(json.dumps(sent[1]), True), extract.FOLLOWUP)
        self.assertEqual(result[0][FIELD], "\n".join([FIRST, BODY, LAST]))
        self.assertEqual(result[-1]["usage"], {"total_tokens": 20})
        self.assertEqual(len(result[-1]["parts"]), 2)
        sent, result = trial(item, [1, 3], [1, 3])
        self.assertEqual(len(sent), 2)
        self.assertEqual(result[0][FIELD], FIRST)
        self.assertEqual(result[1][FIELD]["error"], "unselected_prose")

    def test_no_unattested_text_or_unknown_id(self):
        _, item = unit([[FIRST, BODY], [LAST]])
        scoped = heading.select(item, [FIELD])
        for part in (True, 0, 4, -1, [1, "invented phrase", ""], [1, "the", ""], {"id": 2}):
            with self.subTest(part=part):
                reply = dict(ticket=scoped.digest, answers={FIELD: dict(action="extract", parts=[part], reason="test")})
                values, log, _ = finalize(item.bundle, scoped.request, reply)
                self.assertEqual(log[FIELD]["status"], "rejected")
                self.assertEqual(values[FIELD], BODY)
        _, result = trial(item, dict(action="replace", reason="bad", evidence=[], value=FIRST + BODY))
        self.assertEqual(result[1][FIELD]["status"], "rejected")
        self.assertEqual(result[0][FIELD], BODY)

    def test_stale_ticket_or_citation_outside_bound_pages(self):
        _, item = unit([[FIRST, BODY], [LAST]])
        item.decisions[FIELD]["summary_pages"] = [1]
        scoped = heading.select(item, [FIELD])
        self.assertEqual(list(scoped.request["views"]), [1])
        old = dict(ticket=scoped.digest, answers={FIELD: dict(action="extract", parts=[1, 2], reason="test")})
        modified = copy.deepcopy(scoped.request)
        modified["views"][1]["blocks"][0]["readings"]["dots"] = LAST
        self.assertEqual(finalize(item.bundle, modified, old)[1][FIELD]["status"], "rejected")
        _, result = trial(item, [1, 2, 3])
        self.assertEqual(result[1][FIELD]["error"], "unknown_span")

    def test_literal_cut_and_no_format_only_replacement(self):
        _, item = unit([["University | " + FIRST + " Keywords: Archive", BODY]])
        _, result = trial(item, [[1, "The purpose", "original sources."], 2])
        self.assertEqual(result[0][FIELD], FIRST + "\n" + BODY)
        _, item = unit([[BODY.replace("the sources", "the   sources")]])
        _, result = trial(item, [1])
        self.assertEqual(result[1][FIELD]["status"], "keep")
        self.assertEqual(result[0][FIELD], BODY)


    def test_reader_cannot_hide_a_repeated_first_paragraph_behind_length(self):
        _, item = unit([[voted(FIRST), voted(BODY)], [voted(LAST)]], old=FIRST + "\n" + FIRST)
        _, result = trial(item, [1, 3], [1, 2, 3])
        self.assertEqual(result[0][FIELD], FIRST + "\n" + BODY + "\n" + LAST)

    def test_upper_right_column_stays_last_when_coordinates_overlap(self):
        _, item = unit([[LAST, FIRST, BODY], [voted("Keywords: Education")]])
        blocks = item.request["views"][1]["blocks"]
        blocks[0]["box"] = [.52, .07, .91, .25]
        blocks[1]["box"] = [.11, .22, .48, .60]
        blocks[2]["box"] = [.11, .61, .48, .92]
        _, result = trial(replace(item), [2, 3, 1])
        self.assertEqual(result[0][FIELD], "\n".join([FIRST, BODY, LAST]))

    def test_tall_merged_box_does_not_displace_middle_paragraph(self):
        _, item = unit([[voted(BODY), FIRST], [LAST]], old=FIRST)
        blocks = item.request["views"][1]["blocks"]
        blocks[0]["box"] = [.11, .10, .89, .91]
        blocks[1]["box"] = [.12, .24, .90, .58]
        sent, result = trial(replace(item), [1, 2, 3])
        self.assertEqual(len(sent), 1)
        self.assertEqual(result[0][FIELD], "\n".join([FIRST, BODY, LAST]))
        self.assertEqual(result[1][FIELD]["selected"], [2, 1, 3])

    def test_no_cross_field_changes_or_second_request_on_abstention(self):
        _, item = unit([[voted(FIRST), BODY]])
        sent, result = trial(item, dict(action="defer", parts=[], reason="not certain"))
        self.assertEqual(len(sent), 1)
        self.assertEqual(result[0], item.bundle.original)
        self.assertEqual(result[1][FIELD]["status"], "defer")
        self.assertEqual(item.dispatch(False, None)[0], item.bundle.original)

    def test_unchanged_legacy_contract_without_window(self):
        item = fixture({}, {FIELD: [1]}, [[BODY]])
        body = json.loads(item.payload())
        self.assertIn("current", body["tasks"][FIELD])
        self.assertEqual(review.system_prompt(item.payload()), review.PROMPT)


class WindowDetection(unittest.TestCase):
    def test_no_comparison_value_needed_for_fused_heading(self):
        doc = paper([["Abstract\n" + TITLE + "\n" + FIRST, BODY, "Keywords: Public archives"]])
        meta = dict(abstract_en=dict(value=BODY, page=1), title_en=dict(value=TITLE, page=1))
        match = window.find(meta, doc, {}, [1], [1])
        self.assertEqual(match.pages, (1,))
        self.assertEqual(match.reason, "english_abstract_gap")

    def test_complete_abstract_does_not_acquire_a_funding_note(self):
        doc = paper([["Abstract", FIRST, BODY, "Keywords: education, archives",
                      "This study was supported by a grant from the center for development of the local system."]])
        meta = dict(abstract_en=dict(value=FIRST + "\n" + BODY, page=1))
        self.assertFalse(window.find(meta, doc, {}, [1], [1]).reason)

    def test_singular_keyword_in_sentence_is_not_a_boundary(self):
        ending = "Keyword trend analysis showed that the students who learned in a group were able to share their work."
        doc = paper([["Abstract", FIRST + " " + ending, BODY, "|Key words| Reports"]])
        meta = dict(abstract_en=dict(value=FIRST + BODY, page=1))
        self.assertEqual(window.find(meta, doc, {}, [1], [1]).reason, "english_abstract_gap")

    def test_cross_page_and_budget(self):
        doc = paper([["Abstract", FIRST], [BODY], [LAST, "Keywords: reports"]])
        meta, item = unit([[FIRST], [BODY], [LAST]], old=FIRST)
        row = item.decisions[FIELD]
        row.update(send=False, eligible=True, pages=[1], score=.19)
        window.nominate(meta, doc, {}, item.bundle, item.decisions, {1}, 6, policy.DEFAULT)
        self.assertTrue(row["send"])
        self.assertEqual(row["score"], .19)
        self.assertEqual(row["summary_pages"], [1, 2, 3])
        row.update(send=False, pages=[1])
        window.nominate(meta, doc, {}, item.bundle, item.decisions, {1}, 6,
                        replace(policy.DEFAULT, page_budget=0))
        self.assertFalse(row["send"])

    def test_unobserved_page_stays_out(self):
        doc = paper([["Abstract", FIRST], [BODY, LAST, "Keywords: archives"]])
        self.assertNotIn(2, window.find(dict(abstract_en=dict(value=FIRST, page=1)), doc, {}, [1], [1]).pages)


    def test_three_page_gap_does_not_evict_other_fields(self):
        doc = paper([["Heading"], ["Abstract", FIRST], [BODY], [LAST, "Keywords: reports"]])
        meta, item = unit([["Heading"], [FIRST], [BODY], [LAST]], old=FIRST,
                          fields={FIELD: [2], "AUTHOR": [1]})
        meta["abstract_en"]["page"] = 2
        row = item.decisions[FIELD]
        row.update(send=False, eligible=True)
        window.nominate(meta, doc, {}, item.bundle, item.decisions, {1}, 6, policy.DEFAULT)
        self.assertEqual(row["summary_pages"], [2, 3, 4])
        self.assertTrue(row["independent_abstract"])
        self.assertTrue(item.decisions["AUTHOR"]["send"])
        self.assertEqual(item.decisions["AUTHOR"]["pages"], [1])
        row["send"] = False
        window.nominate(meta, doc, {}, item.bundle, item.decisions, {1}, 6, policy.Limits())
        self.assertFalse(row["send"])

    def test_no_extra_review_after_upstream_abstention(self):
        doc = paper([["Abstract", FIRST, BODY]])
        meta, item = unit([[FIRST, BODY]])
        item.bundle.info["upstream_abstain"] = True
        with self.assertRaisesRegex(ValueError, "upstream_abstain"):
            window.retry(item, meta, doc, {})


class OriginalReadings(unittest.TestCase):
    def test_printed_variant_must_exist_in_same_ocr_block(self):
        printed = FIRST.replace("public", "publlic")
        doc = paper([[printed, BODY]])
        doc["pages"]["1"]["rows"] = [dict(text=printed)]
        for source, expected in ((dict(mineru=printed, dots=FIRST, paddle=FIRST), printed),
                                 (voted(FIRST), FIRST)):
            _, item = unit([[source, BODY]])
            item.printed = doc
            choice = [2, 3] if source["mineru"] != FIRST else [1, 2]
            _, result = trial(item, choice)
            self.assertEqual(result[0][FIELD], expected + "\n" + BODY)
            self.assertEqual(bool(result[1][FIELD].get("printed_spellings")), expected == printed)

    def test_prefer_physical_paragraph_to_byline_echo(self):
        tail = "access to the original sources."
        _, item = unit([["Example University " + LAST, FIRST], [voted(tail), voted(LAST)]], old=FIRST)
        _, result = trial(item, [1, 2])
        self.assertEqual(result[0][FIELD], FIRST + "\n" + LAST)
        self.assertEqual(result[1][FIELD]["selected"], [2, 4])

    def test_spurious_short_credits_and_keyword_table_do_not_enter_summary(self):
        label = "Archive, education, Key teachers, students, words historical research"
        merged = BODY + " " + label
        votes = dict(mineru=merged, dots=BODY + "\n<table><tr><td>Key words</td></tr></table>")
        _, item = unit([[FIRST, votes]], old=FIRST)
        _, result = trial(item, [1, 2])
        self.assertEqual(result[0][FIELD], FIRST + "\n" + BODY)

    def test_title_child_and_continuation_are_located(self):
        meta, item = unit([[voted(TITLE + "\n" + FIRST), BODY]])
        doc = paper([[TITLE + "\n" + FIRST, BODY]])
        doc["pages"]["1"]["blocks"][0]["parts"] = dict(mineru=[
            dict(text=TITLE, box=[10, 25, 90, 60]), dict(text=FIRST, box=[12, 100, 84, 225])])
        item.printed = doc
        item.decisions[FIELD]["retry"] = True
        _, decision = trial(item, [2, 3])
        data, _ = publish(meta, item, decision)
        self.assertEqual(data["abstract_en"]["box"], [12, 11.11, 84, 25])
