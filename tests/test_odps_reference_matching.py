"""OD-01: reference entry-level matching without loose similarity."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "odps"))
sys.path.insert(0, str(ROOT))

import build_report as br  # noqa: E402


def local_entry(raw, authors, year=None, title=None, doi=None):
    return dict(raw=raw, authors=authors, year=year, title=title, doi=doi)


def compare_refs(local_entries, odps_raws, meta=None):
    left_entries = [br.local_reference(entry) for entry in local_entries]
    right_entries = [br.odps_reference(raw) for raw in odps_raws]
    left = br.ReferenceList((entry["raw"] for entry in left_entries), left_entries)
    right = br.ReferenceList(odps_raws, right_entries)
    return br.compare("references", left, right, meta or {})


LOCAL_A = local_entry(
    "강혜진. 2023. “악(惡)에 대한 한국과 일본의 신화적 사유.” 『한민족문화연구』 제84권, 135-178.",
    ["강혜진"], "2023", "“악(惡)에 대한 한국과 일본의 신화적 사유.”")
ODPS_A = "1. [학술지] 강혜진 / 2023 / 악(惡)에 대한 한국과 일본의 신화적 사유 / 한민족문화연구 / 84 : 135 ~"


class ReferenceMatchingTests(unittest.TestCase):
    def test_index_type_and_slash_prefixes_do_not_block_match(self):
        result = compare_refs([LOCAL_A], [ODPS_A])
        self.assertEqual(result[0], "format")
        self.assertEqual(result[5], [1, 1])
        summary = result[6]["summary"]
        self.assertEqual((summary["matched"], summary["undecided"]), (1, 0))
        self.assertEqual(result[6]["entries"][0]["status"], "matched")
        self.assertIn("作者", result[6]["entries"][0]["evidence"])

    def test_same_author_year_different_title_stays_undecided(self):
        left = local_entry("김태형. 2022. “시기심의 심층분석.” 복음과 신학.", ["김태형"], "2022", "시기심의 심층분석")
        right = "1. [학술지] 김태형 / 2022 / 몰트만 그리고 율라노프를 중심으로 / 장신논단"
        result = compare_refs([left], [right])
        self.assertEqual(result[0], "diff")
        self.assertEqual(result[1], "list")
        entry = result[6]["entries"][0]
        self.assertEqual(entry["status"], "undecided")
        self.assertEqual(entry["note"], "题名不同")

    def test_duplicate_local_entry_is_not_swallowed(self):
        result = compare_refs([LOCAL_A, LOCAL_A], [ODPS_A])
        self.assertEqual(result[5], [2, 1])
        self.assertEqual(result[6]["summary"]["matched"], 1)
        self.assertEqual(result[6]["summary"]["localOnly"], 1)
        self.assertEqual([e["status"] for e in result[6]["entries"][:2]], ["matched", "local_only"])

    def test_missing_one_and_extra_one_are_both_visible(self):
        other_local = local_entry("이채영. 2024. “원귀 이야기.” 語文論集.", ["이채영"], "2024", "원귀 이야기")
        other_odps = "2. [학술지] 전소영 / 2017 / 시기심의 정당성 / 비교문화연구 / 46 : 43 ~"
        result = compare_refs([LOCAL_A, other_local], [ODPS_A, other_odps])
        summary = result[6]["summary"]
        self.assertEqual((summary["matched"], summary["localOnly"], summary["odpsOnly"]), (1, 1, 1))
        self.assertEqual(result[0], "diff")

    def test_near_title_is_not_matched(self):
        left = local_entry("Alice. 2020. “The effect of memory on learning.” J.", ["Alice"], "2020", "The effect of memory on learning")
        right = "1. [학술지] Alice / 2020 / The effect of memory on learnings / J"
        result = compare_refs([left], [right])
        self.assertEqual(result[6]["entries"][0]["status"], "undecided")
        self.assertNotEqual(result[0], "format")

    def test_cross_language_title_is_not_matched(self):
        left = local_entry("홍길동. 2020. “기억과 학습.”", ["홍길동"], "2020", "기억과 학습")
        right = "1. [학술지] 홍길동 / 2020 / Memory and Learning / J"
        result = compare_refs([left], [right])
        entry = result[6]["entries"][0]
        self.assertEqual(entry["status"], "undecided")
        self.assertEqual(entry["note"], "题名不同")

    def test_incomplete_fields_are_undecided_not_same(self):
        missing_year = local_entry(
            "예스24. 2023. “김은희가 곧 장르다! 드라마 <악귀> 대본집 출간 인터뷰.” 채널 예스.",
            ["예스24"], "2023", "김은희가 곧 장르다! 드라마 <악귀> 대본집 출간 인터뷰")
        no_year_odps = "1. [인터넷자료] 예스24 / 김은희가 곧 장르다! 드라마 <악귀> 대본집 출간 인터뷰 / 채널 예스"
        first = compare_refs([missing_year], [no_year_odps])
        self.assertEqual(first[6]["entries"][0]["note"], "年份缺失")

        missing_title = local_entry("저널. 2020.", ["저널"], "2020")
        with_title = "1. [학술지] 저널 / 2020 / 실제 제목 / 간행지"
        second = compare_refs([missing_title], [with_title])
        self.assertEqual(second[6]["entries"][0]["note"], "题名缺失")

    def test_doi_wins_even_when_title_differs(self):
        left = local_entry("A. 2020. “Title one.” doi:10.1000/abc", ["A"], "2020", "Title one", "10.1000/abc")
        right = "1. [학술지] A / 2020 / Totally different title / 10.1000/abc"
        result = compare_refs([left], [right])
        entry = result[6]["entries"][0]
        self.assertEqual(entry["status"], "matched")
        self.assertEqual(entry["evidence"], ["DOI"])
        self.assertEqual(entry["note"], "DOI 一致但题名不同")

    def test_author_order_and_coauthor_subset_do_not_block_match(self):
        left = local_entry("Alice, Bob. 2020. “Same title.” J.", ["Alice", "Bob"], "2020", "Same title")
        right = "1. [학술지] Bob, Alice / 2020 / Same title / J"
        self.assertEqual(compare_refs([left], [right])[6]["summary"]["matched"], 1)
        subset = "1. [학술지] Bob / 2020 / Same title / J"
        self.assertEqual(compare_refs([left], [subset])[6]["summary"]["matched"], 1)

    def test_equal_counts_alone_do_not_imply_equal(self):
        left = local_entry("Kim. 2010. “Title A.” J.", ["Kim"], "2010", "Title A")
        right = local_entry("Lee. 2010. “Title B.” J.", ["Lee"], "2010", "Title B")
        result = compare_refs([left, right], [ODPS_A, "2. [학술지] Lee / 2010 / Title B / J"])
        self.assertEqual(result[5], [2, 2])
        self.assertEqual(result[0], "diff")
        self.assertEqual(result[6]["summary"]["undecided"], 0)

    def test_legacy_signature_still_holds(self):
        self.assertEqual(br.compare("references", [], ["Entry 1\nContinuation"], {})[-2], [0, 1])
        self.assertEqual(br.compare("title", "가나다！", "가 나 다", {})[:2], ["format", ""])

    # ---- OD-01b: normalized raw-text fast path ----

    def test_identical_raw_after_nfkc_casefold_and_whitespace(self):
        local_raw = "김진영·차충환 편저, 『숙향전 전집』1, 박이정, 1999."
        odps_raw = "김진영·차충환 편저,『숙향전 전집』1,박이정,1999."
        left = local_entry(local_raw, [], None, None)
        result = compare_refs([left], [odps_raw])
        self.assertEqual(result[0], "format")
        entry = result[6]["entries"][0]
        self.assertEqual(entry["status"], "matched")
        self.assertEqual(entry["evidence"], ["原文一致"])
        self.assertEqual(entry["peer"], 1)

    def test_fullwidth_and_whitespace_variants_match(self):
        left = local_entry("ＡＢＣ　１２３", [], None, None)
        result = compare_refs([left], ["abc123"])
        entry = result[6]["entries"][0]
        self.assertEqual(entry["status"], "matched")
        self.assertEqual(entry["evidence"], ["原文一致"])

    def test_duplicate_raws_are_consumed_one_to_one(self):
        raw = "동일 문헌, 2020."
        left = local_entry(raw, [], None, None)
        result = compare_refs([left, left, left], [raw, raw])
        summary = result[6]["summary"]
        self.assertEqual((summary["matched"], summary["localOnly"], summary["odpsOnly"]),
                         (2, 1, 0))
        entries = result[6]["entries"]
        self.assertEqual([e["status"] for e in entries[:3]],
                         ["matched", "matched", "local_only"])
        self.assertEqual([e["peer"] for e in entries[:3]], [1, 2, 0])
        self.assertTrue(all(e["evidence"] == ["原文一致"]
                            for e in entries[:3] if e["status"] == "matched"))

    def test_raw_path_runs_before_doi_and_doi_only_pair_still_matches(self):
        identical = "Same raw. 2020. doi:10.1000/same"
        left_same = local_entry(identical, [], None, None, "10.1000/same")
        right_same = identical
        left_doi = local_entry("Other local. 2020. doi:10.1000/other", [], None, None,
                               "10.1000/other")
        right_doi = "Different raw / 10.1000/other"
        result = compare_refs([left_same, left_doi], [right_same, right_doi])
        entries = result[6]["entries"]
        self.assertEqual(entries[0]["evidence"], ["原文一致"])
        self.assertEqual(entries[0]["peer"], 1)
        doi_entry = next(e for e in entries if e["side"] == "本地" and e["no"] == 2)
        self.assertEqual(doi_entry["status"], "matched")
        self.assertEqual(doi_entry["evidence"], ["DOI"])

    def test_raw_path_claims_peer_before_doi_without_one_to_many(self):
        # The raw-identical pair is claimed by the fast path; the DOI rule must
        # not re-use the consumed ODPS entry for a second local entry.
        taken = "Taken raw. 2020. doi:10.1000/taken"
        left_doi = local_entry("Other raw. 2020. doi:10.1000/taken", [], None, None,
                               "10.1000/taken")
        left_same = local_entry(taken, [], None, None)
        result = compare_refs([left_doi, left_same], [taken])
        summary = result[6]["summary"]
        self.assertEqual(summary["matched"], 1)
        self.assertEqual(summary["undecided"], 1)
        locals_ = [e for e in result[6]["entries"] if e["side"] == "本地"]
        self.assertEqual([e["peer"] for e in locals_], [0, 1])
        self.assertEqual(locals_[1]["evidence"], ["原文一致"])
        odps = [e for e in result[6]["entries"] if e["side"] == "ODPS"]
        self.assertEqual(odps[0]["peer"], 2)

    def test_title_only_difference_does_not_use_raw_path(self):
        left = local_entry("Same author. 2020. “Old title.” J.", ["Same author"], "2020",
                           "Old title")
        right = "Same author. 2020. “New title.” J."
        result = compare_refs([left], [right])
        entry = result[6]["entries"][0]
        self.assertNotIn("原文一致", entry["evidence"])
        self.assertNotEqual(entry["status"], "matched")

    def test_punctuation_only_difference_does_not_use_raw_path(self):
        left = local_entry("Kim·Lee 2020", [], None, None)
        right = "Kim, Lee 2020"
        result = compare_refs([left], [right])
        entry = result[6]["entries"][0]
        self.assertNotIn("原文一致", entry["evidence"])
        self.assertNotEqual(entry["status"], "matched")

    def test_manual_samples_do_not_regress(self):
        # 13587080 local#1 and 13587228 local#1 from OD-01 manual annotations.
        sample_13587080 = compare_refs([LOCAL_A], [ODPS_A])
        entry = sample_13587080[6]["entries"][0]
        self.assertEqual(entry["status"], "matched")
        self.assertIn("作者", entry["evidence"])
        self.assertNotIn("原文一致", entry["evidence"])

        sample_13587228 = compare_refs(
            [local_entry("나라살림. 2024. “2024년 지역축제 현황 및 성과분석.”",
                         ["나라살림"], "2024", "2024년 지역축제 현황 및 성과분석")],
            ["1. [인터넷자료] 나라살림 / 2024년 지역축제 현황 및 성과분석에 따른 성과관리 제도개선 방향성 제언"])
        entry = sample_13587228[6]["entries"][0]
        self.assertEqual(entry["status"], "undecided")
        self.assertNotIn("原文一致", entry["evidence"])


if __name__ == "__main__":
    unittest.main()
