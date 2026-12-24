"""Small Gradio client for the two dots OCR workflows used by the workbench."""

import http.client
import http.cookiejar
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import quote, urljoin, urlsplit

OFFICIAL = "https://dotsocr.xiaohongshu.com"
RUN = "_run_inference_and_unlock"
PROMPT = "update_prompt_and_interactive"
PREVIEW = "preview_with_prompt"
LEGACY = "load_file_for_preview"


def _choices(props):
    return {x[-1] if isinstance(x, (list, tuple)) else x for x in props.get("choices") or []}


def _plan(config, meta, base, log):
    """Check the *whole* workflow before reading or uploading the PDF."""
    deps = {
        d["api_name"]: (d.get("id", i), d)
        for i, d in enumerate(config.get("dependencies", []))
        if d.get("api_name")
    }
    preview = PREVIEW if PREVIEW in deps else LEGACY
    for name in (preview, PROMPT, RUN):
        if name not in deps or deps[name][1].get("backend_fn") is False:
            raise RuntimeError("dots /config 缺少可用接口 %s，未上传" % name)
    components = {c["id"]: c for c in config.get("components", [])}
    ids = deps[RUN][1].get("inputs", [])
    types = [components.get(i, {}).get("type") for i in ids]
    if (
        len(ids) != 9
        or len(set(ids)) != 9
        or types[:5] != ["state", "dropdown", "file", "dropdown", "dropdown"]
        or types[7:] != ["checkbox", "textbox"]
        or any(t not in ("number", "slider") for t in types[5:7])
    ):
        raise RuntimeError("dots 推理输入已变更，未上传")
    state, example, file, key, model, low, high, fitz, text = ids
    modern = preview == PREVIEW
    expected = {
        preview: [file, key, example, text] if modern else [file, state],
        PROMPT: [key, state, example] if modern else [key, state],
    }
    for name, inputs in expected.items():
        if deps[name][1].get("inputs") != inputs:
            raise RuntimeError("dots %s 参数已变更，未上传" % name)
    if state not in deps[preview][1].get("outputs", []) or text not in deps[PROMPT][1].get("outputs", []):
        raise RuntimeError("dots 预览或提示词输出已变更，未上传")
    props = {i: components[i].get("props", {}) for i in ids}
    data = {i: p.get("value") for i, p in props.items()}
    if not isinstance(data[state], dict):
        raise RuntimeError("dots /config 缺少 state 组件，未上传")
    if not modern:
        data[example] = None
    data[key] = meta.get("prompt") or data[key] or "prompt_layout_all_en"
    allowed = _choices(props[key])
    if allowed and data[key] not in allowed:
        raise RuntimeError("dots 当前实例不支持提示词 %s，未上传" % data[key])
    allowed = _choices(props[model])
    wanted = meta.get("model") or "auto"
    if wanted == "auto":
        wanted = data[model] or ("dots.ocr2" if modern else "dots.mocr")
    elif wanted == "dots.mocr" and modern and base == OFFICIAL and allowed == {"dots.ocr2"}:
        log("   dots 官方实例已移除 dots.mocr，本次使用 dots.ocr2，保留本地配置")
        wanted = "dots.ocr2"
    if allowed and wanted not in allowed:
        raise RuntimeError("dots 当前实例不支持模型 %s，未上传" % wanted)
    data[model] = wanted
    data[low] = int(meta.get("min_pixels", data[low] or 3136))
    data[high] = int(meta.get("max_pixels", data[high] or 11289600))
    if not 0 < data[low] <= data[high]:
        raise RuntimeError("dots 像素范围无效，未上传")
    data[fitz] = bool(props[fitz].get("value", True))
    data[text] = data[text] or ""
    return deps, preview, ids, data


def _result(message, name):
    if not isinstance(message, dict) or message.get("error") or not isinstance(message.get("data"), list):
        raise RuntimeError("dots %s 没有返回有效结果" % name)
    return message["data"]


def event_result(line, event_id, name):
    if not line.startswith(b"data:"):
        return None
    try:
        event = json.loads(line[5:].strip())
    except ValueError:
        return None
    if not isinstance(event, dict) or event.get("event_id") not in (None, event_id):
        return None
    kind = event.get("msg")
    if kind in ("unexpected_error", "queue_full", "close_stream"):
        raise RuntimeError("dots %s 队列提前结束 (%s)" % (name, kind))
    if kind == "process_completed" and event.get("event_id") == event_id:
        if not event.get("success"):
            raise RuntimeError("dots %s 执行失败" % name)
        return _result(event.get("output"), name)


def _events(opener, url, event_id, name, timeout, log):
    """Read this job's final event. A reconnect must never re-submit a job."""
    start = last = time.monotonic()
    deadline = start + timeout
    for attempt in range(3):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            with opener.open(urllib.request.Request(url), timeout=remaining) as response:
                for line in response:
                    now = time.monotonic()
                    if now >= deadline:
                        break
                    if now - last > 30:
                        log("   dots %s 已等待 %.0fs" % (name, now - start))
                        last = now
                    result = event_result(line, event_id, name)
                    if result is not None:
                        return result
        except urllib.error.HTTPError:
            raise
        except (OSError, http.client.IncompleteRead):
            if attempt == 2:
                raise
        if attempt < 2 and deadline - time.monotonic() > 1:
            time.sleep(1)
    raise RuntimeError("dots %s 等待超时或结果流已断开" % name)


def _zip_url(data, base, prefix):
    for item in data:
        if not isinstance(item, dict):
            continue
        value = item.get("value", item)
        if not isinstance(value, dict):
            continue
        path = value.get("path") or ""
        url = value.get("url") or ""
        if not (path.lower().endswith(".zip") or urlsplit(url).path.lower().endswith(".zip")):
            continue
        target = urljoin(base + "/", url) if url else base + prefix + "/file=" + quote(path, safe="/:")
        if urlsplit(target)[:2] != urlsplit(base)[:2]:
            raise RuntimeError("dots 结果下载地址与实例不符")
        return target
    raise RuntimeError("dots 输出里没有结果 zip")


def api_prefix(cfg):
    prefix = cfg.get("api_prefix") or "/gradio_api"
    if not re.fullmatch(r"/[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", prefix):
        raise RuntimeError("dots 接口前缀无效，未上传")
    return prefix


def file_input(uploaded, pdf_path):
    if (
        not isinstance(uploaded, list)
        or not uploaded
        or not isinstance(uploaded[0], str)
        or not uploaded[0]
    ):
        raise RuntimeError("dots 上传未返回有效文件路径")
    return {
        "path": uploaded[0],
        "orig_name": os.path.basename(pdf_path),
        "meta": {"_type": "gradio.FileData"},
    }


def apply_update(deps, ids, data, name, result):
    state, text = ids[0], ids[-1]
    out = dict(zip(deps[name][1]["outputs"], result))
    new_state = out.get(state)
    if isinstance(new_state, dict) and "__type__" not in new_state:
        data[state] = new_state
    prompt = out.get(text)
    if isinstance(prompt, dict):
        prompt = prompt.get("value")
    if isinstance(prompt, str) and prompt:
        data[text] = prompt


def fetch_zip(pdf_path, meta, multipart, retry, log):
    base = (meta.get("base") or OFFICIAL).rstrip("/")
    timeout = int(meta.get("timeout", 1800))
    session = "kci" + uuid.uuid4().hex
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(url, data=None, headers=None, wait=timeout):
        req = urllib.request.Request(url, data=data, headers=headers or {})
        with opener.open(req, timeout=wait) as r:
            return r.read()

    cfg = retry("dots /config", lambda: json.loads(request(base + "/config", wait=min(timeout, 60))))
    prefix = api_prefix(cfg)
    deps, preview, ids, data = _plan(cfg, meta, base, log)
    state, example, file, key, model, _, _, _, text = ids
    limit = cfg.get("max_file_size")
    if isinstance(limit, (int, float)) and limit > 0 and os.path.getsize(pdf_path) > limit:
        raise RuntimeError("dots 文件超过实例大小限制，未上传")
    root = base + prefix

    def call(name):
        index, dep = deps[name]
        args = {"fn_index": index, "session_hash": session, "data": [data[i] for i in dep["inputs"]]}
        queued = dep.get("queue") is not False
        route = "/queue/join" if queued else "/run/" + name
        reply = json.loads(
            request(
                root + route,
                json.dumps(args).encode(),
                {"Content-Type": "application/json"},
                wait=min(timeout, 60) if queued else timeout,
            )
        )
        if not queued:
            return _result(reply, name)
        if not isinstance(reply, dict) or not reply.get("event_id"):
            raise RuntimeError("dots %s 未获得排队编号" % name)
        return _events(
            opener, root + "/queue/data?session_hash=" + session, reply["event_id"], name, timeout, log
        )

    def update(name):
        apply_update(deps, ids, data, name, call(name))

    # The new preview takes prompt text as an input. The old one sets state first.
    if preview == PREVIEW:
        update(PROMPT)
    boundary, body, length = multipart(pdf_path, [], file_field="files", boundary="----" + session)
    with body:
        headers = {
            "Content-Type": "multipart/form-data; boundary=" + boundary,
            "Content-Length": str(length),
        }
        uploaded = json.loads(request(root + "/upload", body, headers))
    data[file] = file_input(uploaded, pdf_path)
    update(preview)
    if preview == LEGACY:
        update(PROMPT)
    log("   dots 预览完成，推理中 (model=%s, prompt=%s)" % (data[model], data[key]))
    url = _zip_url(call(RUN), base, prefix)
    return retry("dots 结果下载", lambda: request(url, wait=min(timeout, 300)))
