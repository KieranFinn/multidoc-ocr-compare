"""Regression tests for a first-page byline merged onto the last keyword."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layoutx"))
import extract


def channel(line="김하늘 열린대학교", keywords="문학, 역사, 지역 문화", bottom=210):
    return [
        {"text": line, "box": [600, 160, 800, bottom]},
        {"text": "주제어 : " + keywords, "box": [100, 780, 850, 830]},
    ]


def restore(tmp_path, channels, *, last="지역 문화김하늘 열린대학교", author="김하늘", page=1):
    folder = tmp_path / "sample" / "merged"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "page_0.json").write_text(json.dumps({"h": 1000, "channels": channels}), encoding="utf8")
    values = ["문학", "역사", last]
    with patch.object(extract, "ROOT", str(tmp_path)):
        result, audit = extract._restore_keyword_boundary("sample", values, [{"name": author, "page": page}])
    assert values == ["문학", "역사", last]
    return result, audit


class TestKeywordBoundaries(unittest.TestCase):
    def test_restore_verified_last_term(self):
        for line, last in [
            ("김하늘 열린대학교", "지역 문화김하늘 열린대학교"),
            ("김하늘**·이별*** 열린대학교\n최봄 한국연구원", "지역 문화김하늘·이별* 열린대학교"),
            ("김 하늘 열린대학교", "지역 문화김 하늘 열린대학교"),
        ]:
            with self.subTest(line=line), tempfile.TemporaryDirectory() as folder_name:
                tmp_path = Path(folder_name)
                result, audit = restore(
                    tmp_path, {"dots": channel(line), "mineru": channel(line, "문학,역사,지역문화")}, last=last
                )
                assert result == ["문학", "역사", "지역 문화"]
                assert audit["before"] == last and audit["after"] == result[-1]
                assert set(audit["channels"]) == {"dots", "mineru"}
                assert audit["channels"]["dots"]["byline_box"][3] == 210
                assert restore(tmp_path, {"dots": channel(), "mineru": channel()}, last=result[-1])[0] == result

    def test_ambiguous_or_legitimate_term_is_unchanged(self):
        for channels, kwargs in [
            ({"dots": channel() * 2}, {}),
            ({"dots": channel(), "paddle": channel(bottom=760)}, {}),
            ({"dots": channel(), "paddle": channel("김하늘 다른대학교")}, {}),
            ({"dots": channel(), "paddle": channel(keywords="전혀, 다른, 지역 문화")}, {}),
            ({"dots": channel(), "paddle": channel()}, {"page": 2}),
            ({"dots": channel(), "paddle": channel()}, {"author": "김하"}),
            ({"dots": channel(), "paddle": channel()}, {"last": "지역 문화"}),
            ({"dots": channel(), "paddle": channel()}, {"last": "지역 문화김하늘 열린대학교 연구"}),
            ({"dots": channel(), "paddle": channel()}, {"last": "열린대학교"}),
            ({"dots": channel("부제 연구"), "paddle": channel("부제 연구")}, {"last": "지역 문화부제 연구"}),
            ({}, {}),
        ]:
            with self.subTest(channels=channels), tempfile.TemporaryDirectory() as folder_name:
                tmp_path = Path(folder_name)
                result, audit = restore(tmp_path, channels, **kwargs)
                assert result[-1] == kwargs.get("last", "지역 문화김하늘 열린대학교")
                assert audit["reason"] != "matched"

    def test_label_bullet_requires_second_reading(self):
        for other, expected in [
            ("주제어 문학, 역사", "문학"),
            ("주제어문학,역사", "문학"),
            (r"주제어 $\bullet$ 문학, 역사", "문학"),
            ("주제어 ● 문학, 역사", "● 문학"),
            ("주제어 과학, 역사", "● 문학"),
            ("일반 문학, 역사", "● 문학"),
        ]:
            with self.subTest(other=other), tempfile.TemporaryDirectory() as folder_name:
                tmp_path = Path(folder_name)
                folder = tmp_path / "sample" / "merged"
                folder.mkdir(parents=True)
                channels = {
                    "dots": [{"box": [80, 100, 650, 140], "text": "주제어 ● 문학, 역사"}],
                    "mineru": [{"box": [80, 101, 640, 142], "text": other}],
                }
                (folder / "page_1.json").write_text(json.dumps({"channels": channels}), encoding="utf8")
                with patch.object(extract, "ROOT", str(tmp_path)):
                    terms, audit = extract._restore_keyword_bullet("sample", ["● 문학", "역사"])
                    assert terms == [expected, "역사"]
                    if expected == "문학":
                        assert audit["page"] == 2 and audit["reason"] == "matched"
                    for first in ("●문학", "문학 ●", "● A", "●"):
                        assert extract._restore_keyword_bullet("sample", [first, "역사"])[0][0] == first
