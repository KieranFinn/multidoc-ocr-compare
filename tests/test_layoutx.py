"""Portable layoutx regression tests using synthetic inputs and versioned fixtures."""

import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(PIPE, "layoutx")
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
import profile
import signature
import hybrid

MANUAL_REVIEW_PATH = os.path.join(HERE, "manual_review.json")
SOURCE_AUDIT_PATH = os.path.join(PIPE, "tests", "fixtures", "layoutx", "source_audit_results.json")
EXTRACT_PATH = os.path.join(HERE, "extract.py")
COMPARE_PATH = os.path.join(HERE, "compare.py")

# “继续完善”守卫基线。manual_review 当前 32 条；超出部分视为新增裁定。
MANUAL_REVIEW_BASELINE = 32
MIN_REASON_LEN = 20
VAGUE_REASON_MARKERS = ("人工判定更好", "人工判定较优", "人工复核更优", "人工认为更好")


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

    def test_source_review_carries_only_when_its_page_still_matches(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source"
            work = Path(folder) / "work"
            source.mkdir()
            page = work / "unified" / "page_0.json"
            page.parent.mkdir(parents=True)
            page.write_bytes(b'{"unified":[]}')
            reviewed = {"value": "Reviewed title"}
            extended.save_audit(str(source), {"source_review": {
                "doc": "paper",
                "pages": {"0": hashlib.sha256(page.read_bytes()).hexdigest()},
                "fields": {"title": reviewed},
            }})
            meta = {"doc": "paper", "title": {"value": "Extracted title"}}
            extended._apply_source_review(meta, str(source), str(work))
            self.assertEqual(reviewed, meta["title"])
            self.assertIn("source_review", extended.load_audit(str(work)))

            page.write_bytes(b'{"unified":[{}]}')
            meta["title"] = {"value": "New extraction"}
            extended._apply_source_review(meta, str(source), str(work))
            self.assertEqual({"value": "New extraction"}, meta["title"])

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

    def test_title_strips_paired_emphasis_ending_in_digits(self):
        self.assertEqual(
            extract.strip_title("Reading *Kim Ji-yeong Lahir Tahun 1982* from Perspective of Feminist Translation"),
            "Reading Kim Ji-yeong Lahir Tahun 1982 from Perspective of Feminist Translation",
        )

    def test_english_subtitle_uses_the_actual_title_page(self):
        title = "Psychophysiological Effects of Ganhwa Seon Intensive Practice:"
        subtitle = "Based on EEG Indices and the Korean Mindful Attention Awareness Scale (K-MAAS)"
        with tempfile.TemporaryDirectory() as doc_dir:
            unified = Path(doc_dir) / "unified"
            unified.mkdir()
            for page, blocks in ((1, ["An Unrelated English Article Title"]),
                                 (3, [title, subtitle])):
                rows = [{"uid": "u%d_%d" % (page, i), "type": "Section-header" if i == 0 else "Text",
                         "box": [100, 200 + i * 60, 800, 240 + i * 60], "main_text": text}
                        for i, text in enumerate(blocks)]
                (unified / ("page_%d.json" % (page - 1))).write_text(
                    json.dumps({"unified": rows}), encoding="utf-8")
            self.assertEqual(title, extract.front._join_en_subtitle(title, doc_dir))
            self.assertEqual(title + " " + subtitle,
                             extract.front._join_en_subtitle(title, doc_dir, title_page=3))

            (unified / "page_2.json").write_text(json.dumps({"unified": [{
                "uid": "u3_0", "type": "Section-header", "box": [100, 200, 800, 240],
                "main_text": title}]}), encoding="utf-8")
            extended = title + " An Extension Found Only in a Channel"
            (Path(doc_dir) / "merged.json").write_text(json.dumps({"page_data": [{
                "page": 3, "channels": {"mineru": [{"text": extended}]}}]}), encoding="utf-8")
            self.assertEqual(title, extract.front._join_en_subtitle(
                title, doc_dir, title_page=3, toc_fallback=False))

    def test_english_title_prefix_requires_channel_support(self):
        current = "Confucian Ethics and the Shift from Control to Communal Harmony"
        page = {"page": 9, "unified": [{
            "uid": "u8_3", "type": "Section-header", "box": [90, 240, 590, 300],
            "main_text": "Reimagining Military Cities\n" + current,
        }]}
        with mock.patch.object(extract, "english_channel_support", return_value=2):
            text, unit = extract.english_title_prefix_candidate([page], current, "paper")
            self.assertEqual("Reimagining Military Cities " + current, text)
            self.assertEqual(9, unit["page"])
        with mock.patch.object(extract, "english_channel_support", return_value=1):
            self.assertIsNone(extract.english_title_prefix_candidate([page], current, "paper"))
        page["unified"][0]["main_text"] = "군사적 질서에서 공동체적 조화로\n" + current
        with mock.patch.object(extract, "english_channel_support", return_value=2):
            self.assertIsNone(extract.english_title_prefix_candidate([page], current, "paper"))
        page["unified"][0]["main_text"] = "KEYWORDS\n" + current
        with mock.patch.object(extract, "english_channel_support", return_value=2):
            self.assertIsNone(extract.english_title_prefix_candidate([page], current, "paper"))

    def test_prefix_layout_matcher_is_fingerprint_based(self):
        approved = ("header", 1, "multi", "roman", "normal", "tail", "none", "noissn", "2col")
        other = ("header", 2, "single", "roman", "normal", "first", "none", "noissn", "1col")
        self.assertTrue(extract._prefix_matcher({"fp": {"cluster_key": approved}}))
        self.assertTrue(extract._prefix_matcher({"fp": {"cluster_key": other}}))
        self.assertFalse(extract._prefix_matcher({"fp": {"cluster_key": ("other",)}}))
        self.assertFalse(extract._prefix_matcher({}))

    def test_hybrid_dispatch_prefers_specialized_and_supports_ab_disable(self):
        rule = "test.title_en.specialized"
        hybrid.register(rule, "title_en", lambda ctx: ctx["hit"], lambda ctx: "specialized")
        try:
            value, selected, attempts = hybrid.dispatch("title_en", {"hit": True}, lambda: "generic")
            self.assertEqual(("specialized", rule), (value, selected))
            self.assertIn(rule, attempts)
            hybrid.configure([rule])
            value, selected, attempts = hybrid.dispatch("title_en", {"hit": True}, lambda: "generic")
            self.assertEqual(("generic", None), (value, selected))
            self.assertNotIn(rule, attempts)
        finally:
            hybrid.unregister(rule)
            hybrid.configure()

    def test_hybrid_dispatch_falls_back_when_candidate_is_rejected(self):
        rule = "test.title_en.rejected"
        hybrid.register(rule, "title_en", lambda ctx: True, lambda ctx: None)
        try:
            value, selected, attempts = hybrid.dispatch("title_en", {}, lambda: "generic")
            self.assertEqual(("generic", None), (value, selected))
            self.assertIn(rule, attempts)
        finally:
            hybrid.unregister(rule)

    def test_multiline_english_title_does_not_become_author(self):
        title = "Reimagining Military Cities Confucian Ethics and the Shift from Control to Communal Harmony"
        page = {"page": 9, "h": 1754, "w": 1241, "unified": [{
            "uid": "u8_3", "type": "Section-header", "box": [90, 240, 590, 360],
            "main_text": "Reimagining Military Cities\n"
                         "Confucian Ethics and the Shift from Control to Communal Harmony\n"
                         "Jung, Du-Ho | Gyeongsang National University",
        }]}
        evidence = extract.tail_byline_evidence([page], {"value": title})
        self.assertEqual(["Jung, Du-Ho"], evidence["names"])
        self.assertEqual("u8_3", evidence["title_uid"])

    def test_title_line_break_is_not_a_byline(self):
        title = "Architecture for Rapid Establishing Defense Cloud Deployment via Commercial Infrastructure"
        self.assertEqual(title, extract.strip_english_byline(title, "paper"))

    def test_english_title_support_ignores_emphasis_markup(self):
        old = "Reading *Kim Ji-yeong Lahir Tahun 1982* from Perspective of Feminist Translation"
        new = "Reading Kim Ji-yeong Lahir Tahun 1982 from Perspective of Feminist Translation"
        with mock.patch.object(extract, "prior_metadata", return_value={"title_en": {"value": old}}), \
                mock.patch.object(extract, "doc_channel_texts", return_value=[("dots", old), ("paddle", new)]):
            self.assertEqual(new, extract.conservative_title_en("paper", new))

    def test_format_equivalent_candidate_cannot_add_markup_noise(self):
        old = "Comparison of Security Policies between the Trump and Biden Governments toward China"
        with mock.patch.object(extract, "prior_metadata", return_value={"title_en": {"value": old}}):
            for new in (old + " $ ^{*} $", old + "-"):
                with self.subTest(new=new):
                    self.assertEqual(old, extract.conservative_title_en("paper", new))

    def test_abstract_fallback_accepts_only_a_title_shaped_replacement(self):
        old = "This study " + "examines the evidence and its implications. " * 12
        title = "A Study on Scent Marketing Experiences of Performing Arts Audiences"
        reference = "Lonely: A Study of Youth. International Journal of Research 19(21), 13805."
        with mock.patch.object(extract, "prior_metadata", return_value={"title_en": {"value": old}}):
            self.assertEqual(title, extract.conservative_title_en("paper", title))
            self.assertEqual(old, extract.conservative_title_en("paper", reference))

    def test_unmarked_capitalized_tail_is_not_assumed_to_be_a_byline(self):
        title = "A Study of Narrative Methods in Modern Korean Literature Shin Seung Bok"
        self.assertEqual(title, extract.strip_english_byline(title, "paper"))
        marked = "A Study of Narrative Methods in Modern Korean Literature Kim, Ji-Hoon · Park, Seo-Yeon (Yonsei University)"
        self.assertEqual("A Study of Narrative Methods in Modern Korean Literature",
                         extract.strip_english_byline(marked, "paper"))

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

    def test_roman_byline_detection_accepts_names_not_titles(self):
        self.assertTrue(extract.roman_byline_text(
            "Seondong Heo $ ^{*} $, Hwaseong Lee $ ^{**} $, Moosung Park $ ^{***} $"))
        self.assertTrue(extract.roman_byline_text("Shin Seung Bok"))
        self.assertTrue(extract.roman_byline_text(
            "Pang, Min Kyu (National Museum of World Writing Systems)"))
        self.assertFalse(extract.roman_byline_text(
            "CAN Intrusion Detection Model Using Transformer"))
        self.assertFalse(extract.roman_byline_text("Online Platforms"))
        self.assertFalse(extract.roman_byline_text(
            "Architecture for Rapid Establishing Defense Cloud Deployment"))
        self.assertTrue(extract.english_affiliation_text(
            "Department of Psychology, Seoul National University, Ph. D. Candidate"))
        self.assertFalse(extract.english_affiliation_text(
            "CAN Intrusion Detection Model Using Transformer"))

    def test_tail_abstract_title_requires_independent_title_byline_and_abstract(self):
        candidate = {"uid": "u16_1", "type": "Section-header"}
        pages = [{"unified": [
            candidate,
            {"uid": "u16_2", "type": "Text",
             "main_text": "Jaewan Seo $ ^{*} $, Changseon Lee $ ^{**} $"},
            {"uid": "u16_3", "type": "Section-header", "main_text": "Abstract"},
        ]}]
        self.assertTrue(extract.tail_abstract_title_context(pages, candidate))

    def test_tail_abstract_title_rejects_missing_byline_or_other_section(self):
        candidate = {"uid": "u16_1", "type": "Section-header"}
        without_byline = [{"unified": [
            candidate,
            {"uid": "u16_3", "type": "Section-header", "main_text": "Abstract"},
        ]}]
        other_section = [{"unified": [
            candidate,
            {"uid": "u16_2", "type": "Section-header", "main_text": "2. Methods"},
            {"uid": "u16_3", "type": "Section-header", "main_text": "Abstract"},
        ]}]
        self.assertFalse(extract.tail_abstract_title_context(without_byline, candidate))
        self.assertFalse(extract.tail_abstract_title_context(other_section, candidate))

    def test_tail_abstract_title_rejects_prose_and_non_header(self):
        candidate = {"uid": "u16_1", "type": "Section-header"}
        prose = [{"unified": [
            candidate,
            {"uid": "u16_2", "type": "Text",
             "main_text": "This paper analyzes binary diff tools."},
            {"uid": "u16_3", "type": "Section-header", "main_text": "Abstract"},
        ]}]
        self.assertFalse(extract.tail_abstract_title_context(prose, candidate))
        self.assertFalse(extract.tail_abstract_title_context(prose, {
            "uid": "u16_1", "type": "Text"}))


class VersionedFixtureTests(unittest.TestCase):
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
            with open(os.path.join(HERE, name), encoding="utf-8") as fh:
                src = fh.read()
            self.assertEqual([], re.findall(r"\b\d{8}\b", src), "%s 出现 8 位 doc-id" % name)
            for token in ("박보람", "김석동", "Park, Chulhyun", "이훈병"):
                self.assertNotIn(token, src, "%s 硬编码了具体姓名 %s" % (name, token))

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

    def test_entry_dedup_removes_only_normalized_duplicates(self):
        rows = [{"text": "Kim (2020). Title."}, {"text": "kim(2020).Title."},
                {"text": "Kim (2021). Another title."}]
        self.assertEqual(2, len(references._dedup_entries(rows)))


class ExtendedMetadataTests(unittest.TestCase):
    def test_raw_editorial_dates_need_article_intake_and_acceptance(self):
        grammar = masthead.grammar
        self.assertEqual(2025, grammar._editorial_note_year([
            "투고일자 : 2025.03.05. 심사완료일자 : 2025.03.31. 게재확정일자 : 2025.04.07."]))
        self.assertEqual(2024, grammar._editorial_note_year([
            "본 논문은 2024년 07월 21일에 투고 완료되어 2024년 08월 02일 심사 완료하고,",
            "2024년 08월 09일에 게재를 확정하였음."]))
        self.assertIsNone(grammar._editorial_note_year(["게재확정일: 2025.08.16."]))

    def test_short_journal_logo_requires_two_reads_for_untyped_text(self):
        source = [(0, "doi", "https://doi.org/10.23086/trans.2025.19.02")]
        initial = lambda: {"journal": {"value": None}, "volume": {"value": 19}}
        reads = [("mineru", "Text", [], "trans-\n19"), ("dots", "Text", [], "trans- 19")]
        candidate = initial()
        with mock.patch.object(masthead, "channel_blocks", return_value={1: reads}):
            masthead._channel_doi_masthead("sample", candidate, source)
        self.assertEqual("trans-", candidate["journal"]["value"])
        candidate = initial()
        with mock.patch.object(masthead, "channel_blocks", return_value={1: reads[:1]}):
            masthead._channel_doi_masthead("sample", candidate, source)
        self.assertIsNone(candidate["journal"]["value"])

    def test_issue_imprint_requires_publisher_identity_and_date(self):
        grammar = masthead.grammar
        imprint = ("<table><tr><td>중소기업정책연구 (Journal of SME Policy)</td>"
                   "<td>2023년 제8권/제3호(겨울호)</td></tr></table>")
        publisher = "발행처: 중소벤처기업연구원\n발행인: 홍길동\n발행일: 2023년 12월 31일"
        result = grammar.extract([], 5, set())
        with mock.patch.object(masthead, "channel_blocks",
                               return_value={5: [("dots", "Table", [], imprint)]}):
            masthead._apply_channel_imprint("sample", result, list(range(5)))
        self.assertIsNone(result["volume"]["value"])
        with mock.patch.object(masthead, "channel_blocks",
                               return_value={5: [("dots", "Table", [], imprint), ("dots", "Text", [], publisher)]}):
            masthead._apply_channel_imprint("sample", result, list(range(5)))
        self.assertEqual(("중소기업정책연구", 2023, 8, 3),
                         tuple(result[key]["value"] for key in ("journal", "year", "volume", "issue")))

    def test_plain_numbered_byline_requires_two_channels_under_title(self):
        title = {"box": [10, 90, 900, 140]}
        mineru = {"cat": "Text", "box": [100, 178, 300, 200], "text": "이동운1) · 임아주2)"}
        dots = dict(mineru, text="이동운1) ‧ 임아주2)")
        self.assertFalse(signature.first_page_numbered_byline({"mineru": [mineru]}, title, 1000))
        parsed = signature.first_page_numbered_byline({"mineru": [mineru], "dots": [dots]}, title, 1000)
        self.assertEqual([("이동운", ["1"]), ("임아주", ["2"])],
                         [(author["name"], author["markers"]) for author in parsed])

    def test_english_front_abstract_can_cross_into_keyword_page(self):
        prose = "This paper investigates how the authors relate public policy to social change. " * 5
        head = [("mineru", "Section-header", [0, 20, 100, 30], "영어 국문 이중 언어 제목입니다"),
                ("mineru", "Section-header", [0, 34, 100, 44], "Community practice and social change"),
                ("mineru", "Text", [0, 50, 100, 60], "Hye Jin Kim"),
                ("mineru", "Text", [0, 70, 100, 95], prose)]
        tail = [("mineru", "Text", [0, 20, 100, 30], "The discussion ends here."),
                ("mineru", "Text", [0, 35, 100, 43], "Keywords: policy, practice")]
        meta = {"authors": [{"name": "Kim, Hye Jin"}]}
        with mock.patch.object(abstracts, "channel_blocks", return_value={1: head, 2: tail}):
            abstract = abstracts._bilingual_front_abstract("sample", meta)
            self.assertTrue(abstract["value"].endswith("The discussion ends here."))
            self.assertNotIn("Keywords:", abstract["value"])
        with mock.patch.object(abstracts, "channel_blocks", return_value={1: head, 2: tail[:1]}):
            self.assertIsNone(abstracts._bilingual_front_abstract("sample", meta))

    def test_doi_year_ignores_numbered_law_in_body_text(self):
        grammar = masthead.grammar
        printed = [(0, "header", "한국연구 2024 제16권")]
        body = (8, None, "8 국어기본법 [시행 2022.1.18] [법률 제18761호, 2022.1.18, 일부개정]")
        doi = (0, "doi", "https://doi.org/10.12345/krs.2024..16.4")
        result = grammar.extract(printed, 14, set())
        grammar._apply_doi_series(result, printed + [body, doi], printed_source=printed)
        self.assertEqual(2024, result["year"]["value"])

    def test_printed_nlm_year_overrides_doi_registration_year(self):
        grammar = masthead.grammar
        printed = (0, "header", "Pediatr Emerg Med J 2025;12(2):62-72")
        doi = (0, "doi", "https://doi.org/10.22470/pemj.2024.01074 pISSN: 2383-4897")
        result = grammar.extract([doi, printed], 11, set())
        self.assertEqual(2024, result["year"]["value"])
        grammar._apply_doi_series(result, [doi, printed], printed_source=[printed])
        self.assertEqual(2025, result["year"]["value"])

    def test_printed_page_series_beats_body_range_but_not_header_range(self):
        grammar = masthead.grammar
        page_numbers = {page: 109 + page for page in range(12)}
        derived = grammar._derive_pages(page_numbers)
        for page, kind, y, expected in (
                (4, "Text", 905, "109-120"), (0, "Page-header", 45, "42-45")):
            with self.subTest(kind=kind):
                unit = {"uid": "range", "type": kind, "box": [0, y, 80, y + 30],
                        "main_text": "42-45"}
                pdata = {page: {"h": 1000, "unified": [unit]}}
                source = [(page, "range", unit["main_text"])]
                result = grammar.extract(source, 12, set())
                masthead._prefer_page_series(result, derived, page_numbers, source, pdata)
                self.assertEqual(expected, result["pages"]["value"])

    def test_raw_folios_need_unique_multi_page_support(self):
        blocks = {page: [("mineru", "Page-footer", [], f"- {264 + page} -"),
                         ("dots", "Footnote", [], str(101 + page))]
                  for page in range(1, 5)}
        with mock.patch.object(masthead, "channel_blocks", return_value=blocks):
            self.assertEqual((265, 268, 4, 265), masthead._channel_page_series("sample", range(4), 3))
            self.assertIsNone(masthead._channel_page_series("sample", range(10), 9))
        for page in blocks:
            blocks[page].append(("paddle", "Page-number", [], str(9 + page)))
        with mock.patch.object(masthead, "channel_blocks", return_value=blocks):
            self.assertIsNone(masthead._channel_page_series("sample", range(4), 3))

    def test_issue_label_outweighs_duplicated_doi_volume(self):
        grammar = masthead.grammar
        source = [(0, "header", "『인문과 예술』 제18호 2025. 6."),
                  (0, "doi", "https://doi.org/10.35442/hna.2025.18.295")]
        result = grammar.extract(source, 20, set())
        masthead._resolve_equal_issue_numbers(result, source)
        self.assertEqual(18, result["issue"]["value"])
        self.assertIsNone(result["volume"]["value"])

    def test_raw_printed_issue_tuple_requires_consistent_header(self):
        grammar = masthead.grammar
        line = "Academy of Asian Business Review Vol. 10, No. 2. DECEMBER 2024"
        raw_header = ("mineru", "Page-footer", [], line)
        conflicting = ("dots", "Page-footer", [], line.replace("No. 2", "No. 3"))
        for rows, expected in (([raw_header], (2024, 10, 2)),
                               ([raw_header, conflicting], (None, None, None)),
                               ([("mineru", "Footnote", [], line)], (None, None, None))):
            with self.subTest(rows=rows):
                result = grammar.extract([], 1, set())
                with mock.patch.object(masthead, "channel_blocks", return_value={1: rows}):
                    masthead._channel_issue_fields("sample", result)
                self.assertEqual(expected, tuple(result[k]["value"] for k in ("year", "volume", "issue")))

    def test_printed_journal_boundary_requires_independent_header(self):
        cases = [
            ("지역문화학회지역문화논집", None, "지역문화학회지역문화논집 제12권 제2호",
             "지역문화논집", None),
            ("사회운동연구 motologie", "Journal of",
             "사회운동연구 Journal of motologie 2025, Vol. 11, No. 2",
             "사회운동연구", "Journal of motologie"),
        ]
        for journal, english, line, expected, expected_en in cases:
            for other_page in (0, 1):
                with self.subTest(journal=journal, other_page=other_page):
                    fields = {"journal": {"value": journal, "uid": "h0"},
                              "journal_en": {"value": english, "uid": "h0"}}
                    rows = [(0, "h0", "Page-header", line),
                            (other_page, "h1", "Page-header", expected + (" 제 12권 2호" if english else " 12권 2호"))]
                    masthead._correct_journal_name_boundary(fields, rows)
                    self.assertEqual(expected if other_page else journal, fields["journal"]["value"])
                    self.assertEqual(expected_en if other_page else english, fields["journal_en"]["value"])

    def test_bibliographic_text_anchor_needs_top_position(self):
        for y1 in (160, 440):
            with self.subTest(y1=y1):
                pdata = {
                    0: {"h": 1000, "unified": [{"type": "Text", "uid": "h0", "box": [0, y1, 500, y1+20],
                         "main_text": "문화교육연구 Journal of culture 2025, Vol. 11, No. 2"}]},
                    1: {"unified": [{"type": "Page-header", "uid": "h1",
                                     "main_text": "문화교육연구 11권 2호"}]},
                }
                r = {"journal": {"value": "문화교육연구 culture", "uid": "h0"},
                     "journal_en": {"value": "Journal of", "uid": "h0"}}
                masthead._correct_printed_journal(r, pdata, [0, 1], {})
                self.assertEqual("문화교육연구" if y1 == 160 else "문화교육연구 culture",
                                 r["journal"]["value"])

    def test_repeated_bibliographic_separator_is_not_part_of_journal(self):
        issue = masthead.grammar
        self.assertEqual(("미디어와 인격권", None),
                         issue._jname_from_line("2 미디어와 인격권 ■ 제11권 ■ 제2호 ■ 2025"))
        self.assertEqual(("미디어와 인격권 ■", None),
                         issue._jname_from_line("2 미디어와 인격권 ■ 제11권 제2호"))

    def test_printed_masthead_repairs_article_and_note_candidates(self):
        cases = [
            ("사회적 관계와 지역 공동체 변화", "사회적 관계와 지역 공동체 변화의 함의",
             None, [(0, "u0", "Page-header", "지역사회연구"),
                    (1, "u1", "Page-header", "사회적 관계와 지역 공동체 변화"),
                    (2, "u2", "Page-header", "지역사회연구")], "지역사회연구"),
            ("교재 unit 4", "다른 연구의 제목", "u2",
             [(0, "u0", "Page-header", "Language Review Vol. 6, No. 1 Summer 2024"),
              (1, "u1", "Page-header", "Language Review Vol. 6, No. 1 Summer 2024"),
              (1, "u2", "Page-footer", "1 교재 unit 4 pp. 81-83 쪽 일부를 인용함")], "Language Review"),
        ]
        for name, title, uid, rows, expected in cases:
            with self.subTest(name=name):
                pages = {}
                for page, anchor, kind, text in rows:
                    pages.setdefault(page, {"unified": []})["unified"].append(
                        {"uid": anchor, "type": kind, "main_text": text})
                r = {"journal": {"value": name, "uid": uid}, "journal_en": {"value": None}}
                masthead._correct_printed_journal(r, pages, sorted(pages), {"title": {"value": title}})
                self.assertEqual(expected, r["journal"]["value"])

    def test_printed_bilingual_folio_requires_korean_masthead(self):
        for printed in ("교육과 사회", "다른 정상 학술지"):
            with self.subTest(printed=printed):
                pages = {
                    0: {"unified": [{"type": "Page-header", "uid": "u0", "main_text": printed}]},
                    1: {"unified": [{"type": "Page-number", "uid": "u1",
                                     "main_text": "78 | 교육과 사회 • Education and Society"}]},
                }
                full = "교육과 사회 • Education and Society"
                r = {"journal": {"value": full, "uid": "u1"}, "journal_en": {"value": None}}
                masthead._correct_printed_journal(r, pages, [0, 1], {})
                self.assertEqual("교육과 사회" if printed == "교육과 사회" else full, r["journal"]["value"])
                self.assertEqual("Education and Society" if printed == "교육과 사회" else None,
                                 r["journal_en"]["value"])

    def test_primary_printed_journal_resolves_glued_publisher_with_raw_support(self):
        prefix = "한국프랜차이즈학회"
        journal = "프랜차이징저널"
        box = [0, 120, 500, 140]
        fields = {"journal": {"value": prefix + journal, "uid": "u1"},
                  "journal_en": {"value": "Franchising Journal", "uid": "u2"}}
        rows = [
            ("mineru", "Page-header", box, "ISSN 2465-7735" + prefix + journal + " 제11권 제1호"),
            ("dots", "Page-header", box, journal + " 제11권 제1호"),
        ]
        with mock.patch.object(masthead, "channel_blocks", return_value={1: rows}):
            evidence = masthead._prefer_primary_printed_journal(
                fields, "sample", {0: {"h": 1000, "unified": []}}, [0], {}, set())
        self.assertEqual(journal, fields["journal"]["value"])
        self.assertEqual("Franchising Journal", fields["journal_en"]["value"])
        self.assertEqual((1, "dots", 2), (evidence["page"], evidence["channel"], evidence["support"]))

    def test_primary_printed_journal_rejects_running_article_and_author_names(self):
        front = [0, 120, 500, 140]
        rows = [
            (channel, "Page-header", front, text)
            for channel in ("mineru", "dots") for text in ("북한 사회 연구", "김지수·김권호·김종하")
        ]
        fields = {"journal": {"value": "Journal of North Korea Studies", "uid": "u1"}}
        with mock.patch.object(masthead, "channel_blocks", return_value={1: rows}):
            evidence = masthead._prefer_primary_printed_journal(
                fields, "sample", {0: {"h": 1000, "unified": []}}, [0], {}, set())
        self.assertIsNone(evidence)
        self.assertEqual("Journal of North Korea Studies", fields["journal"]["value"])

    def test_primary_printed_journal_requires_corroboration_to_remove_glued_article_type(self):
        front = [0, 120, 500, 140]
        name = "Pediatr Emerg Med J"
        citation = name + " 2025;12(2):78-82"
        for clean_channels in (1, 2):
            rows = [(channel, "Page-header", front, citation)
                    for channel in ("dots", "paddle")[:clean_channels]]
            rows.append(("mineru", "Page-header", front, "Case report" + citation))
            fields = {"journal": {"value": "Case report" + name, "uid": "u1"}}
            with mock.patch.object(masthead, "channel_blocks", return_value={1: rows}):
                evidence = masthead._prefer_primary_printed_journal(
                    fields, "sample", {0: {"h": 1000, "unified": []}}, [0], {}, set())
            self.assertEqual(name if clean_channels == 2 else "Case report" + name, fields["journal"]["value"])
            self.assertEqual("nlm_rubric" if clean_channels == 2 else None, evidence and evidence["cue"])

    def test_primary_printed_journal_replaces_short_article_title(self):
        rows = [(channel, "Page-header", [0, 20, 500, 50], "구성주의유아교육연구 제11권 제2호")
                for channel in ("mineru", "dots")]
        fields = {"journal": {"value": "순천만", "uid": None,
                              "confidence": {"level": "mid", "source": "running_header"}}}
        meta = {"title": {"value": "어린이 그림책 『순천만』 생태표현의 예술성 분석"}}
        with mock.patch.object(masthead, "channel_blocks", return_value={1: rows, 2: rows}):
            evidence = masthead._prefer_primary_printed_journal(
                fields, "sample", {0: {"h": 1000, "unified": []}, 1: {"h": 1000, "unified": []}},
                [0, 1], meta, set())
        self.assertEqual("구성주의유아교육연구", fields["journal"]["value"])
        self.assertEqual("citation", evidence["cue"])

    def test_primary_printed_journal_preserves_bilingual_current(self):
        printed = "문화와 정치 ∙ Culture and Politics"
        rows = [(channel, "Page-footer", [0, 950, 500, 980], printed)
                for channel in ("mineru", "dots")]
        fields = {"journal": {"value": printed, "uid": None,
                              "confidence": {"level": "mid", "source": "running_header"}}}
        with mock.patch.object(masthead, "channel_blocks", return_value={1: rows, 2: rows}):
            evidence = masthead._prefer_primary_printed_journal(
                fields, "sample", {0: {"h": 1000, "unified": []}, 1: {"h": 1000, "unified": []}},
                [0, 1], {}, set())
        self.assertIsNone(evidence)
        self.assertEqual(printed, fields["journal"]["value"])

    def test_primary_printed_journal_allows_article_about_the_journal(self):
        printed = "상담학연구: 사례 및 실제 Korean Journal of Counseling: Case Studies and Practice 2025, Vol. 10, No. 2"
        rows = [(channel, "Page-header", [0, 20, 900, 60], printed)
                for channel in ("mineru", "dots")]
        fields = {"journal": {"value": "한국상담학회", "uid": None,
                              "confidence": {"level": "mid", "source": "running_header"}}}
        meta = {"title": {"value": "「상담학연구: 사례 및 실제」의 발전 방향성 및 과제"}}
        with mock.patch.object(masthead, "channel_blocks", return_value={1: rows, 2: rows}):
            evidence = masthead._prefer_primary_printed_journal(
                fields, "sample", {0: {"h": 1000, "unified": []}, 1: {"h": 1000, "unified": []}},
                [0, 1], meta, set())
        self.assertEqual("상담학연구: 사례 및 실제", fields["journal"]["value"])
        self.assertEqual("citation", evidence["cue"])

    def test_doi_logo_replaces_article_title_with_printed_label(self):
        candidate = {"journal": {"value": "해리 포터", "uid": "u2",
                                 "confidence": {"level": "mid", "source": "regex"}},
                     "volume": {"value": 19}}
        source = [(0, "doi", "https://doi.org/10.23086/trans.2025.19.04")]
        meta = {"title": {"value": "『해리 포터』의 미디어 전환에 따른 주제 의식의 변화"}}
        reads = [("paddle", "Page-footer", [], "trans- 19")]
        with mock.patch.object(masthead, "channel_blocks", return_value={1: reads}):
            masthead._channel_doi_masthead("sample", candidate, source, meta)
        self.assertEqual("trans-", candidate["journal"]["value"])

    def test_month_fragment_uses_corroborated_english_masthead(self):
        result = {"journal": {"value": "April", "uid": "u0"},
                  "journal_en": {"value": "Journal of Real Estate Analysis"}}
        with mock.patch.object(masthead, "_strong_en_masthead",
                               return_value=("Journal of Real Estate Analysis", "u1", "high")):
            evidence = masthead._correct_month_journal_fragment(result, [], {}, [0], set(), "en")
        self.assertEqual("Journal of Real Estate Analysis", result["journal"]["value"])
        self.assertEqual("April", evidence["old"])

    def test_publication_rubric_does_not_win_running_journal(self):
        from metapy import issue
        source = [(p, None, label) for p in (0, 1, 2)
                  for label in ("일반논문", "특별기고", "■ 참고문헌", "S BY NC")]
        source.extend((p, None, "기록문화연구") for p in (0, 2))
        result = {"journal": {"value": "일반논문"}}
        self.assertTrue(issue._apply_running_journal(result, source, set()))
        self.assertEqual("기록문화연구", result["journal"]["value"])

    def test_failed_standalone_expansion_never_pre_writes_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, dest = root / "input", root / "experiment"
            fingerprints = root / "fingerprints.jsonl"
            fingerprints.write_text('{"doc":"existing"}\n{"doc":"new"}\n', encoding="utf-8")
            clusters = root / "clusters.json"
            clusters.write_text('{"cluster_list":[]}', encoding="utf-8")
            previous = dest / "existing" / "metadata.json"
            previous.parent.mkdir(parents=True)
            previous.write_bytes(b'{"old":true}')
            args = ["extract.py", "--root", str(source), "--out", str(dest),
                    "--clusters", str(clusters), "--fingerprints", str(fingerprints)]
            with mock.patch.object(extract, "ROOT", str(source)), \
                    mock.patch.object(extract, "NEW", str(dest)), \
                    mock.patch.object(signature, "DISABLED_RULES", set()), \
                    mock.patch.object(extract, "extract", side_effect=lambda fp, _clusters: fp), \
                    mock.patch.object(extended, "complete_metadata", side_effect=RuntimeError("failed")):
                for doc in ("existing", "new"):
                    with mock.patch.object(sys, "argv", args + ["--docs", doc]), \
                            self.assertRaisesRegex(RuntimeError, "failed"):
                        extract.main()
            self.assertEqual(previous.read_bytes(), b'{"old":true}')
            self.assertFalse((dest / "new" / "metadata.json").exists())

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

    def test_complete_metadata_recomputes_fields_and_restores_layout_values(self):
        calls = []

        def update(field, value):
            def run(doc, root, *, source_pdf=None):
                if field == "abstract":
                    self.assertEqual(os.path.join(folder, "uploads", doc + ".pdf"), source_pdf)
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


class TestNameParenOrgByline(unittest.TestCase):
    """KO-02a: '<姓名> (<机构>, <职称>)' 署名行必须抽出作者，反例不得误填。"""

    def setUp(self):
        self.ctx = {"votes": lambda s: 2}

    def test_english_name_paren_org(self):
        line = "Kim, Gi Su (Chinju National University of Education, Professor)"
        self.assertEqual(signature.dispatch(line), "name_paren_org")
        got = signature.parse_name_paren_org(line, {}, self.ctx)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["name"], "Kim, Gi Su")
        self.assertEqual(got[0]["affiliation"], "Chinju National University of Education")
        self.assertEqual(got[0]["role"], "Professor")

    def test_korean_spaced_name_paren_org(self):
        line = "박 지 영(수원대학교 특임교수)"
        self.assertEqual(signature.dispatch(line), "name_paren_org")
        got = signature.parse_name_paren_org(line, {}, self.ctx)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["name"], "박지영")
        self.assertEqual(got[0]["affiliation"], "수원대학교")
        self.assertEqual(got[0]["role"], "특임교수")

    def test_trailing_marker_kept_as_marker(self):
        line = "김 기 수(진주교육대학 교수)**"
        got = signature.parse_name_paren_org(line, {}, self.ctx)
        self.assertEqual(got[0]["name"], "김기수")
        self.assertEqual(got[0]["markers"], ["*", "*"])

    def test_submission_date_not_author(self):
        for line in ("논문투고일 2024. 2. 15. 심사요청일 2024. 4. 13.",
                     "* 이 논문은 2022년 교육부 지원을 받았음(NRF-2022S1A5)"):
            self.assertEqual(signature.parse_name_paren_org(line, {}, self.ctx), [])

    def test_title_with_paren_not_author(self):
        self.assertEqual(signature.parse_name_paren_org(
            "A Study on XX (Effects of Y)", {}, self.ctx), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
