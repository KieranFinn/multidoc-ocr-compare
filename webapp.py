# -*- coding: utf-8 -*-
"""拖拽式三渠道解析对比工作台(纯标准库, 零依赖)
用法: python webapp.py  → 自动打开 http://127.0.0.1:8765(端口被占则顺延到 8774)
把 PDF 拖入页面即自动: 上传 → 跑 pipeline → 页内出结果。
渠道产物约定: 解析完后丢进 inbox\，命名 <文档名>__mineru / <文档名>__dots / <文档名>__paddle.md
"""
import os, re, io, json, threading, time, webbrowser, sys, shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import archive
import ocr_credentials
from docid import doc_of
from workspaces import entity_root

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(ROOT, "web", "static")
UP = os.path.join(ROOT, "uploads")
OUT = os.path.join(ROOT, "out")
TRIAL_ROOT = entity_root(OUT)
os.makedirs(UP, exist_ok=True)
JOBS = {}          # job_id -> {state, log[], doc, err}
JOB_LOCK = threading.Lock()
JOURNAL_LOCK = threading.Lock()  # 台账是跨线程追加的, 与 JOBS 的锁分开, 避免嵌套
RUN_LOCK = threading.Lock()  # 批处理串行锁: 同时丢多个 PDF 按顺序逐个解析
MIME = {".html": "text/html; charset=utf-8", ".jpg": "image/jpeg", ".png": "image/png",
        ".json": "application/json", ".md": "text/plain; charset=utf-8", ".css": "text/css", ".js": "text/javascript"}

CFG_FP = os.path.join(ROOT, "channels.json")
API_SECTIONS = ("paddle_api", "mineru_api", "dots_api")  # web 界面允许改的渠道 API 配置段
PUBLIC_FIELDS = {"model_version", "language", "is_ocr", "enable_formula", "enable_table",
                 "timeout", "model", "base", "prompt"}
PIPELINE_STAGES = (
    ("render", "页图准备"),
    ("acquire", "渠道解析"),
    ("adapt", "结果适配"),
    ("unify", "合并归一化"),
    ("entities", "实体抽取"),
    ("metadata", "元数据提取与复核"),
    ("publish", "结果发布"),
)
CHANNEL_KEYS = ("mineru", "dots", "paddle", "ner_lite", "metadata")


def _load_cfg():
    try:
        with io.open(CFG_FP, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}

def _local_cfg(path):
    # Never replace a temporarily unreadable credential file with a partial form.
    if not os.path.exists(path):
        return {}
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _public_cfg(base, local):
    """Only return slot numbers and sources. Browser fields are write-only."""
    public = {}
    for sec in API_SECTIONS:
        meta = {**base.get(sec, {}), **local.get(sec, {})}
        public[sec] = {k: v for k, v in meta.items() if k in PUBLIC_FIELDS}
        channel = sec.removesuffix("_api")
        if channel in ocr_credentials.CHANNELS:
            env = ocr_credentials.environment(channel)
            saved = {k for k in ocr_credentials.token_keys(meta)
                     if isinstance(meta[k], str) and meta[k].strip()}
            public[sec]["_token_slots"] = [
                dict(number=ocr_credentials.token_number(k), saved=k in saved, env=k in env)
                for k in ocr_credentials.token_keys(saved | env.keys())]
    return public


def _save_cfg(updates):
    import crossproc
    with crossproc.Slots("ocr_config", ttl=30, wait=3) as lock:
        if lock.degraded:
            raise RuntimeError("另一个窗口正在保存渠道配置，请稍后再试")
        return _merge_cfg(updates)


def _merge_cfg(updates):
    """合并 web 端提交的 API 配置(仅白名单段、忽略 _ 前缀键), 写入 channels.local.json。

    写本地覆盖而非入库的 channels.json: token 等隐私值不进版本库(.gitignore 已忽略 channels.local.json),
    且只落改动过的键, 基线里的标定/模型名仍继承 channels.json。原子替换, 避免写一半把配置读空。
    """
    import pipeline
    path = pipeline.LOCAL_CFG
    base = _load_cfg()
    cfg = _local_cfg(path)
    changed = set()
    for sec in API_SECTIONS:
        if sec not in updates or not isinstance(updates[sec], dict):
            continue
        cur = cfg.setdefault(sec, {})
        channel = sec.removesuffix("_api")
        for k, v in updates[sec].items():
            if not k or k.startswith("_"):
                continue
            if channel in ocr_credentials.CHANNELS and ocr_credentials.token_number(k):
                if v is None:
                    # Removing a local override must not resurrect a base credential.
                    if base.get(sec, {}).get(k):
                        cur[k] = ""
                    else:
                        cur.pop(k, None)
                elif isinstance(v, str):
                    cur[k] = ocr_credentials.protect(v.strip())
                else:
                    raise ValueError("Token 格式无效")
                changed.add(channel)
                continue
            old = cur[k] if k in cur else base.get(sec, {}).get(k)  # 类型按有效值(含基线)强转
            if old is None and isinstance(v, str) and v == "":
                continue  # 不存在的键不存空串(前端占位符空值会污染配置, 如 base="" 会让 API 地址变相对路径)
            try:
                if isinstance(old, bool):
                    v = bool(v) if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
                elif isinstance(old, int) and not isinstance(old, bool):
                    v = int(v)
                else:
                    v = str(v)
            except (TypeError, ValueError):
                continue
            cur[k] = v
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(cfg, ensure_ascii=False, indent=1))
    os.replace(tmp, path)
    for channel in changed:
        ocr_credentials.changed(channel)
    return _public_cfg(base, cfg)


def _journal_path():
    """台账跟着当前输出目录走(外部工作区/测试会改 OUT), 不在导入时写死。"""
    return os.path.join(OUT, "_jobs.jsonl")


def _journal(event):
    """追加一条台账记录。写失败只提示, 绝不影响正在跑的解析。"""
    fp = _journal_path()
    try:
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with JOURNAL_LOCK:
            if os.path.isfile(fp) and os.path.getsize(fp) > 2 * 1024 * 1024:
                with io.open(fp, encoding="utf-8") as fh:
                    tail = fh.readlines()[-1000:]
                tmp = fp + ".tmp"
                with io.open(tmp, "w", encoding="utf-8") as fh:
                    fh.writelines(tail)
                os.replace(tmp, fp)
            with io.open(fp, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")
    except Exception as e:
        print("[台账] 写入失败(不影响解析): %s" % e)


def journal_terminal(job):
    """把任务的终态记进台账。只有 new 没有 done 的任务, 重启后按中断恢复。"""
    j = JOBS.get(job) or {}
    with JOB_LOCK:
        _journal({"event": "done", "job": job, "doc": j.get("doc", ""),
                  "ts": time.time(), "state": j.get("state", ""),
                  "stage": j.get("stage", ""), "err": j.get("err", "")})


def recover_jobs():
    """启动时读台账: 没写终态的任务恢复成"进程重启中断", 直接显示在当前任务列表里。

    恢复时补写 done, 这样下次重启不会重复恢复同一批。台账本身坏了就跳过, 不阻塞服务。
    """
    fp = _journal_path()
    if not os.path.isfile(fp):
        return 0
    pending = {}
    try:
        with io.open(fp, encoding="utf-8") as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                jid = ev.get("job")
                if not jid:
                    continue
                if ev.get("event") == "new":
                    pending[jid] = ev
                elif ev.get("event") == "done":
                    pending.pop(jid, None)
    except Exception as e:
        print("[台账] 读取失败, 跳过恢复: %s" % e)
        return 0
    recovered = 0
    for jid, ev in pending.items():
        with JOB_LOCK:
            if jid in JOBS:
                continue
            _new_job(jid, ev.get("doc", ""), rescue=ev.get("rescue", ""), journal=False)
            j = JOBS[jid]
            j["state"] = "error"
            j["stage"] = "进程重启中断"
            j["err"] = "进程重启中断: 上次运行没有写下终态, 请重新上传 PDF 或重跑"
            j["logline"] = j["err"]
            j["started_at"] = ev.get("ts")
            j["finished_at"] = time.time()
            _settle_stages(j, False)
            recovered += 1
        journal_terminal(jid)
    return recovered


def _new_job(job, doc, rescue="", journal=True):
    now = time.time()
    JOBS[job] = {
        "state": "排队中", "log": [], "doc": doc, "err": "", "logline": "",
        "stage": "等待调度", "created_at": now, "updated_at": now,
        "started_at": None, "finished_at": None, "warnings": [], "rescue": rescue,
        "channels": {k: "waiting" for k in CHANNEL_KEYS},
        "channel_err": {k: "" for k in CHANNEL_KEYS},
        "stages": {k: "waiting" for k, _label in PIPELINE_STAGES},
    }
    if journal:
        _journal({"event": "new", "job": job, "doc": doc, "ts": now, "rescue": rescue})


def _active_job_id(doc):
    for job_id, j in JOBS.items():
        if j.get("doc") == doc and j.get("state") in ("运行中", "排队中"):
            return job_id
    return None


def _create_job_if_absent(job, doc, rescue=""):
    with JOB_LOCK:
        if _active_job_id(doc):
            return False
        _new_job(job, doc, rescue=rescue)
        return True


def _set_stage(j, key, state):
    current = j["stages"].get(key, "waiting")
    if current == "error" and state in ("running", "done"):
        return
    j["stages"][key] = state


def _settle_stages(j, ok):
    channels = j["channels"]
    for ch in ("mineru", "dots", "paddle"):
        if channels[ch] == "waiting":
            channels[ch] = "skipped"
    if any(channels[ch] == "error" for ch in ("mineru", "dots", "paddle")):
        _set_stage(j, "acquire", "error")
    elif any(channels[ch] == "warning" for ch in ("mineru", "dots", "paddle")):
        _set_stage(j, "acquire", "warning")
    elif all(channels[ch] == "done" for ch in ("mineru", "dots", "paddle")):
        # 单渠道的瞬时失败行会把 acquire 粘成 error, 三渠道最终齐全时复位
        j["stages"]["acquire"] = "done"
    for key, channel in (("entities", "ner_lite"), ("metadata", "metadata")):
        if channels[channel] == "error":
            _set_stage(j, key, "error")
        elif channels[channel] == "done":
            _set_stage(j, key, "done")
        elif channels[channel] == "waiting":
            channels[channel] = "skipped"
            _set_stage(j, key, "skipped")
    for key, _label in PIPELINE_STAGES:
        if j["stages"][key] == "waiting":
            j["stages"][key] = "skipped"
        elif j["stages"][key] == "running":
            j["stages"][key] = "done" if ok else "error"


def _reconcile_channels(j):
    """终态按文件系统校准渠道状态: 日志行只反映过程, raw 产物落地才算真 done;
    没等到终态行的渠道按产物有无归 done/skipped(补跑/重试场景日志可能不全)。"""
    raw = os.path.join(OUT, j.get("doc") or "", "raw")
    for ch in ("mineru", "dots", "paddle"):
        if j["channels"].get(ch) in ("done", "error", "warning"):
            continue
        if os.path.isdir(os.path.join(raw, ch)) or os.path.isdir(os.path.join(raw, ch + "_api")):
            j["channels"][ch] = "done"
        else:
            j["channels"][ch] = "skipped"


def _public_job(job_id, j):
    now = time.time()
    start = j.get("started_at") or j.get("created_at") or now
    end = j.get("finished_at") or now
    return {"id": job_id, "state": j.get("state", ""), "doc": j.get("doc", ""),
            "stage": j.get("stage", ""), "logline": j.get("logline", ""),
            "err": j.get("err", ""), "warnings": j.get("warnings", [])[-10:],
            "channels": j.get("channels", {}), "channel_err": j.get("channel_err", {}),
            "stages": j.get("stages", {}),
            "created_at": j.get("created_at"), "started_at": j.get("started_at"),
            "updated_at": j.get("updated_at"), "finished_at": j.get("finished_at"),
            "elapsed": max(0, int(end - start)), "rescue": j.get("rescue", "")}


def run_pipeline(job, pdf_path):
    import pipeline

    def _log(*a):
        line = " ".join(str(x) for x in a)
        with JOB_LOCK:
            j = JOBS[job]
            j["log"].append(line)
            j["logline"] = line[:160]
            j["updated_at"] = time.time()
            if "① " in line:
                j["stage"] = "渲染页图"
                _set_stage(j, "render", "error" if "失败" in line else "running")
            elif "② " in line:
                j["stage"] = "获取三渠道"
                _set_stage(j, "render", "done")
                # 渠道失败行: 桌面版 CDP 兜底已移除, 现在 "② ... 失败" 就是这一路真的没取到, 标红。
                # 不中止 —— 另两家可能已成功, 三渠道最终齐全时上面那段会把 acquire 复位成 done。
                if "失败" in line and not any(x in line for x in ("转", "可手动")):
                    _set_stage(j, "acquire", "error")
                else:
                    _set_stage(j, "acquire", "running")
            elif "③ " in line:
                j["stage"] = "适配渠道结果"
                _set_stage(j, "acquire", "done")
                _set_stage(j, "adapt", "error" if "失败" in line else "running")
            elif "④ " in line:
                j["stage"] = "合并与归一化"
                _set_stage(j, "adapt", "done")
                if "失败" in line:
                    _set_stage(j, "unify", "error")
                elif "对照查看器" in line:
                    _set_stage(j, "unify", "done")
                else:
                    _set_stage(j, "unify", "running")
            elif "⑤ 完成" in line:
                j["stage"] = "发布结果"
                _set_stage(j, "publish", "done")
            elif "⑥ 元数据" in line:
                j["stage"] = "提取与复核元数据"
                _set_stage(j, "unify", "done")
                if "失败" in line:
                    j["channels"]["metadata"] = "error"
                    _set_stage(j, "metadata", "error")
                elif "完成" in line and "警告" not in line and j["channels"]["metadata"] != "error":
                    j["channels"]["metadata"] = "done"
                    _set_stage(j, "metadata", "done")
                elif j["channels"]["metadata"] != "error":
                    j["channels"]["metadata"] = "running"
                    _set_stage(j, "metadata", "running")
            elif "ner_lite" in line:
                j["stage"] = "实体抽取"
                if "网络错误" in line or "失败" in line:
                    j["channels"]["ner_lite"] = "error"
                    _set_stage(j, "entities", "error")
                elif "跳过" in line and j["channels"]["ner_lite"] != "error":
                    j["channels"]["ner_lite"] = "skipped"
                    _set_stage(j, "entities", "skipped")
                elif "提名" in line and j["channels"]["ner_lite"] != "error":
                    j["channels"]["ner_lite"] = "done"
                    _set_stage(j, "entities", "done")
                elif j["channels"]["ner_lite"] != "error":
                    j["channels"]["ner_lite"] = "running"
                    _set_stage(j, "entities", "running")
            elif "⑥ 终版" in line:
                j["stage"] = "发布结果"
                _set_stage(j, "publish", "error" if "失败" in line else "running")
            for ch in ("mineru", "dots", "paddle"):
                if ("渠道[%s]" % ch) in line or line.strip().startswith(ch + " "):
                    if "失败" in line or "页数不匹配" in line or "无输入" in line:
                        j["channels"][ch] = "error"
                        j["channel_err"][ch] = line[:160]
                    elif "API 完成" in line or "经" in line or "复用缓存" in line or "从 inbox" in line:
                        j["channels"][ch] = "done"
                        if "失败" not in line:
                            j["channel_err"][ch] = ""
                    elif any(x in line for x in ("已上传", "已提交", "pending", "running", "等待中", "处理渠道")):
                        j["channels"][ch] = "running"
            if "JSON 损坏" in line:
                j["channels"]["dots"] = "warning"
                j["channel_err"]["dots"] = line[:160]
            if any(x in line for x in ("失败", "网络错误", "JSON 损坏", "页数不匹配", "疑似上游漏页", "字段复核未完成")):
                if line not in j["warnings"]:
                    j["warnings"].append(line)
        print("  [解析] %s" % line)  # 同步打到控制台, 黑窗口可见

    try:
        with JOB_LOCK:
            JOBS[job]["state"] = "排队中"
            JOBS[job]["stage"] = "等待调度"
        with RUN_LOCK:
            with JOB_LOCK:
                JOBS[job]["state"] = "运行中"
                JOBS[job]["stage"] = "启动管线"
                JOBS[job]["started_at"] = time.time()
                JOBS[job]["updated_at"] = time.time()
            old = pipeline.log
            pipeline.log = _log
            try:
                argv = [pdf_path]
                doc = re.sub(r"\.pdf$", "", os.path.basename(pdf_path), flags=re.I)
                JOBS[job]["doc"] = doc
                t0 = time.time()
                pipeline.main(argv)
                final_json = os.path.join(OUT, doc, "metadata.json")
                ok = (JOBS[job]["channels"]["metadata"] != "error" and os.path.exists(final_json)
                      and os.path.getmtime(final_json) >= t0 - 2)
                fails = []
                if ok:
                    try:
                        with io.open(final_json, encoding="utf-8") as fh:
                            fails = json.load(fh).get("chain_failures") or []
                    except Exception:
                        fails = []
                with JOB_LOCK:
                    if not ok:
                        JOBS[job]["state"] = "error"
                        JOBS[job]["stage"] = "未生成本次最终 JSON"
                    elif fails:
                        JOBS[job]["state"] = "degraded"
                        JOBS[job]["stage"] = "阶段失败: " + ",".join(fails)
                    else:
                        JOBS[job]["state"] = "degraded" if JOBS[job]["warnings"] else "done"
                        JOBS[job]["stage"] = "已完成"
                    JOBS[job]["finished_at"] = time.time()
            except Exception as e:
                with JOB_LOCK:
                    JOBS[job]["state"] = "error"; JOBS[job]["err"] = str(e)
                    JOBS[job]["log"].append("ERROR: %s" % e)
                    JOBS[job]["logline"] = "ERROR: %s" % e
                    JOBS[job]["finished_at"] = time.time()
            finally:
                pipeline.log = old
    except BaseException as e:  # SystemExit/KeyboardInterrupt 等不是 Exception 的抬走
        JOBS[job]["state"] = "error"
        JOBS[job]["err"] = JOBS[job].get("err") or "任务异常终止: %s" % e
        raise
    finally:
        # 兜底: 任何没走到 done/error 的路径(含被抬走的线程)都不许把任务永远挂在"运行中"
        if JOBS[job]["state"] not in ("done", "degraded", "error"):
            JOBS[job]["state"] = "error"
            JOBS[job]["err"] = JOBS[job].get("err") or "任务异常终止"
        _reconcile_channels(JOBS[job])
        _settle_stages(JOBS[job], JOBS[job]["state"] in ("done", "degraded"))
        JOBS[job]["finished_at"] = JOBS[job].get("finished_at") or time.time()
        journal_terminal(job)


PAGE = u"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>三渠道解析对比工作台</title>
<style>body{font-family:"Microsoft YaHei";margin:0;background:#f4f5f7;color:#222}
header{background:#1f2937;color:#fff;padding:14px 22px}
header b{font-size:17px}
header span{color:#9ca3af;font-size:12px;margin-left:12px}
.wrap{max-width:1180px;margin:24px auto;padding:0 16px}
#drop{border:2px dashed #93c5fd;border-radius:12px;background:#fff;padding:30px 20px;text-align:center;color:#6b7280;transition:.15s;cursor:pointer}
#drop.over{border-color:#2563eb;background:#eff6ff;transform:scale(1.01)}
#drop b{color:#2563eb;font-size:18px}
#boardstatus{font-size:12px;color:#6b7280}
#boardstatus.online{color:#059669}
#boardstatus.offline{color:#dc2626}
#summary{display:grid;grid-template-columns:repeat(5,1fr);gap:10px;margin-bottom:12px}
.metric{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:12px 16px;display:flex;align-items:center;justify-content:space-between}
.metric span{font-size:12px;color:#6b7280}
.metric b{font-size:22px}
.metric .run{color:#2563eb}
.metric .ok{color:#059669}
.metric .warn{color:#d97706}
.metric .err{color:#dc2626}
#jobs{margin-top:12px}
#jobs .jrow{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:13px 15px;margin:10px 0;cursor:pointer;font-size:13px}
#jobs .jrow:hover{border-color:#2563eb}
#jobs .jrow.cur{border-color:#2563eb;box-shadow:0 0 0 2px #dbeafe}
.st{font-size:11px;border-radius:6px;padding:3px 9px;color:#fff;white-space:nowrap}
.st.run{background:#2563eb}
.st.que{background:#9ca3af}
.st.ok{background:#059669}
.st.warn{background:#d97706}
.st.err{background:#dc2626}
.channel.run{background:#dbeafe;color:#1d4ed8}
.channel.ok{background:#d1fae5;color:#047857}
.channel.warn{background:#fef3c7;color:#b45309}
.channel.err{background:#fee2e2;color:#b91c1c}
#jobs a{margin-left:12px;color:#2563eb;text-decoration:none}
.empty{background:#fff;border:1px dashed #d1d5db;border-radius:10px;padding:28px;text-align:center;color:#9ca3af;font-size:13px}
#cfgbtn{float:right;background:#374151;color:#e5e7eb;border:1px solid #4b5563;border-radius:8px;padding:6px 14px;cursor:pointer;font-size:13px}
#cfgbtn:hover{background:#4b5563}
#cfgpanel{display:none;position:fixed;right:0;top:0;height:100%;width:430px;background:#fff;box-shadow:-6px 0 24px rgba(0,0,0,.18);z-index:99;overflow:auto;padding:18px 22px}
#cfgpanel h3{font-size:15px;margin:0 0 4px}
#cfgpanel .sec{border:1px solid #e5e7eb;border-radius:10px;padding:10px 12px;margin:12px 0}
#cfgpanel .sec b{font-size:13px;color:#1f2937}
#cfgpanel label{display:block;font-size:12px;color:#6b7280;margin:8px 0 2px}
#cfgpanel input[type=text],#cfgpanel input[type=number],#cfgpanel input[type=password]{width:100%;box-sizing:border-box;border:1px solid #d1d5db;border-radius:6px;padding:6px 8px;font-size:13px}
#cfgpanel .tokens{padding-top:6px}
#cfgpanel .tokens button{border:0;border-radius:6px;padding:6px 9px;background:#eff6ff;color:#1d4ed8;cursor:pointer}
#cfgpanel .tokens>div{display:flex;align-items:center;gap:8px;margin-bottom:6px}
#cfgpanel .tokens span{min-width:24px;text-align:center;font-size:12px;font-weight:600}
#cfgpanel .tokens input{min-width:0}
#cfgpanel .tokens div button{background:transparent;color:#b42338;white-space:nowrap}
#cfgpanel .tokens button:disabled{color:#8692a0;cursor:default}
#cfgpanel .row{display:flex;gap:14px}
#cfgpanel .row>div{flex:1}
#cfgpanel .acts{position:sticky;bottom:0;background:#fff;padding:10px 0;display:flex;gap:10px}
#cfgpanel .acts button{flex:1;border:0;border-radius:8px;padding:9px 0;cursor:pointer;font-size:14px}
#savecfg{background:#2563eb;color:#fff}
#closecfg{background:#e5e7eb}
#cfgmsg{font-size:12px;color:#059669;min-height:16px}
@media(max-width:760px){#summary{grid-template-columns:repeat(2,1fr)}
.links{display:block;margin-top:6px}
header span{display:none}}
</style><link rel="stylesheet" href="/dashboard.css"></head><body>
<header class="topbar"><div class="brand"><div class="logo" aria-hidden="true">
<svg width="28" height="28" viewBox="0 0 24 24">
<path fill="#007e76" d="M2 6 12 1l10 5v5L12 6 2 11z"/>
<path fill="#24b7aa" d="M2 12.5 12 7.5l10 5V17L12 12 2 17z"/>
<path fill="#142e31" d="M2 18.5 12 14l10 4.5L12 23z"/>
</svg></div><div><b>三渠道解析对比工作台</b><small>PDF 解析、归一化与元数据流水线</small></div></div><button id="cfgbtn">渠道 API 配置</button></header>
<div class="wrap">
<div id="drop"><div class="pdf-icon">PDF</div><div class="upload-copy"><b>拖入 PDF 开始解析</b><span>也可以点击选择文件，或复制到 uploads 文件夹</span></div><span class="upload-action">选择 PDF →</span><input id="f" type="file" accept="application/pdf" style="display:none"></div>
<div class="boardtitle"><div><h2>任务总览</h2><p>集中查看任务进度、管道环节和渠道运行状态</p></div><span id="boardstatus">正在连接后台...</span></div>
<div id="summary"></div>
<div class="workspace">
 <aside class="panel"><div class="panel-head"><h3>任务列表</h3><span id="jobcount">0 个任务</span></div><div id="jobs"><div class="empty">正在读取任务...</div></div></aside>
 <section class="panel" id="detail"><div class="detail-empty">选择任务后查看管道状态</div></section>
</div>
<p class="tip">每 1.5 秒自动刷新 · 仅展示由本工作台启动的任务 · 解析结果保存在 out / 文档名</p>
</div>
<div id="toast" class="toast" role="status"></div>
<div id="cfgpanel">
 <h3>渠道 API 配置</h3>
 <p class="tip" style="margin:0">写入 channels.local.json，下个文档自动生效（pipeline 每次调用都会重读）。</p>
 <div id="cfgform"></div>
 <div id="cfgmsg"></div>
 <div class="acts"><button id="closecfg">取消</button><button id="savecfg">保存</button></div>
</div>
<script src="/app.js"></script></body></html>"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._send(200, PAGE)
        if self.path.startswith("/app.js"):
            fp = os.path.join(STATIC, "app.js")
            if os.path.isfile(fp):
                return self._send(200, io.open(fp, "rb").read(), "text/javascript; charset=utf-8")
            return self._send(404, "not found")
        if self.path.startswith("/dashboard.css"):
            fp = os.path.join(STATIC, "dashboard.css")
            if os.path.isfile(fp):
                return self._send(200, io.open(fp, "rb").read(), "text/css; charset=utf-8")
            return self._send(404, "not found")
        if self.path.startswith("/status"):
            q = re.search(r"job=([\w-]+)", self.path)
            job = q.group(1) if q else ""
            with JOB_LOCK:
                if job == "all":  # 批处理任务总览
                    items = [_public_job(k, j) for k, j in JOBS.items()][-30:]
                    return self._send(200, json.dumps({"all": items, "server_time": time.time()}, ensure_ascii=False), "application/json")
                if job == "latest":
                    job = list(JOBS.keys())[-1] if JOBS else ""  # 任意方式触发的任务都能在页面看到
                j = JOBS.get(job)
                data = _public_job(job, j) if j else {"state": "gone", "log": [], "doc": "", "err": ""}
                data["log"] = list(j.get("log", [])[-100:]) if j else []
            return self._send(200, json.dumps(data, ensure_ascii=False), "application/json")
        if self.path.startswith("/api/config"):
            import pipeline
            try:
                cfg = _public_cfg(_load_cfg(), _local_cfg(pipeline.LOCAL_CFG))
            except (OSError, ValueError, TypeError, AttributeError):
                return self._send(500, '{"ok":0}', "application/json")
            return self._send(200, json.dumps(cfg, ensure_ascii=False), "application/json")
        if self.path.startswith("/trial/"):   # NER 审计页等 trial 产物(static, 同 /out/ 越界守卫)
            rel = unquote(self.path[len("/trial/"):].split("?")[0])
            fp = os.path.abspath(os.path.join(TRIAL_ROOT, rel.lstrip("/").replace("/", os.sep)))
            if not (fp == TRIAL_ROOT or fp.startswith(TRIAL_ROOT + os.sep)):
                return self._send(403, "forbidden")
            if os.path.isfile(fp):
                ext = os.path.splitext(fp)[1].lower()
                return self._send(200, io.open(fp, "rb").read(), MIME.get(ext, "application/octet-stream"))
            return self._send(404, "not found")
        if self.path.startswith("/out/"):
            rel = unquote(self.path[len("/out/"):].split("?")[0])  # 中文文档名/文件名在 URL 里是 %XX 编码, 不解码必然 404
            fp = os.path.abspath(os.path.join(OUT, rel.lstrip("/").replace("/", os.sep)))
            if not (fp == OUT or fp.startswith(OUT + os.sep)):   # 解析后越界即拒(比删 ".." 子串可靠: 前者挡不住编码形式)
                return self._send(403, "forbidden")
            if os.path.isfile(fp):
                ext = os.path.splitext(fp)[1].lower()
                return self._send(200, io.open(fp, "rb").read(), MIME.get(ext, "application/octet-stream"))
            return self._send(404, "not found")
        self._send(404, "not found")
    def do_POST(self):
        if self.path.startswith("/api/retry"):
            q = re.search(r"doc=([^&]+)", self.path)
            chm = re.search(r"ch=(mineru|dots|paddle)", self.path)
            if not q or not chm:
                return self._send(400, json.dumps({"ok": 0, "err": "参数缺失(doc/ch)"},
                                                  ensure_ascii=False), "application/json")
            doc = re.sub(r"[^\w\-.一-鿿]+", "_", unquote(q.group(1)))
            ch = chm.group(1)
            pdf = os.path.join(UP, doc + ".pdf")
            if not os.path.isfile(pdf):
                return self._send(404, json.dumps(
                    {"ok": 0, "err": "uploads 里找不到 %s.pdf，无法重试" % doc}, ensure_ascii=False),
                    "application/json")
            # 清该渠道全部缓存(API 缓存+归档目录)强制重取; 其余渠道缓存秒回, 下游全链自动重跑
            for sub in (ch, ch + "_api"):
                d = os.path.join(OUT, doc, "raw", sub)
                if os.path.isdir(d):
                    shutil.rmtree(d, ignore_errors=True)
            jid = "retry-%x" % int(time.time() * 1000)
            if not _create_job_if_absent(jid, doc, rescue="retry:" + ch):
                with JOB_LOCK:
                    existing = _active_job_id(doc)
                return self._send(200, json.dumps(
                    {"ok": 1, "job": existing, "dedup": True}, ensure_ascii=False), "application/json")
            print("[retry] %s 渠道 %s 缓存已清, 重跑补齐(其余渠道走缓存)" % (doc, ch))
            threading.Thread(target=run_pipeline, args=(jid, pdf), daemon=True).start()
            return self._send(200, json.dumps({"ok": 1, "job": jid}, ensure_ascii=False),
                              "application/json")
        if self.path.startswith("/api/config"):
            n = int(self.headers.get("Content-Length", 0))
            if n <= 0 or n > 64 * 1024:
                return self._send(413, "bad request")
            try:
                updates = json.loads(self.rfile.read(n).decode("utf-8"))
                # Older browser tabs post blank placeholders with unrelated changes.
                # Only an explicit JSON null removes a saved token.
                for sec in API_SECTIONS:
                    data = updates.get(sec)
                    if isinstance(data, dict):
                        token_section = sec.removesuffix("_api") in ocr_credentials.CHANNELS
                        updates[sec] = {k: v for k, v in data.items()
                                        if k in PUBLIC_FIELDS or (token_section and ocr_credentials.token_number(k)
                                            and (v is None or isinstance(v, str) and v.strip()))}
                saved = _save_cfg(updates)
                return self._send(200, json.dumps({"ok": 1, "cfg": saved}, ensure_ascii=False), "application/json")
            except Exception as e:
                return self._send(400, json.dumps({"ok": 0, "err": str(e)}, ensure_ascii=False), "application/json")
        if not self.path.startswith("/upload"):
            return self._send(404, "not found")
        name = re.search(r"name=([^&]+)", self.path)
        name = name.group(1) if name else "upload.pdf"
        name = unquote(name)  # 中文名经过 URL 编码, 先解码再做字符过滤(模块头部已导入)
        name = re.sub(r"[^\w\-.一-鿿]+", "_", name) or "upload.pdf"
        if not name.lower().endswith(".pdf"): name += ".pdf"
        n = int(self.headers.get("Content-Length", 0))
        if n <= 0 or n > 200 * 1024 * 1024:
            return self._send(413, "file too large or empty")
        fp = os.path.join(UP, name)
        # 先落 .part 再判重: 直接写目标名会在判出重复前就把 uploads 里已有的同名文件覆盖掉,
        # 用户"试一下会不会重复"的动作本身就把原件换了。
        tmp = fp + ".part"
        with io.open(tmp, "wb") as f:
            left = n
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk: break
                f.write(chunk); left -= len(chunk)
        doc0 = doc_of(name)
        try:
            hits = archive.is_duplicate(tmp, name_hint=name)
        except ValueError as e:
            print("[upload] 归档索引损坏, 本次不判重:", e)
            hits = []
        if archive.is_archived(doc0) or hits:
            try:
                os.remove(tmp)
            except OSError:
                pass
            why = "已归档" if archive.is_archived(doc0) else hits[0]["reason"]
            return self._send(200, json.dumps(
                {"dup": 1, "doc": doc0, "msg": "该文献已在归档中（%s），已跳过" % why},
                ensure_ascii=False), "application/json")
        os.replace(tmp, fp)
        job = "%x" % int(time.time() * 1000)
        if not _create_job_if_absent(job, doc0):
            with JOB_LOCK:
                existing = _active_job_id(doc0)
            return self._send(200, json.dumps({"job": existing, "dedup": True}), "application/json")
        threading.Thread(target=run_pipeline, args=(job, fp), daemon=True).start()
        self._send(200, json.dumps({"job": job}), "application/json")

def _rescue_run(job, pdf, doc):
    """补跑包装: 先跑 pipeline 补齐渠道, 再刷新该文档的 merged 合并产物(快照一致性)"""
    run_pipeline(job, pdf)
    try:
        import merge_out
        merge_out.merge_doc(doc, os.path.join(OUT, doc))
        print("[rescue] %s merged 已随补跑刷新" % doc)
    except Exception as e:
        print("[rescue] merged 刷新失败 %s: %s" % (doc, e))

def rescue_scan():
    r"""失败渠道兜底补跑: out\<doc> 已有 metadata.json 但某渠道既无 raw\<ch> 也无 raw\<ch>_api
    (渠道从未成功获取), 且 uploads 里 PDF 还在 -> 自动重跑该文档。
    重跑走缓存: 成功渠道秒回, 只重取缺失渠道; 产物快照同步刷新。一次只补一个, 防并发重跑。
    只补"配了且还能取"的渠道: 禁用的 / 没 token 的渠道永远不会成功, 每轮扫到就重跑只会空转。"""
    try:
        import pipeline_io
        cfg = pipeline_io.load_cfg()
    except Exception:
        cfg = {}
    eligible = []
    for ch in ("mineru", "dots", "paddle"):
        sec = cfg.get(ch + "_api") or {}
        if not sec.get("enabled", True):
            continue
        if ch in ocr_credentials.CHANNELS and not ocr_credentials.routes(ch, sec):
            continue
        eligible.append(ch)
    if not eligible:
        return
    try:
        docs = os.listdir(OUT)
    except OSError:
        return
    for d in sorted(docs):
        dd = os.path.join(OUT, d)
        if not os.path.isdir(dd) or d.startswith("_"):
            continue
        if not os.path.exists(os.path.join(dd, "metadata.json")):
            continue  # 还没跑过的文档由 watch_uploads 的正常路径处理
        miss = [ch for ch in eligible
                if not os.path.exists(os.path.join(dd, "raw", ch))
                and not os.path.exists(os.path.join(dd, "raw", ch + "_api"))]
        if not miss:
            continue
        pdf = os.path.join(UP, d + ".pdf")
        if not os.path.exists(pdf):
            continue
        if RUN_LOCK.locked():
            return  # 有任务在跑, 下一轮再补
        jid = "rescue-%x" % int(time.time() * 1000)
        if not _create_job_if_absent(jid, d, rescue=",".join(miss)):
            continue
        print("[rescue] %s 缺渠道(%s), 自动重跑补齐" % (d, "/".join(miss)))
        threading.Thread(target=_rescue_run, args=(jid, pdf, d), daemon=True).start()
        return

def watch_uploads():
    """监视 uploads\\ 目录: 复制/移入/覆盖 PDF 即自动开工(无需拖拽手势)"""
    def mtime(fp):
        try: return os.path.getmtime(fp)
        except OSError: return -1
    seen = {}
    skip_logged = set()  # "文件无变化"只提示一次, 重复放同一文件不再刷屏
    for f in os.listdir(UP):  # 积压处理: 已产出且结果比PDF新的才算见过; 否则启动即补跑
        fp = os.path.join(UP, f)
        if not (f.lower().endswith(".pdf") and os.path.isfile(fp)): continue
        d = doc_of(f)
        final_json = os.path.join(ROOT, "out", d, "metadata.json")
        if os.path.exists(final_json) and os.path.getmtime(final_json) >= mtime(fp):
            seen[fp] = mtime(fp)
        elif archive.is_archived(d):
            # 已归档: 产物已搬去 archive/, 上面那条"产物比 PDF 新"永不成立。
            # 不在这里认下来, 启动即会把归档过的文档全部重跑一遍。
            seen[fp] = mtime(fp)
            print("[watch] 已归档, 跳过: %s" % f)
    print("[watch] 监视目录:", UP, "— 把 PDF 复制进来即可自动解析")
    while True:
        time.sleep(2)
        rescue_scan()  # 兜底: 渠道曾失败的文档自动补跑(每次只补一个, 有任务在跑则跳过)
        for f in os.listdir(UP):
            if not f.lower().endswith(".pdf"): continue
            fp = os.path.join(UP, f)
            mt = mtime(fp)
            if mt <= 0: continue
            if seen.get(fp) == mt:
                if fp not in skip_logged:
                    skip_logged.add(fp)
                    print("[watch] 文件无变化, 跳过(缓存命中): %s" % f)
                continue  # 内容未变(覆盖会改 mtime -> 触发重跑)
            skip_logged.discard(fp)
            time.sleep(1.2)  # 等写入完成(mtime 稳定)
            if mtime(fp) != mt: continue
            seen[fp] = mt
            jid = "%x" % int(time.time() * 1000)
            doc = doc_of(f)
            # 归档判重(2026-11-13): 已确认过的文献重新下载一次, 不该白跑一遍 OCR + LLM。
            # hash 命中=同一份文件, docid 命中=同名新版本, 两者都拦; 标题相似只提示不拦。
            try:
                hits = archive.is_duplicate(fp)
            except ValueError as e:
                print("[watch] 归档索引损坏, 本次不判重:", e)
                hits = []
            if archive.is_archived(doc) or hits:
                why = ("已归档" if archive.is_archived(doc) else hits[0]["reason"])
                print("[watch] 跳过重复(未归档处理): %s — %s" % (f, why))
                continue
            if not _create_job_if_absent(jid, doc):
                continue
            print("[watch] 检测到新文件:", f)
            threading.Thread(target=run_pipeline, args=(jid, fp), daemon=True).start()

class SingleServer(ThreadingHTTPServer):
    allow_reuse_address = False  # 禁止同端口重复绑定(Windows 的 SO_REUSEADDR 会允许多实例叠听!)

if __name__ == "__main__":
    LOCK = os.path.join(ROOT, "_server.lock")

    def _port_taken(p):
        import socket as _sk
        s = _sk.socket()
        s.settimeout(0.15)
        try:
            s.connect(("127.0.0.1", p))
            return True
        except OSError:
            return False
        finally:
            s.close()

    # 单实例: O_EXCL 原子创建(内核保证唯一), 无 check-then-act 竞态窗; 端口段探活
    # 双保险(防 PID 复用/残留锁误判)——任一段口有服务在答即退出, 绝不叠第二个
    # watch_uploads(两个服务并发解析同一篇会写坏产物, 13563526 实证)。
    for p in range(8765, 8775):
        if _port_taken(p):
            print("服务已在运行(见另一个控制台窗口), 请勿重复启动。")
            print("浏览器访问: http://127.0.0.1:%d" % p)
            sys.exit(0)
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode("ascii"))
        os.close(fd)
    except OSError:
        print("服务已在运行(_server.lock 存在), 请勿重复启动。")
        sys.exit(0)

    port = 0
    for off in range(10):  # 端口被占则自动顺延
        try:
            srv = SingleServer(("127.0.0.1", 8765 + off), H)
            port = 8765 + off
            break
        except OSError:
            continue
    if port:
        io.open(os.path.join(ROOT, "_server.port"), "w", encoding="ascii").write(str(port))
    if not port:
        print("错误: 8765-8774 端口全被占用"); sys.exit(1)
    url = "http://127.0.0.1:%d" % port
    print("=" * 60)
    print("  解析对比工作台已启动:", url)
    print("  用法1: 浏览器里把 PDF 拖入页面")
    print("  用法2: 把 PDF 复制到  %s" % UP)
    print("  本窗口保持开着服务才运行; 关闭窗口 = 停止服务")
    print("=" * 60)
    interrupted = recover_jobs()  # 台账里没写终态的任务, 恢复成可见的"进程重启中断"
    if interrupted:
        print("[台账] 已恢复 %d 条未完成的任务为进程重启中断" % interrupted)
    threading.Thread(target=watch_uploads, daemon=True).start()
    threading.Timer(5.0, rescue_scan).start()  # 启动即扫一遍: 上次会话渠道失败的文档自动补
    try:
        webbrowser.open(url)
    except Exception:
        pass
    srv.serve_forever()
