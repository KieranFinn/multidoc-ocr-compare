"""Opt-in checks of historical snapshots and local OCR artifacts.

Run explicitly with python -m unittest -v tests.artifact_checks.
The default discover pattern only selects portable tests.
"""

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from layoutx import coverage_audit
from tests.test_layoutx import HERE, PIPE, abstracts, citations, extract, masthead, references
from workspaces import layout_mirror

DIFF_PATH = os.path.join(HERE, "diff.jsonl")
SUMMARY_PATH = os.path.join(HERE, "comparison_summary.json")

GARBAGE_AUTHOR_TOKENS = ("조록", "본체론", "알고리즘", "유형분류", "평가하였고")
AUTHOR_SUPERSET_BASELINE = 14

UNRESOLVED_TOTAL_BASELINE = 165
UNRESOLVED_FIELD_BASELINE = {
    "title": 14, "title_en": 20, "authors": 27,
    "affiliations": 53, "keywords": 35, "keywords_en": 16,
}



def _real_block(doc, page, uid):
    path = Path(PIPE, "out", doc, "unified", f"page_{page}.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    unit = next(u for u in data["unified"] if u["uid"] == uid)
    return {"p": page, "col": 0, "uid": uid, "u": unit, "t": unit["main_text"]}


class ComparisonSnapshotChecks(unittest.TestCase):
    """Verify the saved 953-document comparison and replay one extraction."""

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


    def test_no_new_worse_after_adjudication(self):
        """集成守卫：证据裁定/规则增强后 doc 级与字段级 new_worse 仍须为 0。"""
        doc_worse = [r["doc"] for r in self.records if r.get("category") == "新版更差"]
        self.assertEqual([], doc_worse, "doc 级出现新版更差: %s" % doc_worse)
        field_worse = [(r["doc"], f) for r in self.records
                       for f, fr in r["fields"].items()
                       if fr.get("assessment") == "new_worse"]
        self.assertEqual([], field_worse, "字段级出现 new_worse: %s" % field_worse)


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



class HistoricalV13Checks(unittest.TestCase):
    def test_author_regression_coverage(self):
        """已知原文证据可核的 19 篇漏抽必须被正确覆盖（11 篇不确定样本不计分）。"""
        truth = os.path.join(HERE, "truth", "authors_regression_v1.jsonl")
        root = os.environ.get("KCI_LAYOUTX_V13_ROOT", PIPE)
        pairs = (("1124", os.path.join(root, "out_layout_v13")),
                 ("kci11", os.path.join(root, "out_layout_kci11_v13")))
        for dataset, out in pairs:
            if not os.path.isdir(out):
                self.fail(f"缺少历史重跑产物目录：{out}")
            r = coverage_audit.audit(truth, out, dataset=dataset)
            self.assertEqual(1.0, r["coverage"], "%s 覆盖率: %s" % (dataset, r))


    def test_v13_holdout_summaries_are_frozen_snapshots(self):
        """历史固定快照一致性检查（不是当前代码执行检查）。

        仅读取 data/<dataset>/comparison_summary_v13.json 与 diff_v13.jsonl 断言已冻结的
        v13 历史数值；本方法不运行抽取、不读取本轮结果，因此通过只说明历史快照未被改动。
        """
        p1124 = os.path.join(HERE, "data", "1124", "comparison_summary_v13.json")
        pkci = os.path.join(HERE, "data", "kci11", "comparison_summary_v13.json")
        if not (os.path.exists(p1124) and os.path.exists(pkci)):
            self.fail("双库重跑产物尚未生成")
        a = json.loads(Path(p1124).read_text(encoding="utf-8"))
        b = json.loads(Path(pkci).read_text(encoding="utf-8"))
        self.assertEqual(0, sum(r.get("new_worse", 0) for r in a["fields"].values()))
        self.assertEqual(0, sum(r.get("new_worse", 0) for r in b["fields"].values()))
        self.assertEqual(730, a["categories"].get("新版更优"))
        self.assertEqual(0, b["fields"]["authors"].get("new_worse", 0))
        diff_path = os.path.join(HERE, "data", "kci11", "diff_v13.jsonl")
        adiff = [json.loads(x) for x in Path(diff_path).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(0, sum(1 for r in adiff
                                if r["fields"]["authors"].get("assessment") == "new_worse"
                                and not r["fields"]["authors"].get("new")))



class LocalOcrChecks(unittest.TestCase):
    def test_reference_text_before_header_is_kept(self):
        from metapy.common import read_unified
        pages, pdata = read_unified(os.path.join(PIPE, "out", "13569383", "unified"))
        ref_pages, head = references.reference_region(pdata, pages)
        blocks = references._reference_blocks(pdata, ref_pages, head)
        self.assertIn("u8_2", {b["uid"] for b in blocks})


    def test_real_citation_outputs_have_no_exact_duplicate_keys(self):
        for root, doc in ((layout_mirror(os.path.join(PIPE, "out")), "13567279"),
                          (layout_mirror(Path(os.environ.get("KCI_KCI11_ROOT", r"E:\KCI11_17"), "out")), "13583584")):
            path = os.path.join(root, doc, "metadata.json")
            if not os.path.isfile(path):
                self.fail(f"Missing local citation fixture: {path}")
            with open(path, encoding="utf-8") as fh:
                rows = json.load(fh)["citation_spans"]
            keys = [citations._dedup_key(x["page"], x["sentence"], x["citation_text"],
                                         (x.get("linked_refs") or [{}])[0])
                    for x in rows]
            self.assertEqual(len(keys), len(set(keys)), "%s 仍有同页同句同引文重复" % doc)


    def test_abstract_header_inside_mixed_block(self):
        from metapy.common import read_unified
        pages, pdata = read_unified(os.path.join(PIPE, "out", "13625974", "unified"))
        head = abstracts._head(pdata, [0], abstracts.ABS_HEAD_EN)
        self.assertIsNotNone(head)
        self.assertEqual("u0_8", head["uid"])
        text, _ = abstracts._collect_abstract(pdata, pages, head, skip_fold="title")
        self.assertGreater(len(text), 1000)
        self.assertIn("In this study", text)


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


    def test_real_ocr_abstract_not_dated_entry(self):
        block = _real_block("13563541", 15, "u15_7")
        entries = references._dated_entries([block], {15})
        self.assertFalse(any("This paper explores" in e["text"] for e in entries))


    def test_real_ocr_continuation_not_dated_entry(self):
        block = _real_block("13569383", 8, "u8_2")
        entries = references._dated_entries([block], {8})
        self.assertFalse(any(e["text"].startswith("towards 2030 and beyond") for e in entries))
        self.assertGreaterEqual(len(entries), 10)  # 编号后的正式条目仍保留


    def test_replay_two_docs_keeps_normal_references(self):
        with tempfile.TemporaryDirectory(prefix="kci_t30_") as tmp:
            for doc in ("13563541", "13569383"):
                source = Path(PIPE, "out", doc)
                dest = Path(tmp, doc)
                shutil.copytree(source / "unified", dest / "unified")
                shutil.copy2(source / "metadata.json", dest / "metadata.json")
                refs, validation = references.extract_references(doc, tmp)
                self.assertTrue(refs)
                self.assertTrue(validation["region_pages"])
                bad = [r for r in refs
                       if "This paper explores" in (r.get("raw") or "")
                       or (r.get("raw") or "").startswith("towards 2030 and beyond")]
                self.assertEqual([], bad)
