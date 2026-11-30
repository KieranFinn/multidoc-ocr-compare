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
另外 test_title_pollution_appended_person_names_is_new_worse 标记为
expectedFailure：基线已知缺口（题名追加人名被判 new_better），修复后应 XPASS。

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
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.dirname(HERE)
sys.path.insert(0, PIPE)
sys.path.insert(0, HERE)

import compare
import extract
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

    @unittest.expectedFailure
    def test_title_pollution_appended_person_names_is_new_worse(self):
        """新题名 = 旧题名 + “人名, 人名” 尾段应判 new_worse（基线缺口，修复后 XPASS）。"""
        old_title = "스팸 대응을 위한 성과지표 개선 방안 연구"
        new_title = old_title + " 조일형, 유진호"
        old = {"title": {"value": old_title}, "title_en": {"value": None}}
        new = {"title": {"value": new_title}, "title_en": {"value": None}}
        raws = [
            {"page": 1, "channel": "mineru", "text": old_title},
            {"page": 1, "channel": "dots", "text": old_title},
            {"page": 1, "channel": "paddle", "text": old_title + "\n조일형*,유진호**"},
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

    def test_two_dataset_holdout_summaries(self):
        """若双库重跑产物存在，则必须满足零退化与空作者下降（不存在时跳过，不作为只读预测）。"""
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
