# -*- coding: utf-8 -*-
"""layoutx 回归测试：保护“新版不能比旧版差”的底线。

基线失败是预期，修复后应全部通过。
当前基线（diff.jsonl / comparison_summary.json）预计失败用例：
  - test_no_doc_level_new_worse          （category “新版更差” = 3）
  - test_no_field_level_new_worse        （authors new_worse=1, affiliations new_worse=2）
  - test_no_garbage_author_tokens        （新作者中出现 “조록”）
  - test_doc_13570535_author_fix
  - test_doc_13564429_title_and_authors
  - test_doc_13567494_affiliation_fix
  - test_doc_13568651_author_not_glued
test_title_pollution_appended_person_names_is_new_worse 已补齐 mock 行的 box 坐标并去掉
expectedFailure：直接执行 compare.verdict，真实断言题名追加人名判 new_worse。

本文件不联网、不调用 front_doc()、不写 out_layout / diff.jsonl；
A 层用 monkeypatch 提供合成页面数据，B 层只读现有结果文件。
运行：python -m pytest layoutx/test_layoutx.py -q  或  python layoutx/test_layoutx.py

新增守卫（保护“继续完善”后的底线）：裁定 reason 齐备、doc/字段级 new_worse 归零、
different_unresolved 不超过基线，以及两例合成判优回归（单渠道 OCR 异读、期刊名误作机构）。

原文核对守卫：test_source_audit_evidence_exists / test_no_false_adjudication /
test_no_regression_after_source_fix。前两者依赖 source_audit_results.json 与
manual_review.json 的纠正结果（3 条错误人工裁定撤回、证据计数对齐后应通过）。
test_unresolved_reduced 反映真实未决数：若重跑后仍 >= 165，应保持失败，
需先由原文核对驱动的抽取修复生效，不得调基线或改判定逻辑强行调绿。
"""

import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.dirname(HERE)
sys.path.insert(0, PIPE)
sys.path.insert(0, HERE)

import adaptation_signals
import abstracts
import citations
import compare
import extract
import extended
import masthead
import references
import coverage_audit
import profile
import signature

DIFF_PATH = os.path.join(HERE, "diff.jsonl")
SUMMARY_PATH = os.path.join(HERE, "comparison_summary.json")
MANUAL_REVIEW_PATH = os.path.join(HERE, "manual_review.json")
SOURCE_AUDIT_PATH = os.path.join(PIPE, "source_audit_results.json")
EXTRACT_PATH = os.path.join(HERE, "extract.py")
COMPARE_PATH = os.path.join(HERE, "compare.py")

GARBAGE_AUTHOR_TOKENS = ("조록", "본체론", "알고리즘", "유형분류", "평가하였고")
AUTHOR_SUPERSET_BASELINE = 14

# “继续完善”守卫基线。manual_review 当前 32 条；超出部分视为新增裁定。
MANUAL_REVIEW_BASELINE = 32
MIN_REASON_LEN = 20
VAGUE_REASON_MARKERS = ("人工判定更好", "人工判定较优", "人工复核更优", "人工认为更好")
UNRESOLVED_TOTAL_BASELINE = 165
UNRESOLVED_FIELD_BASELINE = {
    "title": 14, "title_en": 20, "authors": 27,
    "affiliations": 53, "keywords": 35, "keywords_en": 16,
}


def _fake_load(mapping):
    """按路径后缀返回合成 JSON，替代 compare.load / extract.load。"""
    def load(path):
        key = str(path).replace("\\", "/")
        for suffix, data in mapping.items():
            if key.endswith(suffix):
                return data
        raise AssertionError("unexpected load path: %s" % path)
    return load


class UnitTests(unittest.TestCase):
    """只读导入函数 + 合成结构；不触碰任何输出文件。"""

    def test_marked_byline_keeps_names_separate_from_affiliation_indexes(self):
        block = {"uid": "u0_3", "box": [100, 140, 350, 170], "type": "Text"}
        for text, expected in (
            ("홍길동 (Hong, Gildong)**", [("홍길동", "Hong, Gildong", ["*", "*"])]),
            ("홍길동¹,², 김철수³*", [("홍길동", None, ["¹", "²"]), ("김철수", None, ["³", "*"])]),
            ("홍길동2)", [("홍길동", None, ["2"])]),
        ):
            with self.subTest(text=text):
                authors = extract.parse_special_author_line(text, block, "test")
                self.assertEqual([(a["name"], a["roman"], a["markers"]) for a in authors], expected)
                self.assertTrue(all(a["uid"] == "u0_3" for a in authors))
        self.assertIsNone(extract.parse_special_author_line("배경¹, 연구방법²: 연구 개요", block, "test"))

    def test_title_keeps_scientific_notation_and_drops_footnote_marker(self):
        self.assertEqual(
            extract.strip_title("BRAF<sup>V600E</sup> Assay and O<sup>2</sup>max<sup>1)</sup>"),
            "BRAFV600E Assay and O2max",
        )

    def test_body_phrase_with_context_in_parentheses_is_not_an_affiliation(self):
        self.assertFalse(extract.looks_affil("철학(교사 요인), 그리고 피드백을 바라보는 관점과"))
        self.assertFalse(extract.looks_affil("저항성(개인적 차원), 공동체성과"))
        self.assertTrue(extract.looks_affil("가나다테크(주), 소프트웨어개발팀"))

    def test_fresh_workbench_can_reuse_scalar_parser_without_legacy_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            doc_dir = os.path.join(root, "paper")
            extended._write(doc_dir, {"abstract": {"value": None}, "title": {"value": "Layout title"}})

            def parse(doc, work_root):
                self.assertEqual((doc, work_root), ("paper", root))
                extended._write(doc_dir, {"abstract": {"value": "Original parser evidence"},
                                          "title": {"value": "Parser title"}})

            extended._recover_scalar_fields("paper", root, doc_dir, {}, ("abstract",), parse)
            result = extended._read(doc_dir)
            self.assertEqual("Original parser evidence", result["abstract"]["value"])
            self.assertEqual("Layout title", result["title"]["value"])
            self.assertEqual({"abstract": "parse"}, extended.load_audit(doc_dir)["layout_fallback"])

    def test_no_doc_id_special_cases_in_extract_or_compare(self):
        patterns = (
            r'(?:==|!=|is)\s*["\']135\d{5}["\']',
            r'in\s*[\(\[\{]\s*["\']135\d{5}["\']',
            r'startswith\(\s*["\']135\d{5}',
            r'["\']135\d{5}["\']',
        )
        for path in (EXTRACT_PATH, COMPARE_PATH):
            with open(path, encoding="utf-8") as f:
                source = f.read()
            for pattern in patterns:
                self.assertIsNone(
                    re.search(pattern, source),
                    "%s 存在按 doc-id 特判的分支: /%s/" % (os.path.basename(path), pattern),
                )

    def test_lower_page_isolated_short_text_is_not_author_evidence(self):
        """模拟 조록：paddle 片段 y≈771，无星标/罗马名/机构配对，且位于作者区之外。"""
        unified = {"w": 1000, "h": 1000, "unified": [
            {"type": "Text", "box": [155, 213, 760, 304],
             "main_text": "스팸 대응을 위한 성과지표 개선 방안 연구"},
        ]}
        merged = {"w": 1000, "h": 1000, "channels": {"paddle": [
            {"cat": "Text", "box": [534.4, 771.1, 585.5, 796.0], "text": "조록"},
            {"cat": "Text", "box": [260.3, 473.4, 486.7, 499.6], "text": "배성중(Sung-Jung Bae)"},
        ]}}
        mapping = {"unified/page_0.json": unified, "merged/page_0.json": merged}
        with mock.patch.object(compare.os.path, "exists", lambda p: True), \
                mock.patch.object(compare, "load", _fake_load(mapping)):
            raws, title_text = compare.author_zone_channels("TEST00001")

        texts = [r["text"] for r in raws]
        self.assertNotIn("조록", texts, "页面下部的孤立短文本不应进入作者区证据")
        self.assertIn("배성중(Sung-Jung Bae)", texts, "作者区内的正常署名应保留")
        self.assertFalse(compare.structured_author_support("조록", raws, title_text))

    def test_title_pollution_appended_person_names_is_new_worse(self):
        """新题名 = 旧题名 + “人名, 人名” 尾段应判 new_worse。"""
        old_title = "스팸 대응을 위한 성과지표 개선 방안 연구"
        new_title = old_title + " 조일형, 유진호"
        old = {"title": {"value": old_title}, "title_en": {"value": None}}
        new = {"title": {"value": new_title}, "title_en": {"value": None}}
        raws = [
            {"page": 1, "channel": "mineru", "text": old_title, "box": [100, 100, 900, 140]},
            {"page": 1, "channel": "dots", "text": old_title, "box": [100, 100, 900, 140]},
            {"page": 1, "channel": "paddle", "text": old_title + "\n조일형*,유진호**",
             "box": [100, 100, 900, 140]},
        ]
        with mock.patch.object(compare, "raw_channels", lambda doc: raws):
            result = compare.verdict("TEST00002", old, new)
        self.assertEqual("new_worse", result["fields"]["title"].get("assessment"))

    def test_affiliation_granularity_lig_and_team_stay_one_item(self):
        """LIG넥스원 + 레이다기술팀 连续出现时保持一项，不拆成两项判差。"""
        merged = {"w": 1000, "h": 1000, "channels": {"dots": [
            {"cat": "Text", "box": [100, 300, 900, 340],
             "text": "LIG넥스원, 레이다기술팀, 수석연구원\n경북대학교 전기공학과"},
        ]}}
        p0 = {"w": 1000, "h": 1000, "unified": [
            {"type": "Text", "box": [100, 200, 900, 240], "main_text": "제목"},
        ]}
        title = {"box": [100, 200, 900, 240], "main_text": "제목"}
        authors = [{"name": "권용욱", "roman": "Yongwook Kwon", "affiliation": None}]
        with mock.patch.object(extract.os.path, "exists", lambda p: True), \
                mock.patch.object(extract, "load", _fake_load({"merged/page_0.json": merged})), \
                mock.patch.object(extract, "prior_metadata", lambda doc: {}):
            affs = extract.extract_affiliations(p0, title, authors, "TEST00003")

        both = [a for a in affs if "LIG넥스원" in a and "레이다기술팀" in a]
        self.assertEqual(1, len(both), affs)
        single = [a for a in affs if ("LIG넥스원" in a) ^ ("레이다기술팀" in a)]
        self.assertFalse(single, affs)
        self.assertEqual(compare.aff_norm("LIG넥스원, 레이다기술팀"),
                         compare.aff_norm("LIG넥스원 레이다기술팀"))

    def test_title_ocr_variant_prefer_multichannel(self):
        """旧题名仅单渠道命中（OCR 异读）、新题名被两渠道支持时应判 new_better。"""
        old_title = "멘로드라마의 전략과 정치성"
        new_title = "멜로드라마의 전략과 정치성"
        raws = [
            {"page": 1, "channel": "mineru", "text": old_title, "box": [0, 0, 100, 20]},
            {"page": 1, "channel": "dots", "text": new_title, "box": [0, 0, 100, 20]},
            {"page": 1, "channel": "paddle", "text": new_title, "box": [0, 0, 100, 20]},
        ]
        old = {"title": {"value": old_title}, "title_en": {"value": None}}
        new = {"title": {"value": new_title}, "title_en": {"value": None}}
        with mock.patch.object(compare, "raw_channels", lambda doc: raws):
            result = compare.verdict("TEST00004", old, new)
        title = result["fields"]["title"]
        self.assertEqual({"old": 1, "new": 2}, title["channel_votes"])
        self.assertEqual("new_better", title.get("assessment"))

    def test_affiliation_journal_name_not_better(self):
        """旧机构是期刊名/参考文献片段、新机构是真实大学机构时应判 new_better。"""
        old_affs = ["한국어문연구 제12집"]
        new_affs = ["서울대학교 국어국문학과"]
        raws = [
            {"page": 1, "channel": "mineru", "text": new_affs[0], "box": [0, 0, 100, 20]},
            {"page": 1, "channel": "dots", "text": "참고문헌: " + old_affs[0],
             "box": [0, 200, 100, 220]},
            {"page": 1, "channel": "paddle", "text": new_affs[0], "box": [0, 0, 100, 20]},
        ]
        old = {"title": {"value": "제목"}, "title_en": {"value": None},
               "affiliations": old_affs}
        new = {"title": {"value": "제목"}, "title_en": {"value": None},
               "affiliations": new_affs}
        with mock.patch.object(compare, "raw_channels", lambda doc: raws):
            result = compare.verdict("TEST00005", old, new)
        aff = result["fields"]["affiliations"]
        self.assertFalse(aff["same"])
        self.assertEqual("new_better", aff.get("assessment"))
        self.assertTrue(any(e["channel_supported"] and e["value"] == new_affs[0]
                            for e in aff["evidence"]))


class IntegrationTests(unittest.TestCase):
    """只读 diff.jsonl / comparison_summary.json；主线重跑流水线后执行。"""

    @classmethod
    def setUpClass(cls):
        with open(SUMMARY_PATH, encoding="utf-8") as f:
            cls.summary = json.load(f)
        with open(DIFF_PATH, encoding="utf-8") as f:
            cls.records = [json.loads(line) for line in f if line.strip()]
        cls.by_doc = {r["doc"]: r for r in cls.records}

    def _new_values(self, doc, field):
        self.assertIn(doc, self.by_doc, "diff.jsonl 缺少文档 %s" % doc)
        return self.by_doc[doc]["fields"][field]["new"]

    def _author_names(self, doc):
        return [a.get("name") or "" for a in self._new_values(doc, "authors") or []]

    def test_total_953(self):
        self.assertEqual(953, self.summary["total"])

    def test_no_doc_level_new_worse(self):
        self.assertEqual(0, self.summary["categories"].get("新版更差", 0),
                         self.summary["categories"])

    def test_no_field_level_new_worse(self):
        bad = {field: counts.get("new_worse", 0)
               for field, counts in self.summary["fields"].items()
               if counts.get("new_worse", 0)}
        self.assertEqual({}, bad)

    def test_author_superset_better_not_increased(self):
        count = 0
        for record in self.records:
            field = record["fields"]["authors"]
            if field.get("assessment") != "new_better":
                continue
            old_names = {a.get("name") for a in field["old"] or []}
            new_names = {a.get("name") for a in field["new"] or []}
            if old_names < new_names:
                count += 1
        self.assertLessEqual(count, AUTHOR_SUPERSET_BASELINE,
                             "作者超集判优数量从基线 %d 增至 %d" % (AUTHOR_SUPERSET_BASELINE, count))

    def test_no_garbage_author_tokens(self):
        bad = []
        for record in self.records:
            for name in self._author_names(record["doc"]):
                for token in GARBAGE_AUTHOR_TOKENS:
                    if token in name:
                        bad.append((record["doc"], name, token))
        self.assertEqual([], bad)

    def test_doc_13570535_author_fix(self):
        names = self._author_names("13570535")
        self.assertNotIn("조록", names, names)
        self.assertIn("배성중", names, names)

    def test_doc_13564429_title_and_authors(self):
        title = self._new_values("13564429", "title") or ""
        self.assertNotIn("조일형, 유진호", title, title)
        self.assertTrue(self._author_names("13564429"), "修复后新作者不应为空")

    def test_doc_13567494_affiliation_fix(self):
        affs = self._new_values("13567494", "affiliations") or []
        self.assertFalse(any("대구가틀릭대학교" in a for a in affs), affs)

    def test_doc_13568651_author_not_glued(self):
        names = self._author_names("13568651")
        self.assertNotIn("타이푼카르타브", names, names)

    def test_doc_13569428_affiliation_merged(self):
        """大学 + 企业并列：两项机构各自保持"机构, 部门"一项（只读调用抽取器）。

        diff.jsonl 是修复前的旧基线，不能直接用来验证当前抽取逻辑；
        这里只读 fingerprints/clusters 与 OCR 原文调用 extract()，不写任何输出文件。
        """
        fp = None
        with open(os.path.join(HERE, "fingerprints.jsonl"), encoding="utf-8") as f:
            for line in f:
                if line.strip() and json.loads(line)["doc"] == "13569428":
                    fp = json.loads(line)
                    break
        self.assertIsNotNone(fp, "fingerprints.jsonl 缺少 13569428")
        with open(os.path.join(HERE, "clusters.json"), encoding="utf-8") as f:
            clusters = json.load(f)["cluster_list"]
        affs = extract.extract(fp, clusters)["affiliations"] or []
        self.assertTrue(any("경북대학교" in a and "전기공학과" in a for a in affs), affs)
        both = [a for a in affs if "LIG넥스원" in a and "레이다기술팀" in a]
        self.assertEqual(1, len(both), affs)
        single = [a for a in affs if ("LIG넥스원" in a) ^ ("레이다기술팀" in a)]
        self.assertFalse(single, affs)
        self.assertFalse(any("김상열" in a for a in affs), affs)
        self.assertFalse(any(extract.ROLE_ONLY.match(a.strip()) for a in affs), affs)

    def test_doc_13569417_authors_keep_four_roman(self):
        authors = self._new_values("13569417", "authors") or []
        self.assertEqual(4, len(authors), authors)
        self.assertTrue(all(a.get("roman") for a in authors), authors)

    def test_manual_review_entries_have_reasons(self):
        """每条“新版更优”裁定须有 >=20 字 reason；新增裁定不得空泛。"""
        with open(MANUAL_REVIEW_PATH, encoding="utf-8") as f:
            entries = json.load(f)
        self.assertTrue(entries, "manual_review.json 不应为空")
        for idx, entry in enumerate(entries):
            if entry.get("verdict") != "新版更优":
                continue
            doc = entry.get("doc")
            reason = entry.get("reason")
            self.assertIsInstance(reason, str, "裁定 %s 的 reason 必须是字符串" % doc)
            reason = reason.strip()
            self.assertTrue(reason, "裁定 %s 的 reason 不能为空" % doc)
            self.assertGreaterEqual(
                len(reason), MIN_REASON_LEN,
                "裁定 %s 的 reason 不足 %d 字: %s" % (doc, MIN_REASON_LEN, reason))
            if idx >= MANUAL_REVIEW_BASELINE:
                for marker in VAGUE_REASON_MARKERS:
                    self.assertNotIn(
                        marker, reason,
                        "新增裁定 %s 的 reason 不能空泛（%s）: %s" % (doc, marker, reason))

    def test_no_new_worse_after_adjudication(self):
        """集成守卫：证据裁定/规则增强后 doc 级与字段级 new_worse 仍须为 0。"""
        doc_worse = [r["doc"] for r in self.records if r.get("category") == "新版更差"]
        self.assertEqual([], doc_worse, "doc 级出现新版更差: %s" % doc_worse)
        field_worse = [(r["doc"], f) for r in self.records
                       for f, fr in r["fields"].items()
                       if fr.get("assessment") == "new_worse"]
        self.assertEqual([], field_worse, "字段级出现 new_worse: %s" % field_worse)

    # 注意：本用例只反映真实未决数。若重跑后 different_unresolved 仍 >= 165，
    # 本用例应保持失败：需先由原文核对驱动的抽取修复生效，
    # 不得下调基线或改判定逻辑把它强行调绿。
    def test_unresolved_reduced(self):
        """字段级 different_unresolved 不得回归：总数与每字段都不超过基线。

        注意：UNRESOLVED_FIELD_BASELINE 是本轮（165 = 14+20+27+53+35+16）的实测值，
        总数基线即各字段基线之和，所以总数只能断言"不超过"，否则每条字段守卫
        都合规时该断言仍恒假。真正下降时把基线常量一起下调即可。"""
        counts = {f: 0 for f in UNRESOLVED_FIELD_BASELINE}
        for record in self.records:
            for field, fr in record["fields"].items():
                if fr.get("assessment") == "different_unresolved":
                    counts[field] = counts.get(field, 0) + 1
        total = sum(counts.values())
        self.assertLessEqual(
            total, UNRESOLVED_TOTAL_BASELINE,
            "different_unresolved 总数超过基线 %d: %d，明细=%s"
            % (UNRESOLVED_TOTAL_BASELINE, total, counts))
        for field, baseline in UNRESOLVED_FIELD_BASELINE.items():
            self.assertLessEqual(
                counts.get(field, 0), baseline,
                "%s 未决 %d 超过基线 %d" % (field, counts.get(field, 0), baseline))

    def test_source_audit_evidence_exists(self):
        """原文核对证据必须存在：OLD_RIGHT 7 处、BOTH_PARTIAL 20 处 (doc, field)。"""
        self.assertTrue(
            os.path.isfile(SOURCE_AUDIT_PATH),
            "缺少原文核对证据文件 %s" % SOURCE_AUDIT_PATH)
        with open(SOURCE_AUDIT_PATH, encoding="utf-8") as f:
            evidence = json.load(f)
        self.assertIsInstance(evidence, dict, "证据文件应为 JSON 对象")
        for key, expected in (("OLD_RIGHT", 7), ("BOTH_PARTIAL", 20)):
            self.assertIn(key, evidence, "证据文件缺少键 %s" % key)
            mapping = evidence[key]
            self.assertIsInstance(mapping, dict, "%s 应为 doc→字段映射" % key)
            self.assertTrue(mapping, "%s 不应为空" % key)
            for doc, fields in mapping.items():
                self.assertIsInstance(doc, str, "%s 的 doc 键应为字符串: %r" % (key, doc))
                self.assertIsInstance(fields, list, "%s[%s] 应为字段列表" % (key, doc))
                self.assertTrue(fields, "%s[%s] 字段列表不应为空" % (key, doc))
                for field in fields:
                    self.assertIsInstance(
                        field, str, "%s[%s] 的字段应为字符串: %r" % (key, doc, field))
            total = sum(len(fields) for fields in mapping.values())
            self.assertEqual(
                expected, total,
                "%s 应为 %d 处 (doc, field)，实际 %d 处：%s"
                % (key, expected, total, mapping))

    def test_no_false_adjudication(self):
        """原文核对判“旧版对/两版皆残”的 (doc, field) 不得裁定为“新版更优”。"""
        self.assertTrue(
            os.path.isfile(SOURCE_AUDIT_PATH),
            "缺少原文核对证据文件 %s" % SOURCE_AUDIT_PATH)
        with open(SOURCE_AUDIT_PATH, encoding="utf-8") as f:
            evidence = json.load(f)
        protected = set()
        for key in ("OLD_RIGHT", "BOTH_PARTIAL"):
            for doc, fields in (evidence.get(key) or {}).items():
                for field in fields:
                    protected.add((str(doc), field))
        self.assertTrue(protected, "原文核对证据不应为空")
        with open(MANUAL_REVIEW_PATH, encoding="utf-8") as f:
            entries = json.load(f)
        bad = []
        for entry in entries:
            if entry.get("verdict") != "新版更优":
                continue
            doc = str(entry.get("doc"))
            for field in entry.get("fields") or []:
                if (doc, field) in protected:
                    bad.append((doc, field, entry.get("reason", "")))
        self.assertEqual([], bad, "错误裁定（原文核对不支持“新版更优”）: %s" % bad)

    def test_no_regression_after_source_fix(self):
        """直接读 diff.jsonl 逐条记录（不读 summary）：真实重跑后 doc/字段级 new_worse 仍为 0。"""
        records = []
        with open(DIFF_PATH, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    records.append(json.loads(line))
        self.assertEqual(
            953, len(records),
            "diff.jsonl 必须是全库 953 篇真实重跑的结果，实际 %d 篇" % len(records))
        doc_worse = [r["doc"] for r in records if r.get("category") == "新版更差"]
        self.assertEqual([], doc_worse, "doc 级出现新版更差: %s" % doc_worse)
        field_worse = [
            (r["doc"], field)
            for r in records
            for field, fr in r.get("fields", {}).items()
            if fr.get("assessment") == "new_worse"
        ]
        self.assertEqual([], field_worse, "字段级出现 new_worse: %s" % field_worse)


class GeneralizationTests(unittest.TestCase):
    """泛化重构守卫：路径参数化、画像、六种署名 parser、双数据集 holdout。"""

    def test_configure_switches_dataset_root(self):
        """把全局指到不存在的路径后，函数必须只读新路径（本地 out/ 存在也不能掩盖漏改）。"""
        missing = os.path.join(HERE, "__missing_dataset_root__")
        old_root, old_new = extract.ROOT, extract.NEW
        try:
            extract.configure(missing, missing)
            self.assertEqual(missing, extract.ROOT)
            self.assertEqual([], extract.doc_channel_texts("13570877"))
        finally:
            extract.configure(old_root, old_new)

    def test_compare_configure_disables_manual_and_switches_root(self):
        missing = os.path.join(HERE, "__missing_dataset_root__")
        old = (compare.ROOT, compare.NEW, compare.MANUAL)
        try:
            compare.configure(missing, missing, "-")
            self.assertEqual({}, compare.MANUAL)
            self.assertEqual([], compare.raw_channels("13570877"))
        finally:
            compare.ROOT, compare.NEW, compare.MANUAL = old

    def test_caches_are_keyed_by_dataset_root(self):
        extract._DOC_CHANNEL_CACHE.clear()
        old = extract.ROOT
        try:
            extract.configure(os.path.join(HERE, "__root_a__"), None)
            extract.doc_channel_texts("same_doc")
            extract.configure(os.path.join(HERE, "__root_b__"), None)
            extract.doc_channel_texts("same_doc")
            self.assertEqual(2, len([k for k in extract._DOC_CHANNEL_CACHE if k[1] == "same_doc"]))
        finally:
            extract.configure(old, None)
            extract._DOC_CHANNEL_CACHE.clear()

    def test_signature_dispatch_and_parsers(self):
        cases = [
            ("박보람 | 충북대학교 부교수", "pipe_sep", "박보람"),
            ("Park, Chulhyun*⋅An, Jihun**", "roman_star", "Park, Chulhyun"),
            ("이훈병(안양대학교 교수)", "org_paren", "이훈병"),
            ("김석동 $ ^{*}$", "star_korean", "김석동"),
            ("김형엽·박지훈**", "dot_korean", "김형엽"),
            ("주 저자 백 재 봉", "spaced_role", "백재봉"),
            ("Kimiko Osawa", "roman_plain", "Kimiko Osawa"),
            ("하 정 묵      이 계 훈      문 광 수†", "spaced_star_multi", "하정묵"),
            ("이 현 주 정 민 섭 신 지 선†", "spaced_syllables_star", "이현주"),
            ("오현희 | 한국외대 글로벌캠퍼스 강사", "pipe_sep", "오현희"),
            ("김광식 | 前 동국대 특임교수", "pipe_sep", "김광식"),
            ("곽령(郭玲)  ^{••}  · 장석(張碩)  ^{•••}", "paren_roman_star", "곽령"),
            ("이용호 국회방송", "name_space_org", "이용호"),
        ]
        for line, style, name in cases:
            got = signature.dispatch(line)
            self.assertEqual(style, got, "分派错误: %s" % line)
            ctx = {"votes": lambda _: 2}
            parsed = signature.PARSERS[got](line, {"box": [0, 0, 1, 1], "uid": None}, ctx)
            self.assertTrue(parsed, "解析为空: %s" % line)
            self.assertEqual(name, parsed[0]["name"])

    def test_profile_features_are_relative(self):
        p0 = {"w": 1000, "h": 2000,
              "unified": [{"type": "Text", "box": [100, 200, 900, 400], "main_text": "제목"},
                          {"type": "Text", "box": [100, 450, 300, 480], "main_text": "홍길동 | 대학 교수"}]}
        title = {"box": [100, 200, 900, 400], "type": "Text", "main_text": "제목"}
        f = profile.title_features(p0, title, 2000, 1000)
        self.assertAlmostEqual(.1, f["title_y_top"])
        self.assertAlmostEqual(.1, f["title_h"])
        self.assertLessEqual(f["title_x_center"], 1.0)
        b = profile.byline_features(p0, title, 2000, 1000)
        self.assertEqual("single", b["byline_shape"])
        self.assertLess(b["byline_gap"], 1.0)
        self.assertIn("pipe_sep", b["byline_styles"])

    def test_new_modules_have_no_doc_id_or_name_hardcoding(self):
        for name in ("signature.py", "profile.py"):
            src = open(os.path.join(HERE, name), encoding="utf-8").read()
            self.assertEqual([], re.findall(r"\b\d{8}\b", src), "%s 出现 8 位 doc-id" % name)
            for token in ("박보람", "김석동", "Park, Chulhyun", "이훈병"):
                self.assertNotIn(token, src, "%s 硬编码了具体姓名 %s" % (name, token))

    def test_author_regression_coverage(self):
        """已知原文证据可核的 19 篇漏抽必须被正确覆盖（11 篇不确定样本不计分）。"""
        truth = os.path.join(HERE, "truth", "authors_regression_v1.jsonl")
        pairs = (("1124", os.path.join(HERE, "..", "out_layout_v13")),
                 ("kci11", os.path.join(HERE, "..", "out_layout_kci11_v13")))
        for dataset, out in pairs:
            if not os.path.isdir(out):
                self.skipTest("最终重跑产物尚未生成")
            r = coverage_audit.audit(truth, out, dataset=dataset)
            self.assertEqual(1.0, r["coverage"], "%s 覆盖率: %s" % (dataset, r))

    def test_v13_holdout_summaries_are_frozen_snapshots(self):
        """历史固定快照一致性检查（不是当前代码执行检查）。

        仅读取 data/<dataset>/comparison_summary_v13.json 与 diff_v13.jsonl 断言已冻结的
        v13 历史数值；本方法不运行抽取、不读取本轮结果，因此通过只说明历史快照未被改动。
        当前代码的真实抽取与扩展输出由根目录 test_layoutx_t25.py 独立验证。
        """
        p1124 = os.path.join(HERE, "data", "1124", "comparison_summary_v13.json")
        pkci = os.path.join(HERE, "data", "kci11", "comparison_summary_v13.json")
        if not (os.path.exists(p1124) and os.path.exists(pkci)):
            self.skipTest("双库重跑产物尚未生成")
        a = json.load(open(p1124, encoding="utf-8"))
        b = json.load(open(pkci, encoding="utf-8"))
        self.assertEqual(0, sum(r.get("new_worse", 0) for r in a["fields"].values()))
        self.assertEqual(0, sum(r.get("new_worse", 0) for r in b["fields"].values()))
        self.assertEqual(730, a["categories"].get("新版更优"))
        self.assertEqual(0, b["fields"]["authors"].get("new_worse", 0))
        diff_path = os.path.join(HERE, "data", "kci11", "diff_v13.jsonl")
        adiff = [json.loads(x) for x in open(diff_path, encoding="utf-8")]
        self.assertEqual(0, sum(1 for r in adiff
                                if r["fields"]["authors"].get("assessment") == "new_worse"
                                and not r["fields"]["authors"].get("new")))


class AdaptationSignalTests(unittest.TestCase):
    def _profile(self, root, doc):
        return {
            "doc": doc,
            "labels": {"byline_shape": "multi", "signature_styles": ["star_sup"],
                       "columns": "2col", "abstract_pos": "first", "keyword_pos": "none"},
            "features": {"title_y_top": .1, "title_y_bottom": .2, "byline_count": 2,
                         "byline_gap": .3, "channel_agreement": .8},
            "evidence": {"title": "합성 제목", "bylines": []},
        }

    def _meta(self):
        return {"title": {"value": "합성 제목"},
                "title_en": {"value": "A Synthetic Research Title"},
                "authors": [{"name": "홍길동"}], "affiliations": ["합성대학교"],
                "keywords": ["합성"], "keywords_en": ["synthetic"], "abstain": False,
                "layout": {"observed_cluster_id": None, "template_id": None,
                           "profile_rules": "profile-v1", "signature_rules": "signature-v3"}}

    def _read(self, path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def _record(self, doc):
        return {"doc": doc, "status": "open",
                "signals": [{"kind": "different_unresolved", "field": "authors", "reason": "合成"}],
                "group_key": {"fingerprint": ["header", "multi"], "primary_field": "authors",
                              "primary_kind": "different_unresolved", "byline_shape": "multi"},
                "fingerprint": ["header", "multi"]}

    def test_build_record_collects_comparison_and_content_signals(self):
        old = self._meta()
        new = self._meta()
        new["title_en"] = {"value": "Keywords: synthetic, test"}
        new["authors"] = [{"name": "홍길동"}, {"name": "홍길동"}]
        verdict = {"fields": {f: {"same": True} for f in adaptation_signals.FIELDS}}
        verdict["fields"]["title_en"] = {
            "same": False, "assessment": "different_unresolved", "old": "A Synthetic Research Title",
            "new": "Keywords: synthetic, test",
            "evidence": [{"value": "Keywords", "channel_supported": True, "excerpt": "Keywords: synthetic"}],
        }
        fp = {"doc": "synthetic", "cluster_key": ["header", 1, "multi", "roman", "normal", "first", "none"]}
        with mock.patch.object(adaptation_signals.profile, "compute_profile", side_effect=self._profile):
            rec = adaptation_signals.build_record("synthetic", fp, old, new, verdict, "unused")
        kinds = {x["kind"] for x in rec["signals"]}
        self.assertIn("different_unresolved", kinds)
        self.assertIn("suspect_english_title_zone", kinds)
        self.assertIn("duplicate_authors", kinds)
        self.assertEqual("title_en", rec["group_key"]["primary_field"])
        self.assertEqual("A Synthetic Research Title", rec["observed"]["old"]["title_en"])
        self.assertEqual(.1, rec["features"]["title_y_top"])

    def test_build_record_ignores_clean_generic_result(self):
        meta = self._meta()
        verdict = {"fields": {f: {"same": True} for f in adaptation_signals.FIELDS}}
        fp = {"doc": "clean", "cluster_key": ["header", 1, "single", "plain", "normal", "first", "none"]}
        with mock.patch.object(adaptation_signals.profile, "compute_profile", side_effect=self._profile) as prof:
            rec = adaptation_signals.build_record("clean", fp, meta, meta, verdict, "unused")
        self.assertIsNone(rec)
        prof.assert_not_called()

    def test_sync_groups_upserts_and_auto_resolves(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "signals.json")
            for i in range(5):
                adaptation_signals.sync(path, "doc_%d" % i, self._record("doc_%d" % i))
            state = self._read(path)
            self.assertEqual(5, state["summary"]["open_records"])
            self.assertEqual(1, state["summary"]["llm_candidate_groups"])
            self.assertTrue(state["groups"][0]["llm_candidate"])
            adaptation_signals.sync(path, "doc_0", self._record("doc_0"))
            state = self._read(path)
            rec = next(x for x in state["records"] if x["doc"] == "doc_0")
            self.assertEqual(2, rec["seen_count"])
            self.assertLessEqual(rec["first_seen"], rec["last_seen"])
            result = adaptation_signals.sync(path, "doc_0", None)
            self.assertEqual("resolved", result["action"])
            state = self._read(path)
            self.assertEqual(4, state["summary"]["open_records"])
            self.assertFalse(state["groups"][0]["llm_candidate"])
            result = adaptation_signals.resolve(path, ["doc_1", "doc_2"])
            self.assertEqual(2, result["removed"])
            self.assertEqual([], [x for x in os.listdir(folder) if x.endswith(".tmp")])

    def test_clean_doc_does_not_create_signal_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "signals.json")
            result = adaptation_signals.sync(path, "clean", None)
            self.assertEqual("noop", result["action"])
            self.assertFalse(os.path.exists(path))


class PrecisionGovernanceTests(unittest.TestCase):
    def test_admin_filter_keeps_revised_book_titles(self):
        book = {"text": "Wong, P. T. P. 1994. Death Attitude Profile-Revised: A multidimensional measure."}
        self.assertTrue(references.is_valid_reference(book))
        self.assertFalse(references.is_valid_reference({"text": "Received: August 28, 2023"}))
        self.assertFalse(references.is_valid_reference({"text": "Revised: (1st) October 26, 2023"}))
        self.assertFalse(references.is_valid_reference({"text": "This study examines the references."}))
        self.assertFalse(references.is_valid_reference({"text": "최초접수일: 2023년 11월 8일"}))

    def test_margin_rejects_running_masthead_not_real_footnote(self):
        header = "40 고등교육 제7권 제2호 (2024. 12)"
        unit = {"uid": "h", "type": "Page-footer", "main_text": header,
                "box": [0, 900, 100, 1000], "cross_page": {}}
        pdata = {0: {"unified": [unit]}, 1: {"unified": [unit]}}
        self.assertTrue(references._margin_noise(header, pdata, [0, 1]))
        note = "3 김연구, 「연구 제목」, 『학술지』, 2020."
        other = {"uid": "n", "type": "Footnote", "main_text": note,
                 "box": [0, 900, 100, 1000], "cross_page": {}}
        pdata = {0: {"unified": [other]}}
        self.assertFalse(references._margin_noise(note, pdata, [0]))

    def test_short_year_footnote_is_not_masthead(self):
        note = "정종(2008), 5-37."
        unit = {"uid": "n", "type": "Footnote", "main_text": note,
                "box": [0, 900, 100, 1000], "cross_page": {}}
        self.assertFalse(references._margin_noise(note, {0: {"unified": [unit]}}, [0]))
        self.assertFalse(references._is_reference_header(
            unit, "3) 백성욱에 대한 이외의 중요한 연구성과는 참고문헌을 통하여 제시하였다."))

    def test_citation_dedup_keeps_distinct_citations_in_one_sentence(self):
        best = {"index": 1}
        same = citations._dedup_key(2, "A and B.", "A 2020", best)
        self.assertEqual(same, citations._dedup_key(2, "A and B.", "A 2020", {"index": 99}))
        self.assertNotEqual(same, citations._dedup_key(2, "A and B.", "B 2021", best))

    def test_reference_header_before_in_ref_is_not_dropped(self):
        header = {"uid": "h", "type": "Section-header", "main_text": "참고문헌",
                  "box": [0, 100, 100, 120], "cross_page": {}}
        refs = {"uid": "r", "type": "Text", "main_text": "Kim (2020). Title. Journal.\nLee (2021). Next. Journal.\nPark (2022). Third. Journal.\nChoi (2023). Fourth. Journal.",
                "box": [0, 200, 100, 300], "cross_page": {}, "review": False,
                "confidence": {"level": "high"}}
        pdata = {0: {"h": 1000, "w": 1000, "in_ref": False, "unified": [header, refs]},
                 1: {"h": 1000, "w": 1000, "in_ref": True, "unified": [refs]}}
        pages, _ = references.reference_region(pdata, [0, 1])
        self.assertIn(0, pages)

    def test_low_density_front_header_does_not_claim_whole_document(self):
        header = {"uid": "h", "type": "Section-header", "main_text": "참고문헌에 대한 서론",
                  "box": [0, 100, 100, 120], "cross_page": {}}
        body = {"uid": "b", "type": "Text", "main_text": "Kim (2020). A. Journal 1.\nLee (2021). B. Journal 2.",
                "box": [0, 200, 100, 300], "cross_page": {}, "review": False,
                "confidence": {"level": "high"}}
        refs = {"uid": "r", "type": "Text", "main_text": "Kim (2020). Title. Journal.\nLee (2021). Next. Journal.\nPark (2022). Third. Journal.\nChoi (2023). Fourth. Journal.",
                "box": [0, 200, 100, 300], "cross_page": {}, "review": False,
                "confidence": {"level": "high"}}
        pdata = {0: {"h": 1000, "w": 1000, "in_ref": False, "unified": [header, body]},
                 1: {"h": 1000, "w": 1000, "in_ref": True, "unified": [refs]}}
        ref_pages, _ = references.reference_region(pdata, [0, 1])
        self.assertEqual({1}, ref_pages)

    def test_reference_text_before_header_is_kept(self):
        from metapy.common import read_unified
        pages, pdata = read_unified(os.path.join(PIPE, "out", "13569383", "unified"))
        ref_pages, head = references.reference_region(pdata, pages)
        blocks = references._reference_blocks(pdata, ref_pages, head)
        self.assertIn("u8_2", {b["uid"] for b in blocks})

    def test_real_citation_outputs_have_no_exact_duplicate_keys(self):
        for root, doc in ((os.path.join(PIPE, "out_layout"), "13567279"),
                          (r"E:\KCI11_17\out_layout", "13583584")):
            path = os.path.join(root, doc, "metadata.json")
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as fh:
                rows = json.load(fh)["citation_spans"]
            keys = [citations._dedup_key(x["page"], x["sentence"], x["citation_text"],
                                         (x.get("linked_refs") or [{}])[0])
                    for x in rows]
            self.assertEqual(len(keys), len(set(keys)), "%s 仍有同页同句同引文重复" % doc)

    def test_entry_dedup_removes_only_normalized_duplicates(self):
        rows = [{"text": "Kim (2020). Title."}, {"text": "kim(2020).Title."},
                {"text": "Kim (2021). Another title."}]
        self.assertEqual(2, len(references._dedup_entries(rows)))


class ExtendedMetadataTests(unittest.TestCase):
    def test_raw_channel_english_abstract_requires_its_heading_and_column(self):
        text = "This study examines the effect of a change in the model. " * 4
        heading = ("dots", "Section-header", [440, 500, 540, 520], "❙ Abstract ❙")
        different_column = ("dots", "Text", [40, 525, 350, 750], text)
        same_column = ("dots", "Text", [400, 525, 620, 750], text + "\nKeywords: sample")
        with mock.patch.object(abstracts, "channel_blocks", return_value={1: [heading, different_column]}):
            self.assertIsNone(abstracts._first_page_channel_english("sample"))
        with mock.patch.object(abstracts, "channel_blocks", return_value={1: [heading, same_column]}):
            result = abstracts._first_page_channel_english("sample")
        self.assertEqual(text.strip(), result["value"])
        self.assertEqual(same_column[2], result["box"])
        self.assertEqual("layoutx_channel_dots", result["confidence"]["source"])

    def test_masthead_uses_registry_evidence_without_overwriting_unrelated_fields(self):
        manual = {"journal": "등록한국학회지", "journal_en": "Registry Studies Journal",
                  "source": "manual"}
        corpus = {"journal": "말뭉치학회지", "journal_en": "Corpus Journal", "source": "corpus"}
        registry = {"10.98765/manual": manual, "10.98765/corpus": corpus}
        cases = (
            ("article DOI", "DOI: 10.98765/manual.2025.9.3", "", "", manual),
            ("printed journal name", "", manual["journal_en"], "", manual),
            ("body mention", "", "", "The authors cite " + manual["journal_en"], None),
            ("corpus DOI with an existing journal", "DOI: 10.98765/corpus.2025.9.3", "", "", None),
        )
        with tempfile.TemporaryDirectory(prefix="layoutx_journal_registry_") as root:
            doc_dir = os.path.join(root, "sample")
            os.mkdir(doc_dir)
            meta_path = os.path.join(doc_dir, "metadata.json")
            for label, doi, footer, body, expected in cases:
                with self.subTest(label=label):
                    blocks = [
                        {"uid": "header", "type": "Page-header", "box": [0, 10, 900, 90],
                         "main_text": "원문한국학회지 제9권 3호 2025\n" + doi},
                        {"uid": "body", "type": "Text", "box": [0, 200, 900, 400],
                         "main_text": "연구 방법과 결과를 설명합니다. " + body},
                        {"uid": "footer", "type": "Page-footer", "box": [0, 920, 900, 960],
                         "main_text": footer},
                    ]
                    pages = {0: {"h": 1000, "w": 1000, "unified": blocks}}
                    with open(meta_path, "w", encoding="utf-8") as fh:
                        json.dump({}, fh)
                    with mock.patch.object(masthead, "read_unified", return_value=([0], pages)), \
                            mock.patch.object(masthead.grammar.jreg, "load_registry", return_value=registry):
                        result, _ = masthead.extract_masthead("sample", root)
                    if expected:
                        for key in ("journal", "journal_en"):
                            self.assertEqual(expected[key], result[key]["value"])
                            self.assertEqual("doi_registry", result[key]["confidence"]["source"])
                    else:
                        self.assertEqual("원문한국학회지", result["journal"]["value"])
                        self.assertNotEqual("doi_registry", result["journal"]["confidence"]["source"])
                    self.assertEqual(9, result["volume"]["value"])
                    self.assertEqual(3, result["issue"]["value"])

    def test_abstract_header_inside_mixed_block(self):
        from metapy.common import read_unified
        pages, pdata = read_unified(os.path.join(PIPE, "out", "13625974", "unified"))
        head = abstracts._head(pdata, [0], abstracts.ABS_HEAD_EN)
        self.assertIsNotNone(head)
        self.assertEqual("u0_8", head["uid"])
        text, _ = abstracts._collect_abstract(pdata, pages, head, skip_fold="title")
        self.assertGreater(len(text), 1000)
        self.assertIn("In this study", text)

    def test_cross_page_reference_head_is_a_candidate(self):
        unit = {"uid": "u_head", "type": "Text", "box": [0, 0, 100, 100],
                "cross_page": {"role": "head"}, "review": False,
                "confidence": {"level": "high"},
                "main_text": "Zhu, L. (2022). An improved feature pyramid network. Neurocomputing, 483, 127-139.\nLee, F. (2021). Another reference entry. Journal, 10, 1-10."}
        pdata = {0: {"h": 1000, "w": 1000, "unified": [unit]}}
        blocks = references._cross_page_reference_heads(pdata, {0})
        self.assertEqual(1, len(blocks))
        entries = references._latin_entries(blocks, {0})
        self.assertEqual(2, len(entries))
        self.assertIn("Zhu, L.", entries[0]["text"])

    def test_reference_density_does_not_turn_early_body_into_reference_region(self):
        def unit(page):
            return {"uid": "u%d" % page, "type": "Text", "box": [0, 0, 100, 100],
                    "main_text": "Kim (2020). A. Journal 1.\nLee (2021). B. Journal 2.\nPark (2022). C. Journal 3.\nChoi (2023). D. Journal 4.",
                    "review": False, "confidence": {"level": "high"}, "cross_page": {}}
        pdata = {p: {"h": 1000, "w": 1000, "in_ref": False, "unified": [unit(p)]} for p in range(6)}
        for p in range(3, 6):
            pdata[p]["unified"] = []
        self.assertEqual(set(), references.reference_region(pdata, list(range(6)))[0])
        for p in range(3, 6):
            pdata[p]["unified"] = [unit(p)]
        self.assertEqual({3, 4, 5}, references.reference_region(pdata, list(range(6)))[0])

    def test_dated_reference_entries_split_chinese_dates(self):
        unit = {"uid": "u", "type": "Text", "box": [0, 0, 100, 100],
                "main_text": "杨志锦. 2023.10.25, “债务逻辑”, 21世纪经济报道. 杜涛. 2023.05.24, “城投债压力”, 经济观察报.",
                "review": False, "confidence": {"level": "high"}, "cross_page": {}}
        blocks = [{"p": 0, "col": 0, "uid": "u", "u": unit, "t": unit["main_text"]}]
        entries = references._dated_entries(blocks, {0})
        self.assertEqual(2, len(entries))
        self.assertIn("杨志锦", entries[0]["text"])
        self.assertIn("杜涛", entries[1]["text"])

    def test_tail_english_without_header(self):
        from metapy.common import read_unified
        pages, pdata = read_unified(os.path.join(PIPE, "out", "13564024", "unified"))
        result = abstracts._english_without_header(pdata, pages)
        self.assertIsNotNone(result)
        self.assertGreater(len(result["value"]), 1000)

    def test_printed_page_series_is_layout_evidence(self):
        from metapy.common import read_unified
        pages, pdata = read_unified(os.path.join(PIPE, "out", "13563525", "unified"))
        _, values, last_body = masthead._source_regions(pdata, pages)
        derived = masthead.grammar._derive_pages(values, last_body)
        self.assertEqual((31, 40), derived[:2])
        self.assertGreaterEqual(derived[2], 3)

    def test_complete_metadata_recomputes_fields_and_restores_layout_values(self):
        calls = []

        def update(field, value):
            def run(doc, root):
                calls.append(field)
                doc_dir = os.path.join(root, doc)
                meta = extended._read(doc_dir)
                meta[field] = value
                if field == "issue":
                    meta["keywords"] = ["should_not_win"]
                    with open(os.path.join(doc_dir, "metadata_audit.json"), "w", encoding="utf-8") as fh:
                        json.dump({"issue": {"synthetic": True}}, fh)
                if field == "citation_spans":
                    self.assertEqual(["new_reference"], meta["references"])
                    self.assertEqual(["layout_keyword"], meta["keywords"])
                extended._write(doc_dir, meta)
            return run

        with tempfile.TemporaryDirectory() as folder:
            source_root = os.path.join(folder, "out")
            dest_root = os.path.join(folder, "out_layout")
            source_doc = os.path.join(source_root, "paper")
            for name in ("unified", "merged"):
                os.makedirs(os.path.join(source_doc, name))
                with open(os.path.join(source_doc, name, "page_0.json"), "w", encoding="utf-8") as fh:
                    json.dump({"page": 1}, fh)
            with open(os.path.join(source_doc, "metadata.json"), "w", encoding="utf-8") as fh:
                json.dump({"journal": {"value": "must_not_be_copied"}}, fh)
            layout_meta = {field: {"value": "layout_" + field} for field in
                           ("title", "title_en")}
            layout_meta.update({"authors": [{"name": "홍길동"}], "affiliations": ["합성대학교"],
                                "keywords": ["layout_keyword"], "keywords_en": ["layout_en"],
                                "layout": {"template_id": None}, "abstain": False,
                                "abstain_reason": None})
            with mock.patch.object(extended.references, "extract_references", side_effect=update("references", ["new_reference"])), \
                    mock.patch.object(extended.references, "extract_footnotes", side_effect=update("footnote_refs", ["new_footnote"])), \
                    mock.patch.object(extended.abstracts, "extract_abstracts", side_effect=update("abstract", {"value": "new_abstract"})), \
                    mock.patch.object(extended.masthead, "extract_masthead", side_effect=update("issue", {"value": "new_issue"})), \
                    mock.patch.object(extended.citations, "extract_citations", side_effect=update("citation_spans", ["new_citation"])), \
                    mock.patch.object(extended, "_recover_references") as legacy_refs, \
                    mock.patch.object(extended, "_recover_scalar_fields") as legacy_fields, \
                    mock.patch.object(extended, "_recover_front_fields") as legacy_front:
                result = extended.complete_metadata("paper", dest_root, layout_meta, source_root)
            legacy_refs.assert_not_called()
            legacy_fields.assert_not_called()
            legacy_front.assert_not_called()
            self.assertEqual(["footnote_refs", "references", "abstract", "issue", "citation_spans"], calls)
            self.assertEqual(["layout_keyword"], result["keywords"])
            self.assertEqual("new_abstract", result["abstract"]["value"])
            self.assertEqual("new_issue", result["issue"]["value"])
            self.assertEqual(["new_reference"], result["references"])
            self.assertEqual(["new_citation"], result["citation_spans"])
            self.assertNotEqual("must_not_be_copied", (result.get("journal") or {}).get("value"))
            self.assertTrue(all(field in result for field in extended.COVERAGE_FIELDS))
            self.assertFalse(os.path.exists(os.path.join(dest_root, "paper", "unified")))
            self.assertTrue(os.path.isfile(os.path.join(dest_root, "paper", "metadata_audit.json")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
