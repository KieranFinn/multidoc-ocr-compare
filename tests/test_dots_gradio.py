"""Offline protocol checks. The fixture retains the public 5.5.0 dependency IDs."""

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from PIL import Image

import dots_gradio as dots
import pipeline
import pipeline_io as api


def as_json(data):
    return io.BytesIO(json.dumps(data).encode())


def archive(pages=(0,), omit=(), blocks=None):
    image = io.BytesIO()
    Image.new("RGB", (100, 200), "white").save(image, format="JPEG")
    if blocks is None:
        blocks = [{"category": "Title", "text": "Тест", "bbox": [10, 20, 90, 80]}]
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for p in pages:
            for ext, content in [("json", json.dumps(blocks)), ("jpg", image.getvalue()), ("md", "Тест")]:
                if (p, ext) not in omit:
                    z.writestr("result/page_%d.%s" % (p, ext), content)
    return data.getvalue()


class DotsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdf = Path(tmp.name) / "input.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 offline fixture")
        self.out = Path(tmp.name) / "raw" / "dots_api"
        self.cfg = json.loads((Path(__file__).parent / "fixtures/dots_config.json").read_text("utf8"))
        self.meta = {"model": "dots.mocr", "timeout": 10}
        self.urls, self.calls, self.sse, self.messages = [], [], [], []
        self.result = {"value": {"path": "/tmp/demo.zip", "url": "/gradio_api/file=/tmp/demo.zip?x=1"}}
        self.raw = archive()
        self.success = True
        for p in (
            patch("urllib.request.OpenerDirector.open", side_effect=self.fake),
            patch.object(api, "EXPLICIT_CFG", {"dots_api": self.meta}),
            patch.object(api, "log", side_effect=self.messages.append),
            patch.object(api, "_net_retry", side_effect=lambda desc, fn: fn()),
        ):
            p.start()
            self.addCleanup(p.stop)

    def fake(self, request, timeout):
        url = urlsplit(request.full_url)
        path = url.path
        self.urls.append(path)
        if path == "/config":
            return as_json(self.cfg)
        if path == "/gradio_api/upload":
            body = request.data.read()
            self.assertIn(b'name="files"; filename="input.pdf"', body)
            self.assertEqual(len(body), int(request.get_header("Content-length")))
            return as_json(["/tmp/input.pdf"])
        if path == "/gradio_api/file=/tmp/demo.zip":
            return io.BytesIO(self.raw)
        if path == "/gradio_api/queue/data":
            self.assertEqual(parse_qs(url.query)["session_hash"], [self.calls[-1]["session_hash"]])
            return io.BytesIO(self.sse.pop(0))
        payload = json.loads(request.data)
        self.calls.append(payload)
        dep = next(d for d in self.cfg["dependencies"] if d["id"] == payload["fn_index"])
        data = [None] * len(dep["outputs"])
        name = dep["api_name"]
        if name == dots.PROMPT:
            data[0] = "chosen prompt"
        elif name in (dots.PREVIEW, dots.LEGACY):
            data[2] = {"cached": True}
            if name == dots.PREVIEW:
                data[3] = {"__type__": "update", "value": "preview prompt"}
        elif name == dots.RUN:
            data[5] = self.result
        else:
            self.fail(name)
        if not dep["queue"]:
            self.assertEqual(path, "/gradio_api/run/" + name)
            return as_json({"data": data})
        self.assertEqual(path, "/gradio_api/queue/join")
        event_id = "job-%d" % len(self.calls)
        done = {
            "event_id": event_id,
            "msg": "process_completed",
            "success": self.success,
            "output": {"data": data},
        }
        self.sse.append(
            b': comment\n\ndata: bad\n\ndata: {"msg":"heartbeat"}\n\n'
            b'data: {"msg":"process_completed","event_id":"stale","success":false}\n\n'
            b"data: " + json.dumps(done).encode() + b"\n\n"
        )
        return as_json({"event_id": event_id})

    def fetch(self):
        return api.fetch_dots_api(str(self.pdf), str(self.out))

    def test_current_service_and_workbench_output(self):
        self.assertEqual(self.fetch(), str(self.out))
        self.assertEqual([c["fn_index"] for c in self.calls], [0, 1, 7])
        self.assertEqual(len({c["session_hash"] for c in self.calls}), 1)
        prompt, preview, run = [c["data"] for c in self.calls]
        self.assertEqual(prompt, ["prompt_layout_all_en", {"processing_results": {}}, ""])
        self.assertEqual(preview[1:], ["prompt_layout_all_en", "", "chosen prompt"])
        self.assertEqual(
            run,
            [
                {"cached": True},
                "",
                preview[0],
                "prompt_layout_all_en",
                "dots.ocr2",
                65536,
                16777216,
                True,
                "preview prompt",
            ],
        )
        self.assertTrue(any("dots.mocr" in line and "dots.ocr2" in line for line in self.messages))
        self.assertEqual(self.meta["model"], "dots.mocr")
        self.assertTrue(pipeline._channel_cache_ready(str(self.out), "dots", 1))
        self.assertFalse(pipeline._channel_cache_ready(str(self.out), "dots", 2))
        self.assertEqual((self.out / "page_0.md").read_text("utf8"), "Тест")
        self.assertFalse((self.out / "api_result.zip").exists())
        self.assertEqual(
            api.adapt_dots(str(self.out), [(200, 400)]),
            {0: [{"text": "Тест", "cat": "Section-header", "box": [20, 40, 180, 160]}]},
        )

    def test_auto_custom_prompt_and_session_isolation(self):
        self.meta.update(model="auto", prompt="prompt_cross_page", min_pixels=2500)
        self.result = {"path": "/tmp/demo.zip"}
        self.fetch()
        self.fetch()
        self.assertEqual(len(set(c["session_hash"] for c in self.calls)), 2)
        self.assertEqual(self.calls[-1]["data"][3:6], ["prompt_cross_page", "dots.ocr2", 2500])

    def test_legacy_queued_workflow(self):
        prompt, preview, run = self.cfg["dependencies"]
        prompt.update(inputs=[10, 1], queue=True)
        preview.update(api_name=dots.LEGACY, inputs=[6, 1], outputs=[28, 35, 1], queue=True)
        run["id"] = 6
        self.cfg["components"][2]["props"].update(value="dots.mocr", choices=["dots.mocr", "dots.mocr-svg"])
        self.fetch()
        self.assertEqual([c["fn_index"] for c in self.calls], [1, 0, 6])
        self.assertEqual(self.calls[1]["data"], ["prompt_layout_all_en", {"cached": True}])
        self.assertEqual(self.calls[2]["data"][4], "dots.mocr")
        self.assertEqual(self.calls[2]["data"][-1], "chosen prompt")
        self.assertEqual(self.urls.count("/gradio_api/upload"), 1)

    def test_preflight_stops_before_upload(self):
        for changes in [
            {"model": "dots.mocr-svg"},
            {"prompt": "invalid"},
            {"min_pixels": -1},
            {"base": "https://other.invalid"},
        ]:
            with self.subTest(changes=changes), patch.dict(self.meta, changes):
                with self.assertRaisesRegex(RuntimeError, "未上传"):
                    self.fetch()
        self.cfg["max_file_size"] = 1
        with self.assertRaisesRegex(RuntimeError, "大小限制"):
            self.fetch()
        self.cfg["max_file_size"] = None
        self.cfg["dependencies"][1]["inputs"] = [6, 10]
        with self.assertRaisesRegex(RuntimeError, "参数已变更"):
            self.fetch()
        self.cfg["dependencies"].pop()
        with self.assertRaisesRegex(RuntimeError, "缺少可用接口"):
            self.fetch()
        self.assertEqual(set(self.urls), {"/config"})

    def test_no_inference_retry_on_execution_error(self):
        self.success = False
        with self.assertRaisesRegex(RuntimeError, "执行失败"):
            self.fetch()
        self.assertEqual(self.urls.count("/gradio_api/queue/join"), 1)
        self.assertFalse(self.out.exists())

    def test_missing_or_external_result(self):
        for result in [None, {"path": "/tmp/demo.zip", "url": "https://other.invalid/download.zip"}]:
            with self.subTest(result=result), self.assertRaises(RuntimeError):
                self.result = result
                self.fetch()
        self.assertFalse(self.out.exists())

    def test_invalid_results_never_publish_partial_cache(self):
        for raw in [
            archive((0, 1), omit={(1, "jpg")}),
            archive((0, 2)),
            archive(blocks=[]),
            archive(blocks={}),
        ]:
            with self.subTest(size=len(raw)), self.assertRaises(RuntimeError):
                self.raw = raw
                self.fetch()
            self.assertFalse(self.out.exists())

    def single_image_export(self, stems):
        data = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(archive())) as src, zipfile.ZipFile(data, "w") as z:
            z.writestr("result/input_abcd.png", b"unused")
            for stem in stems:
                for ext in ("json", "jpg", "md"):
                    z.writestr("result/" + stem + "." + ext, src.read("result/page_0." + ext))
                z.writestr("result/" + stem + "_inference.json", '{"model":"dots.ocr2"}')
                z.writestr("result/" + stem + "_nohf.md", "unused")
        self.raw = data.getvalue()

    def test_official_unindexed_image_export(self):
        self.single_image_export(["demo_abcd"])
        self.fetch()
        self.assertEqual((self.out / "page_0.md").read_text("utf8"), "Тест")
        self.assertEqual(api.adapt_dots(str(self.out), [(200, 400)])[0][0]["box"], [20, 40, 180, 160])
        self.assertEqual({f.name for f in self.out.iterdir()}, {"page_0.jpg", "page_0.json", "page_0.md"})

    def test_ambiguous_unindexed_images_never_become_one_page(self):
        self.single_image_export(["demo_abcd", "demo_efgh"])
        with self.assertRaises(RuntimeError):
            self.fetch()
        self.assertFalse(self.out.exists())

    def test_disabled_does_no_io(self):
        self.meta["enabled"] = False
        self.assertIsNone(self.fetch())
        self.assertEqual(self.urls, [])
