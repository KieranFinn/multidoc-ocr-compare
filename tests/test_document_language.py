"""Language routing uses only local text. No uploads, vendor keys or paid OCR."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import fitz

import pipeline_io
import qc
from metapy import document_language as lang

SAMPLE = {
    "ko": "이 논문은 한국의 역사와 문화에 관한 연구를 중심으로 살펴본다. ",
    "ru": "В статье исследуются основные проблемы развития экономики и образования в России. ",
    "pt": "Este artigo apresenta uma análise da educação e da pesquisa sobre a população no Brasil. ",
    "fr": "Cet article présente une étude de la littérature française et des méthodes de recherche. ",
    "en": "This article discusses the impact of social change on education and research. ",
    "zh": "本文以历史文献为依据，研究学校教育发展及其对社会的影响。",
}


class DocumentLanguageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(qc.clear_cache)
        self.root = Path(folder.name)

    def body(self, root, texts):
        path = self.root / root / "same" / "unified"
        path.mkdir(parents=True, exist_ok=True)
        (path / "_unified_summary.json").write_text("{}")
        for i, text in enumerate(texts):
            page = dict(in_ref=i == len(texts) - 1, unified=[
                dict(type="Text", main_text=text),
                dict(type="Text", main_text=SAMPLE["ko"] * 20, cross_page={"role": "head"}),
                dict(type="Page-header", main_text=SAMPLE["ru"] * 20)])
            (path / f"page_{i}.json").write_text(json.dumps(page))
        return path.parent

    def test_body_ignores_headers_copied_spans_and_references(self):
        for code, sample in SAMPLE.items():
            with self.subTest(code=code):
                d = self.body(code, [sample * 4, SAMPLE["ko"] * 20])
                self.assertEqual(qc.language_of("same", d), lang.LABELS[code])
                self.assertTrue(qc.body_ok("same", d))
        self.assertEqual(len([k for k in qc._BODY_CACHE if k[0] == "same"]), len(SAMPLE))
        qc.clear_cache("same")
        self.assertFalse(any(k[0] == "same" for k in qc._BODY_CACHE))

    def test_unsupported_sparse_and_parallel_translations(self):
        for sample, expected in [
            ("工学 2025", "unknown"), ("Текст " * 3, "unknown"),
            ("de entre de entre 123 " * 9, "unknown"),
            ("本稿は社会学の理論とその実践を考察する日本語の論文です。" * 5, "unknown"),
            ("Este artículo presenta una investigación sobre la educación en la sociedad española. " * 5, "unknown"),
            (SAMPLE["ru"] * 4 + SAMPLE["en"] * 4, "mixed"),
            (SAMPLE["pt"] * 4 + SAMPLE["fr"] * 5, "mixed"),
            (SAMPLE["en"] + SAMPLE["ru"] * 5, "ru")]:
            with self.subTest(sample=sample[:15]):
                body = lang.BodyLanguage()
                body.add(sample)
                self.assertEqual(body.code(), expected)

    def test_real_pdf_sampling_and_no_cross_document_state(self):
        path = self.root / "not-a-language-hint.pdf"
        for code, font in [("ko", "korea"), ("fr", "helv"), ("pt", "helv"), ("zh", "china-s"), ("en", "helv")]:
            with self.subTest(code=code):
                with fitz.open() as document:
                    document.new_page().insert_text((20, 30), SAMPLE["en"], fontsize=8)
                    for _ in range(4):
                        page = document.new_page()
                        page.insert_text((20, 30), (SAMPLE[code] + "\n") * 5, fontname=font, fontsize=8)
                    document.save(path)
                self.assertEqual(lang.pdf_language(path), code)
                path.unlink()

    def test_scan_encrypted_and_invalid_input_omit_language(self):
        path = self.root / "RU_ignored.pdf"
        for encrypted in (False, True):
            with fitz.open() as document:
                page = document.new_page()
                protection = {}
                if encrypted:
                    page.insert_text((10, 30), (SAMPLE["en"] + "\n") * 5)
                    protection = dict(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader")
                else:
                    page.draw_rect((10, 20, 80, 80))
                document.save(path, **protection)
            self.assertEqual(lang.mineru_language(path, "")[0], None)
            path.unlink()
        path.write_bytes(b"unreadable")
        self.assertIsNone(lang.mineru_language(path, "AUTO")[0])
        self.assertIsNone(lang.mineru_language(self.root / "missing.pdf", None)[0])

    def test_native_cover_does_not_choose_language_for_a_scan(self):
        path = self.root / "scan.pdf"
        with fitz.open() as pdf:
            pdf.new_page().insert_text((10, 30), (SAMPLE["en"] + "\n") * 4, fontsize=8)
            for _ in range(3):
                pdf.new_page().draw_rect((10, 20, 80, 80))
            pdf.save(path)
        self.assertEqual(lang.pdf_language(path), "unknown")

    def inspect_request(self, version, configured, detected):
        meta = dict(token="placeholder", model_version=version, is_ocr=False, enable_table=True)
        if configured is not None:
            meta["language"] = configured
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"code": 99, "msg": "offline"}'
        with patch.object(pipeline_io, "load_cfg", return_value={"mineru_api": meta}), \
                patch.object(lang, "pdf_language", return_value=detected) as detect, \
                patch("urllib.request.urlopen", return_value=response) as send, \
                patch.object(pipeline_io, "log") as log:
            with self.assertRaisesRegex(RuntimeError, "offline"):
                pipeline_io.fetch_mineru_api("paper.pdf", "unused")
            send.assert_called_once()
            request = send.call_args.args[0]
            self.assertTrue(request.full_url.endswith("/api/v4/file-urls/batch"))
            body = json.loads(request.data)
            self.assertEqual(body["files"], [{"name": "paper.pdf", "is_ocr": False}])
            self.assertTrue(body["enable_table"])
            self.assertNotIn("placeholder", str(log.call_args_list))
            return body, detect.call_count

    def test_both_mineru_models_use_supported_packs(self):
        for version in ("pipeline", "vlm"):
            for code, pack in [("ko", "korean"), ("ru", "east_slavic"), ("fr", "latin"),
                               ("pt", "latin"), ("zh", "ch"), ("en", "en")]:
                with self.subTest(model=version, code=code):
                    body, count = self.inspect_request(version, "auto", code)
                    self.assertEqual(body["language"], pack)
                    self.assertEqual(count, 1)
        for choice in ("", None, "  auto "):
            for code in ("mixed", "unknown"):
                body, count = self.inspect_request("vlm", choice, code)
                self.assertNotIn("language", body)
                self.assertEqual(count, 1)

    def test_manual_packs_preserved_and_html_not_probed(self):
        for manual in ("korean", "east_slavic", "latin", "japan"):
            body, count = self.inspect_request("vlm", manual, "ru")
            self.assertEqual(body["language"], manual)
            self.assertEqual(count, 0)
        body, count = self.inspect_request("MinerU-HTML", "auto", "ko")
        self.assertNotIn("language", body)
        self.assertEqual(count, 0)
