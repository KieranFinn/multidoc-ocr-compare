# -*- coding: utf-8 -*-
"""OD-05b 尾页/首页英文署名补丁的落地回归测试。

由 .tmp_kci_odps/patch_tests.py 的 13 条合成用例迁入：直接 import 已落地的
layoutx.extract（不再依赖 .tmp 里的 patch 注入模块），另补 5 条针对本轮
三项修复的用例（学位/角色词拦截、first_names/legacy 保守回填、首位姓氏对齐）。

运行：python -B -m unittest tests.test_tail_roman_ext
"""
import os
import sys
import unittest

sys.dont_write_bytecode = True
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAYOUTX = os.path.join(PIPE, "layoutx")
for _path in (PIPE, LAYOUTX):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from layoutx import extract  # noqa: E402

TITLE = "A Study of Glocal Culture and Local Bakeries in Korea"
BODY = ("This study examines the cultural history of local bakeries and their "
        "changing social context in detail across three decades of fieldwork.")


def _unit(uid, text, box, kind="Text"):
    return {"uid": uid, "type": kind, "box": box, "main_text": text}


def _page(number, units, h=1000.0, w=1000.0):
    return {"page": number, "h": h, "w": w, "unified": units}


def _author(name="김지연", roman=None):
    return {"name": name, "markers": [], "affiliation": None, "role": None,
            "roman": roman, "uid": "u0_2", "box": [600, 200, 800, 230],
            "page": 1, "source": "layoutx_template",
            "evidence": {"line": name, "box": [600, 200, 800, 230]},
            "confidence": 0.7}


def _bind(ps, authors, title=TITLE):
    return extract.bind_tail_roman_byline(
        "doc", ps, {"value": title, "page": 1}, authors)


def _tail_case(byline, title=TITLE, page=10, with_abstract=True):
    """尾页：Abstract 头在英题之前(现有 _case 版式)，署名在英题之后。"""
    units = [
        _unit("u9_1", "Abstract", [100, 120, 240, 150], "Section-header"),
        _unit("u9_2", title, [200, 200, 900, 260], "Section-header"),
        _unit("u9_3", byline, [500, 300, 900, 350]),
    ]
    if with_abstract:
        units.append(_unit("u9_4", BODY, [100, 380, 900, 600]))
    return [_page(1, []), _page(page, units)]


def _structure_case(byline, tail_title, page=10, extra=None, head="Abstract"):
    """结构锚版式：独立英题 Section-header -> 署名 -> Abstract -> 正文。"""
    units = [
        _unit("u9_1", tail_title, [100, 100, 900, 150], "Section-header"),
        _unit("u9_2", byline, [100, 180, 900, 220]),
    ]
    units.extend(extra or [])
    units.append(_unit("u9_3", head, [100, 240, 900, 270], "Section-header"))
    units.append(_unit("u9_4", BODY, [100, 290, 900, 560]))
    return [_page(page, units)]


class PatchSynthesisTest(unittest.TestCase):
    """patch_tests.py 的 13 条合成用例（直接跑落地后的 layoutx.extract）。"""

    # 1) 首页(page<=1)英文 Abstract 区：韩英双语 + <sup> 上标 + 中点分隔。
    def test_front_page_abstract_bilingual_byline(self):
        units = [
            _unit("u1_0", "한국어 제목", [100, 80, 900, 120], "Section-header"),
            _unit("u1_1", TITLE, [100, 140, 900, 190], "Section-header"),
            _unit("u1_2", "김지훈<sup>*</sup>⋅최창규<sup>**</sup> "
                          "Kim, Ji-Hoon⋅ Choi, Chang-Gyu", [100, 210, 900, 250]),
            _unit("u1_3", "Abstract", [100, 270, 900, 300], "Section-header"),
            _unit("u1_4", BODY, [100, 320, 900, 600]),
            _unit("u1_5", "Keywords : bakeries, culture", [100, 620, 900, 650]),
        ]
        authors = [_author("김지훈"), _author("최창규")]
        got = _bind([_page(1, units)], authors)
        self.assertEqual(["Kim, Ji-Hoon", "Choi, Chang-Gyu"],
                         [a["roman"] for a in got])
        ev = got[0]["evidence"]["tail_byline"]
        self.assertEqual((1, "u1_2", "u1_1"), (ev["page"], ev["uid"], ev["title_uid"]))
        self.assertIn("김지훈", ev["line"])

    # 1b) 首页没有 Abstract/Keywords 锚 -> 一律弃权。
    def test_front_page_without_anchor_abstains(self):
        units = [
            _unit("u1_1", TITLE, [100, 140, 900, 190], "Section-header"),
            _unit("u1_2", "Jiyeon Kim", [100, 210, 900, 250]),
            _unit("u1_3", BODY, [100, 320, 900, 600]),
        ]
        got = _bind([_page(1, units)], [_author()])
        self.assertIsNone(got[0]["roman"])

    # 2) 尾页英题与 title_en 不完全一致 -> 结构锚替代纯折值匹配。
    def test_tail_mismatched_title_uses_structural_anchor(self):
        ps = _structure_case("Jaewan Seo $ ^{*} $, Changseon Lee $ ^{**} $",
                             "Glocal Bakeries and Local Culture in Korea")
        authors = [_author("서재완"), _author("이창선")]
        got = _bind(ps, authors)
        self.assertEqual(["Jaewan Seo", "Changseon Lee"],
                         [a["roman"] for a in got])
        self.assertEqual("u9_1", got[1]["evidence"]["tail_byline"]["title_uid"])

    # 2b) 结构锚缺失(Abstract 在英题之前、署名之后是正文) -> 仍不绑。
    def test_mismatched_title_without_structure_abstains(self):
        ps = _tail_case("Shin, Seong-Hwan | Chung-Ang University",
                        title="A Completely Different English Title")
        self.assertIsNone(_bind(ps, [_author()], title=TITLE)[0]["roman"])

    # 3) LaTeX $^{*}$ / <sup>*</sup> 上标星标多人。
    def test_latex_and_sup_star_multi_author(self):
        self.assertEqual(
            ["Seondong Heo", "Hwaseong Lee", "Moosung Park"],
            extract.tail_roman_names(
                "Seondong Heo $ ^{*} $, Hwaseong Lee $ ^{**} $, "
                "Moosung Park $ ^{***} $", allow_caps=True))
        ps = _tail_case("Heesung Yoo<sup>*</sup>, Eunsun Park<sup>**</sup>, "
                        "Sambeom Shin")
        got = _bind(ps, [_author("유희성"), _author("박은선"), _author("신삼범")])
        self.assertEqual(["Heesung Yoo", "Eunsun Park", "Sambeom Shin"],
                         [a["roman"] for a in got])

    # 4) 拆行姓名行 + 括号机构行(括号跨块未闭合)。
    def test_split_name_and_affiliation_blocks(self):
        ps = _structure_case(
            "Oh hyunhee (Lecturer,", TITLE,
            extra=[_unit("u9_2b", "Hankuk University of Foreign Studies, "
                                  "Global Campus)", [100, 215, 900, 245])])
        got = _bind(ps, [_author("오현희")])
        self.assertEqual("Oh hyunhee", got[0]["roman"])
        self.assertEqual("Oh hyunhee (Lecturer,",
                         got[0]["evidence"]["tail_byline"]["line"])

    # 4b) 同一块内多组 Name (Inst) Name (Inst)。
    def test_multiple_paren_affiliation_groups_in_one_block(self):
        got = _bind(_tail_case("Kim, Ok-Hee(Silla University) "
                               "Min, Woong-Ki(Mokwon University)"),
                    [_author("김옥희"), _author("민웅기")])
        self.assertEqual(["Kim, Ok-Hee", "Min, Woong-Ki"],
                         [a["roman"] for a in got])

    # 3/4 附加：全大写印刷姓名只在结构锚路径放行。
    def test_all_caps_roman_names(self):
        ps = _structure_case("FENG SHUANGYI·Kim Kyung Yee "
                             "(The Catholic University of korea)",
                             "Glocal Bakeries and Local Culture in Korea")
        got = _bind(ps, [_author("펑솽이"), _author("김경이")])
        self.assertEqual(["FENG SHUANGYI", "Kim Kyung Yee"],
                         [a["roman"] for a in got])

    # 5) 题名词 / 机构行 / 声明句 / 参考文献条目一律拒绝。
    def test_title_words_and_references_are_rejected(self):
        for bad in ("CAN Intrusion Detection Model Using Transformer",
                    "Malware Visualization Techniques and High-Performance "
                    "Classification / Anomaly Detection Models Yoonseop Lee",
                    "Youngduk Jang & Daekwon Son. 2020. "
                    "“Sino-DPRK Geopolitical Curse.” Pacific Focus 34 (1).",
                    "* Yongjin Sa is a PhD candidate at Seoul University. "
                    "His research interests include public administration."):
            with self.subTest(bad=bad[:40]):
                ps = _tail_case(bad)
                self.assertIsNone(_bind(ps, [_author()])[0]["roman"])
        self.assertEqual([], extract.tail_roman_names("A Study of Counseling"))
        self.assertEqual([], extract.tail_roman_names("University of Seoul"))

    # 5b) Abstract 头之后的署名不绑。
    def test_byline_after_abstract_or_keywords_abstains(self):
        units = [
            _unit("u9_1", TITLE, [100, 100, 900, 150], "Section-header"),
            _unit("u9_2", "Abstract", [100, 180, 900, 210], "Section-header"),
            _unit("u9_3", "Jiyeon Kim", [100, 220, 900, 250]),
            _unit("u9_4", BODY, [100, 270, 900, 540]),
        ]
        self.assertIsNone(_bind([_page(10, units)], [_author()])[0]["roman"])

    # 6) 已有 roman 不覆盖，也不写 tail_byline 证据。
    def test_existing_roman_is_never_overwritten(self):
        got = _bind(_tail_case("Shin, Seong-Hwan | Chung-Ang University"),
                    [_author(roman="SHIN SEONGHWAN")])
        self.assertEqual("SHIN SEONGHWAN", got[0]["roman"])
        self.assertNotIn("tail_byline", got[0]["evidence"])

    # 6b) 人数不符 / 同姓 / 同名仍弃权（对应现有守卫 G2）。
    def test_count_and_surname_guards_still_hold(self):
        self.assertIsNone(_bind(_tail_case("Jiyeon Kim (Hanyang Cyber University)"),
                                [_author("김지연"), _author("이자영")])[0]["roman"])
        got = _bind(_tail_case("Jiyeon Kim·Jayoung Kim (Hanyang Cyber University)"),
                    [_author("김지연"), _author("김자영")])
        self.assertEqual([None, None], [a["roman"] for a in got])

    # 7) 折值匹配旧路径不回归（test_layoutx.py:182 复刻）。
    def test_fold_path_multiline_title_byline(self):
        page = {"page": 9, "h": 1754, "w": 1241, "unified": [{
            "uid": "u8_3", "type": "Section-header", "box": [90, 240, 590, 360],
            "main_text": "Reimagining Military Cities\n"
                         "Confucian Ethics and the Shift from Control to Communal Harmony\n"
                         "Jung, Du-Ho | Gyeongsang National University",
        }]}
        ev = extract.tail_byline_evidence([page], {"value": (
            "Reimagining Military Cities Confucian Ethics and the Shift "
            "from Control to Communal Harmony")})
        self.assertEqual(["Jung, Du-Ho"], ev["names"])
        self.assertEqual("u8_3", ev["title_uid"])


class ThreeFixesTest(unittest.TestCase):
    """本轮三项修复的针对性用例。"""

    # 修复 1：_TAIL_ROLE_WORD 接入 _tail_bad_roman，含带空格的 Ph. D.
    def test_role_words_rejected_by_bad_roman_gate(self):
        for bad in ("Master's course", "Ph. D. Candidate", "Ph.D Candidate",
                    "PhD", "The Doctor's Course", "Doctoral Course",
                    "Research Fellow", "Candidate", "Lecturer", "Professor",
                    "Teacher", "Counselor", "Corresponding Author",
                    "First Author", "Lee, Chul Peace Foundation"):
            with self.subTest(bad=bad):
                self.assertTrue(extract._tail_bad_roman(bad), bad)
        for good in ("Kim, Min-Jeong", "Minkyoung Shin", "Eun Sul Lee",
                     "Seungho Jeong", "Yurim Jang", "Gyeshin Park"):
            with self.subTest(good=good):
                self.assertFalse(extract._tail_bad_roman(good), good)
        # Ph. D. 带空格时解析阶段的 _TAIL_ROLE 也能剥离
        self.assertEqual([], extract.tail_roman_names("Ph. D. Candidate"))

    # 修复 1（bind 层）：一行多作者里混入角色词时整篇弃权，不部分回填
    def test_role_word_in_byline_abstains_whole_doc(self):
        got = _bind(_tail_case("Yurim Jang\nMaster's course"),
                    [_author("장유림"), _author("변다니엘")])
        self.assertEqual([None, None], [a["roman"] for a in got])
        # 旧版机构/角色误抽同样弃权
        for bad in ("Lee, Chul Peace Foundation",
                    "Research Fellow, Hanyang Institute for Conflict Resolution"):
            with self.subTest(bad=bad[:30]):
                self.assertIsNone(_bind(_tail_case(bad), [_author()])[0]["roman"])

    # 修复 2：first_names 保守 fallback（多名跨行聚合 vs 单名 authors）
    def test_first_names_fallback_recovers_old_single_name(self):
        ev = extract.tail_byline_evidence(
            _tail_case("Minkyoung Shin\nHo Kim"), {"value": TITLE})
        self.assertEqual(["Minkyoung Shin", "Ho Kim"], ev["names"])
        self.assertEqual(["Minkyoung Shin"], ev["first_names"])
        got = _bind(_tail_case("Minkyoung Shin\nHo Kim"), [_author("신민경")])
        self.assertEqual("Minkyoung Shin", got[0]["roman"])
        self.assertEqual("u9_3", got[0]["evidence"]["tail_byline"]["uid"])

    # 修复 2（legacy）：聚合扫描完全未命中时退回旧版单名 fold 扫描
    def test_legacy_single_line_evidence_recovers_plain_name(self):
        got = _bind(_tail_case("Seungho Jeong\n(Caroline University)"),
                    [_author("정승호")])
        self.assertEqual("Seungho Jeong", got[0]["roman"])

    # 修复 3：conservative 首位姓氏对齐守卫
    def test_first_surname_alignment_guard(self):
        # 강동완 首位对 Bumsoo Kim -> 弃权
        got = _bind(_tail_case("Bumsoo Kim·DongWan Kang"),
                    [_author("강동완"), _author("김범수")])
        self.assertEqual([None, None], [a["roman"] for a in got])
        # 김민정 对 Kim, Min-Jeong（逗号形）/ Kim Min-Jeong（姓在前无逗号）-> 放行
        for byline, expected in (("Kim, Min-Jeong·Jayoung Lee", "Kim, Min-Jeong"),
                                 ("Kim Min-Jeong·Jayoung Lee", "Kim Min-Jeong")):
            with self.subTest(byline=byline):
                got = _bind(_tail_case(byline),
                            [_author("김민정"), _author("이자영")])
                self.assertEqual(expected, got[0]["roman"])
                self.assertEqual("Jayoung Lee", got[1]["roman"])
        # 语料确证的常见异写（Yim/You/Goo/Paik）不误伤正确署名
        for kname, byline in (("임영언", "Yim, Young-eon·Chang, Woo-Kwon"),
                              ("유효진", "You, Hyo Jin·Jang, Seck Jun"),
                              ("구혜경", "Goo, Hye Kyoung·Jung Su Hyun"),
                              ("백찬영", "Paik, Chan Young·Rhee, Byung Shik")):
            with self.subTest(kname=kname):
                got = _bind(_tail_case(byline), [_author(kname), _author("이자영")])
                self.assertEqual(byline.split("·")[0], got[0]["roman"])
        # 外文姓名 / 无法判定姓氏 -> 放行不拦
        got = _bind(_tail_case("Bumsoo Kim·Jayoung Lee"),
                    [_author("John Smith"), _author("이자영")])
        self.assertEqual(["Bumsoo Kim", "Jayoung Lee"], [a["roman"] for a in got])
        got = _bind(_tail_case("Kobayashi, Yoshiaki·Kyung, Jeihee"),
                    [_author("고바야시요시아키"), _author("경재희")])
        self.assertEqual("Kobayashi, Yoshiaki", got[0]["roman"])
        # 单名证据保持改动前口径，不触发守卫（现有 12 条守卫不变）
        got = _bind(_tail_case("Liu XiaoHan\n(Chungnam National University)"),
                    [_author("유소함")])
        self.assertEqual("Liu XiaoHan", got[0]["roman"])


if __name__ == "__main__":
    unittest.main()
