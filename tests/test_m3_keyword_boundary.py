import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from metapy.m3 import m3_doc
from unify import make_unified


class M3KeywordBoundaryTests(unittest.TestCase):
    def run_m3(self, tail, head, *, across_pages=False):
        def block(text, uid, y, page=1):
            channels = {
                channel: [{"text": text, "cat": "Text", "box": [100, y, 850, y + 30]}]
                for channel in ("mineru", "dots", "paddle")
            }
            return make_unified(channels, page, 1000, 1200, False, uid)

        left = block(tail, "u0_0", 300)
        left["divergence"]["kind"] = "xpage"
        if across_pages:
            pages = [[left], [block(head, "u1_0", 130, page=2)]]
        else:
            pages = [[left, block(head, "u0_1", 335)]]
        with tempfile.TemporaryDirectory() as out_root:
            folder = Path(out_root) / "doc" / "unified"
            folder.mkdir(parents=True)
            paths = [folder / f"page_{i}.json" for i in range(len(pages))]
            for path, blocks in zip(paths, pages):
                path.write_text(json.dumps({"w": 1000, "h": 1200, "unified": blocks}),
                                encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                audit = m3_doc("doc", out_root)
            blocks = [block for path in paths
                      for block in json.loads(path.read_text(encoding="utf-8"))["unified"]]
        return blocks, audit["actions"]

    def test_keyword_rows_are_not_joined_to_prose(self):
        head = "고구려 고분벽화를 포함한 고대 한국 미술을 구성하는 다양한 문화 요소가 있다."
        for tail in ("주제어 : 삼각 고임, 고구려, 유라시아, 트라키아, 고분",
                     "**핵심어** 고대 미술, 고구려",
                     "연구 목적과 결과를 정리하였다.\n주제어 : 문화, 고분,\n고구려"):
            with self.subTest(tail=tail):
                blocks, actions = self.run_m3(tail, head)
                self.assertEqual([block["main_text"] for block in blocks], [tail, head])
                self.assertFalse(any(action["type"] == "join_intra" for action in actions))

    def test_keyword_row_is_not_appended_to_prose(self):
        tail = "고구려 고분벽화를 포함한 고대 한국 미술을"
        head = "**주제어** 고분, 고대 한국 미술"
        blocks, actions = self.run_m3(tail, head)
        self.assertEqual([block["main_text"] for block in blocks], [tail, head])
        self.assertFalse(any(action["type"] == "join_intra" for action in actions))

    def test_keyword_row_is_not_joined_to_the_next_page(self):
        tail = "주제어 : 수희, 고려, 송원, 공연 문화, 비교 연구"
        head = "수희(水戲)는 강(江)과 같은 자연 공간에서 행해진 유희이다."
        blocks, actions = self.run_m3(tail, head, across_pages=True)
        self.assertEqual([block["main_text"] for block in blocks], [tail, head])
        self.assertFalse(any(action["type"] == "join" for action in actions))

    def test_body_continuation_still_joins(self):
        tail = "주제어를 자료 분류에 사용하고 연구 결과를"
        head = "고대 미술의 연구 자료와 비교하여 검토하였다."
        blocks, actions = self.run_m3(tail, head)
        self.assertEqual(blocks[0]["main_text"], tail + head)
        self.assertTrue(any(action["type"] == "join_intra" for action in actions))
