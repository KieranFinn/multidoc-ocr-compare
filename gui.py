# -*- coding: utf-8 -*-
"""多语种文献解析工作台（PySide6），用于查看任务状态、运行历史和重跑文档。

动机(2026-11-12): webapp 每次调试要新开浏览器窗口, 且 JOBS 是内存态, 服务一重启全部归 0。
本 GUI 的两条硬约束:
  状态从文件系统派生 — out/<doc>/metadata.json + raw/<ch>{,_api} 就是真值, 重启/断电都不丢;
  历史落盘追加 — gui_runs.jsonl 每跑一篇记一行(文档/起止/结果/渠道状态/触发方式)。

用法:  python gui.py   (或双击 启动GUI.bat)
"""
import asyncio
import io
import json
import os
import queue
import shutil
import tempfile
import threading
import time
from collections import Counter, deque


import archive
import qc
import stages
from workbench_jobs import Book
import ocr_capacity
import ocr_credentials
import pipeline_io
from desktop.ocr_dispatch import Lanes, Pending
import workspaces
import entview

# Windows spawn replays this entry point for every OCR worker. Keep Qt and its
# platform plugins out of workers (including jobs from a previous GUI version).
if __name__ == "__mp_main__":
    QMainWindow = object
else:
    from PySide6.QtCore import Qt, QTimer, QItemSelection, QItemSelectionModel, QSignalBlocker, QUrl, Signal
    from PySide6.QtGui import QDesktopServices, QShortcut
    from PySide6.QtWidgets import (QApplication, QFileDialog, QInputDialog, QMainWindow,
                                   QMenu, QMessageBox)
    from desktop import APP_NAME
    from desktop.dialogs import (ApiConfigWindow, ArchiveWindow, FlowWindow, NoteWindow,
                                 RatesWindow, confirm)
    import workbench_ui as ui
from docid import doc_of

ROOT = os.path.dirname(os.path.abspath(__file__))
UP = os.path.join(ROOT, "uploads")
OUT = os.path.join(ROOT, "out")
HIST_FP = os.path.join(ROOT, "gui_runs.jsonl")
NOTES_FP = os.path.join(ROOT, "gui_notes.json")
SINGLE_PORT = 8790   # 单实例互斥端口: bind 由内核原子完成, 无文件锁的 check-then-act 竞态窗
CH = ("mineru", "dots", "paddle")
CH_ZH = {"mineru": "MinerU", "dots": "dots.ocr", "paddle": "PaddleOCR"}

# 质检口径已抽到 qc.py(2026-11-13): 归档要在**搬走产物之前**把质检状态快照进索引,
# 而归档是 CLI 也能跑的路径, 不能为此把 Qt 拖进依赖链。
# 俄语文档还检查原刊核对标注和人工备注，三类实体仍为可选。
qc_of = qc.qc_of
QC_REQUIRED, QC_ONE_OF = qc.QC_REQUIRED, qc.QC_ONE_OF
QC_OPTIONAL = ("dataset", "funding", "software")   # 实体三类可选, 不参与报红


def qc_display(qr):
    issues = qr.get("issues") or []
    if issues == ["无 metadata.json"]:
        return "无元数据"
    if issues == ["metadata.json 解析失败"]:
        return "产物损坏"
    if "has_manual_note" in qr and qr.get("level") == "bad":
        return "未通过"
    if issues:
        return f"缺 {len(issues)} 项"
    return "通过" if qr.get("label") == "✔" else qr.get("label", "—")


def load_notes(fp=None):
    fp = fp or NOTES_FP
    try:
        with io.open(fp, encoding="utf-8") as fh:
            data = json.load(fh)
        return {str(k): str(v) for k, v in data.items() if str(v).strip()} if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_notes(notes, fp=None):
    fp = fp or NOTES_FP
    tmp = fp + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as fh:
        json.dump(notes, fh, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, fp)


def auto_note(qr):
    if (qr or {}).get("field_status"):
        return qr.get("source_note", "")
    issues = set((qr or {}).get("issues") or [])
    notes = []
    if issues & {"期刊", "出版年", "卷", "期"}:
        notes.append("原文未见年卷期/DOI证据")
    if "引文句/脚注" in issues:
        notes.append("原文未见文内引文/脚注证据")
    return "；".join(notes)


def fmt_duration(seconds):
    if seconds is None:
        return "-"
    seconds = int(seconds)
    if seconds < 60:
        return "%ds" % seconds
    if seconds < 3600:
        return "%dm%02ds" % (seconds // 60, seconds % 60)
    return "%dh%02dm" % (seconds // 3600, (seconds % 3600) // 60)


def channel_display(d):
    return " ".join("✔" if d["ch"][c] else "—" for c in CH)


def timing_display(recs):
    """时间分析列 = 该篇累计: OCR 累计(acquire 各次实跑之和, 缓存命中贡献~0) : LLM 累计(ner)"""
    recs = [r for r in (recs or []) if isinstance(r, dict)]
    if not recs:
        return "-"
    ocr = sum(int(r.get("ocr_s") or 0) for r in recs)
    llm = sum(int(r.get("llm_s") or 0) for r in recs)
    return "%s : %s" % (fmt_duration(ocr), fmt_duration(llm))


def _acquire_instance_sock(attempts=15, wait=0.3):
    """单实例: 独占本机端口即存活证明。bind 由内核原子完成, 无文件锁的 check-then-act 竞态窗。
    attempts>1: 一键重启时新老进程交接端口有空窗, 新进程重试等待(老进程退出即释放)。"""
    import socket
    for i in range(attempts):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", SINGLE_PORT))
            s.listen(1)
            return s
        except OSError:
            s.close()
            if i < attempts - 1:
                time.sleep(wait)
    return None


_WEBAPP_CACHE = [0.0, False]


def webapp_alive():
    """旧 web 服务(8765)与 GUI 同时监视 uploads 会并发跑同一篇、写坏产物(13563526 实证)——检出即提醒。

    2026-11-12 卡顿修复: 原来是 urllib urlopen(timeout=1.5), 对端不响应时每次"刷新"都卡满
    1.5s(实测 1.574s, 而刷新其余部分合计仅 0.05s)。改成 0.15s 的 TCP 连接探测(不发 HTTP,
    不做请求往返), 结果再缓存 30s, 连续点刷新不再重复探测。
    """
    import socket
    now = time.time()
    if now - _WEBAPP_CACHE[0] < 30:
        return _WEBAPP_CACHE[1]
    # webapp 绑定 8765 起、被占顺延至 8774(webapp.py 端口段), 只探 8765 会被绕过:
    # 服务落在 8766+ 时 GUI 不告警且再次拉起第二个 watch_uploads, 并发写坏同一篇(13563526 实证)。
    hint = None
    try:
        with io.open(os.path.join(ROOT, "_server.port"), encoding="ascii") as stream:
            hint = int(stream.read().strip())
    except (OSError, ValueError):
        pass
    order = ([hint] if hint else []) + [p for p in range(8765, 8775) if p != hint]
    port = None
    for p in order:
        s = socket.socket()
        s.settimeout(0.15)
        try:
            s.connect(("127.0.0.1", p))
            port = p
            break
        except OSError:
            pass
        finally:
            s.close()
    _WEBAPP_CACHE[:] = [now, port]
    return port


def _dir_has_files(d):
    try:
        with os.scandir(d) as it:   # 迭代器必须关闭, 否则 Windows 拖住目录句柄
            return any(True for _ in it)
    except (FileNotFoundError, NotADirectoryError):
        return False


def can_retry_missing(data):
    """The counter, filter and workspace-wide retry all use the same eligible set."""
    return bool(data.get("pdf") and data.get("miss"))


def _ch_done(doc, ch, out_dir=None):
    out_dir = out_dir or OUT
    return (_dir_has_files(os.path.join(out_dir, doc, "raw", ch + "_api"))
            or _dir_has_files(os.path.join(out_dir, doc, "raw", ch)))


def _ch_map(doc, out_dir=None):
    """{渠道: 是否完成} — 与 _ch_done 同判据, 但只 open 一次 raw/ 目录。

    2026-11-30 性能: 1124 工作区 5014 篇, 原做法每篇 3 渠道 × 2 次 scandir
    (15042 次目录打开)实测 1.59s; 一次 listdir(raw) 拿全部子目录名再在内存里
    比对, 实测 0.48s。只用于 scan_docs 的全库扫描; 单篇调用仍走 _ch_done。
    """
    out_dir = out_dir or OUT
    try:
        names = set(os.listdir(os.path.join(out_dir, doc, "raw")))
    except OSError:
        names = set()
    return {c: ((c + "_api") in names or c in names) for c in CH}


def _ner_done(dd, ner_root=None):
    return os.path.isfile(os.path.join(ner_root or workspaces.entity_root(os.path.dirname(dd)),
                                      "fds_extract", "ner_lite", os.path.basename(dd), "ner_lite.json"))


def scan_document(doc, pdf, out_dir, ner_root):
    """Use the same filesystem evidence for both live updates and full scans."""
    dd = os.path.join(out_dir, doc)
    final_json = os.path.join(dd, "metadata.json")
    ch = _ch_map(doc, out_dir)
    done_at = os.path.getmtime(final_json) if os.path.exists(final_json) else None
    miss = [c for c in CH if not ch[c]]
    if done_at is None:
        state = "未完成" if _dir_has_files(dd) else "未跑"
    elif miss:
        state = "缺渠道"
    elif not os.path.isfile(os.path.join(dd, "metadata.json")):
        state = "未完成"
    else:
        state = "完成"
    return {"pdf": pdf, "state": state, "ch": ch,
                 "done_at": done_at, "miss": miss, "ner": _ner_done(dd, ner_root)}


def scan_docs(up=None, out_dir=None, ner_root=None, include_archived=True, arch_root=None):
    """文件系统派生的文档状态(真值): 未跑/未完成/缺渠道/完成 + 渠道勾选 + 完成时间。


    已归档的文档不出现在工作台(2026-11-13): 归档把 PDF 与 out/ 都移走了, 但索引是权威凭据,
    所以先按索引过滤一遍——否则手工把产物挪回来、或只归档了 PDF, 就会漏成一条"无PDF"的僵尸行。
    """
    up, out_dir = up or UP, out_dir or OUT
    ner_root = ner_root or workspaces.entity_root(out_dir)
    try:
        done_docs = archive.archived_set(arch_root) if include_archived else set()
    except ValueError:
        done_docs = set()      # 索引损坏: 宁可多显示几条, 也不能让所有文档凭空消失
    docs = {}
    for f in sorted(os.listdir(up)) if os.path.isdir(up) else []:
        if not f.lower().endswith(".pdf"):
            continue
        doc = doc_of(f)
        if doc in done_docs:
            continue
        docs[doc] = scan_document(doc, os.path.join(up, f), out_dir, ner_root)
    # out/ 里有产物但 uploads 里 PDF 已没了的(清库残留), 也列出来只读展示
    if os.path.isdir(out_dir):
        for d in sorted(os.listdir(out_dir)):
            if d in docs or d.startswith("_") or d in done_docs:
                continue
            if not os.path.isdir(os.path.join(out_dir, d)):
                continue
            final_json = os.path.join(out_dir, d, "metadata.json")
            if not os.path.exists(final_json):
                continue
            docs[d] = {"pdf": None, "state": "无PDF",
                       "ch": _ch_map(d, out_dir),
                       "done_at": os.path.getmtime(final_json), "miss": [],
                       "ner": _ner_done(os.path.join(out_dir, d), ner_root)}
    return docs


def verbose_run_log():
    return os.environ.get("KCI_VERBOSE_LOG") == "1"


_MILESTONE_LABELS = {"acquire": "OCR", "merge": "合并", "unify": "归一化"}
GUI_LOG_QUEUE_LIMIT = 2048


def keep_run_log(message):
    return (verbose_run_log() or stages.is_log_alert(str(message))
            or "MinerU 语言 ·" in str(message)
            or (str(message).startswith("[OCR 并发]") and "排队" not in str(message)))


def run_state(record):
    if record.get("ok"):
        return "完成"
    if record.get("incomplete") and not record.get("err") and "fail" not in (record.get("stages") or {}).values():
        return "待续跑"
    return "失败"


def pending_stages(record):
    return "、".join(stages.BY_ID[s][2] if s in stages.BY_ID else str(s)
                    for s in record.get("incomplete") or ())


def history_text(record):
    state = run_state(record)
    details = pending_stages(record) if state == "待续跑" else record.get("err")
    return (f"{record.get('started', '')}   {record.get('trigger', '')}   {state}"
            + (f"  {details}" if details else ""))


def _log_priority(line):
    if line.startswith(("[完成]", "[待续跑]", "[失败]", "[停止]", "[提醒]", "[扫描] 失败")):
        return 2
    if stages.is_log_alert(line) or stages.is_log_alert(line.partition("] ")[2]):
        return 2
    if line.startswith("[复核]") and ("失败" in line or "补跑" in line):
        return 2
    if line.startswith(("[OCR]", "[合并]", "[归一化]", "[元数据]", "[复核]", "[批量]")):
        return 1
    return 0


class _LogBuffer:
    """GUI 日志缓冲。满时先让出低优先级位置，始终不阻塞生产线程。"""

    def __init__(self, limit=GUI_LOG_QUEUE_LIMIT):
        self.limit = limit
        self.rows = deque()
        self.lock = threading.Lock()
        self.omitted = 0

    def append(self, root, line, priority):
        with self.lock:
            if len(self.rows) >= self.limit:
                self.omitted += 1
                victim = next((i for i, (_, _, queued) in enumerate(self.rows) if queued < priority),
                              None) if priority else None
                if victim is not None:
                    del self.rows[victim]
                elif priority == 2:
                    self.rows.popleft()
                else:
                    return
            self.rows.append((root, line, priority))

    def take(self, limit):
        with self.lock:
            rows = [self.rows.popleft()[:2] for _ in range(min(limit, len(self.rows)))]
            omitted, self.omitted = self.omitted, 0
        return rows, omitted


def load_history(fp=None):
    """gui_runs.jsonl → {doc: [记录...]}(按时间序); 文件损坏时跳过坏行。"""
    fp = fp or HIST_FP
    hist = {}
    if not os.path.exists(fp):
        return hist
    with io.open(fp, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict):
                hist.setdefault(r.get("doc") or "", []).append(r)
    return hist


def stubborn_retries(doc, hist, miss):
    """缺失渠道里"连续失败次数"的最大值——用于重试队列后置。

    历史每条记录带 channels{c:bool}；从最近一次往前数，直到某次该渠道成功为止。
    老记录没有 channels 字段就跳过，不把它当成成功也不当成失败。
    """
    worst = 0
    for c in miss:
        n = 0
        for r in reversed(hist.get(doc) or []):
            ch = r.get("channels") or {}
            if c not in ch:
                continue
            if ch[c]:
                break
            n += 1
        worst = max(worst, n)
    return worst


# 仅控制本地渲染、合并等计算。自动调度的 OCR 请求和排队文档不占这些进程。
DEFAULT_PARALLEL = 5
PREFS_FP = os.path.join(ROOT, ".gui_prefs.json")


def load_prefs():
    try:
        with io.open(PREFS_FP, encoding="utf-8") as fh:
            prefs = json.load(fh) or {}
            prefs.pop("parallel", None)
            return prefs
    except Exception:
        return {}


def save_prefs(d):
    # Both the CLI and the GUI read this file. Never expose a partially written JSON document.
    path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False,
                                         dir=os.path.dirname(PREFS_FP), prefix=".gui_prefs.") as fh:
            path = fh.name
            json.dump(d, fh, ensure_ascii=False, indent=1)
        os.replace(path, PREFS_FP)
        return True
    except (OSError, ValueError, TypeError):
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
        return False


def append_history(rec, fp=None):
    with io.open(fp or HIST_FP, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


class Runner(object):
    """按工作区并发执行阶段子集; 成功渠道走缓存, 只有 clear 指定的渠道重取。

    状态控制三原则(2026-11-12 全面检修):
      同 doc 去重 — 运行中/排队中的文档拒绝重复入队(连点防并发写同一产物);
      单任务异常隔离 — BaseException 级捕获 + finally task_done, 一个任务崩了工作线程照跑;
      忙→闲转换压后 — 查看器重建完成才置闲, 下一任务不会撞上上一任务 trailing 写盘,
      自动刷新也只会看到落定状态。

    阶段化(2026-11-12 晚): 入队单位从"整条链"变成"阶段子集", 由 stages.py 执行并按序
    依赖校验; 全链预设等价于原 pipeline.main, 后链子集秒级完成。
    """

    def __init__(self, log, parallel=None, out_root=None, history_fp=None):
        self.log = log
        self.receipts_ready = None
        self.on_result = None
        self.out_root = out_root or OUT
        self.history_fp = history_fp or HIST_FP
        self.q = queue.Queue()          # (doc, pdf, ids, clear_tuple, trigger, generation)
        self.running = {}               # doc -> (trigger, started): 并发下"当前在跑"是一个集合
        self.queued = set()             # 运行中+排队中的 doc(去重)
        self._review_docs = {}          # out_root -> 已完成、待在队列清空后复核的文档
        self._submitting_batches = 0
        self._automatic = parallel is None
        self._lanes = Lanes()
        self._lookups_waiting = set()
        self._local = set()
        self._finishing = set()
        self._closed = False
        self._wake = asyncio.Event()
        self._io_loop = None
        try:
            self.parallel = max(1, int(parallel or DEFAULT_PARALLEL))
        except (TypeError, ValueError, OverflowError):
            self.parallel = DEFAULT_PARALLEL
        self.lock = threading.Lock()
        self._forced = set()
        self._generation = 0
        self._stop_requested = False
        self._stop_cancelled = 0
        self._batch_start = None
        self._batch_finished = 0
        self._timing_ocr = 0
        self._timing_llm = 0
        self._hist_lock = threading.Lock()   # gui_runs.jsonl 追加: 并发下多线程同时写会交错
        threading.Thread(target=self._loop, daemon=True).start()

    # 本地阶段由独立子进程执行。桌面调度器和异步网络客户端随工作台启动加载。

    def submit(self, doc, pdf, ids, trigger="重跑", clear=(), field_review=False, *, force=False, lookup=False):
        with self.lock:
            if self._stop_requested or self._closed:
                self.log("[停止] %s 未提交：正在等待当前任务跑完" % doc)
                return False
            if doc in self.queued:
                self.log("[队列] %s 已有任务在跑/排队, 跳过重复提交" % doc)
                return False
            if not self.queued:
                self._batch_start = time.monotonic()
                self._batch_finished = 0
            self.queued.add(doc)
            if lookup:
                self._lookups_waiting.add(doc)
            self._forced.discard(doc)
            if force or clear:
                self._forced.add(doc)
            self.q.put((doc, pdf, tuple(ids), tuple(clear), trigger, self._generation,
                        self.out_root, self.history_fp, field_review))
            announce = not self._submitting_batches or verbose_run_log()
        self._signal()
        if announce:
            self.log("[队列] %s 已加入 (%s · %d 段)" % (doc, trigger, len(ids)))
        return True

    def submit_many(self, jobs, *, force=False):
        with self.lock:
            self._submitting_batches += 1
        try:
            # Do not strand saved receipts behind a full pre-upload queue.
            saved = Book(self.out_root).receipt_times()
            def lookup(job):
                return job[0] in saved and "acquire" in job[2]
            if saved:
                jobs = sorted(jobs, key=lambda job: not lookup(job))
            return sum(self.submit(*job, force=force, lookup=lookup(job)) for job in jobs)
        finally:
            with self.lock:
                self._submitting_batches -= 1
            self._review_if_idle()

    def stop_after_current(self):
        """取消未启动的请求，已发出的请求仍写回缓存。"""
        with self.lock:
            if self._stop_requested:
                return len(self.running), self._stop_cancelled
            self._stop_requested = True
            self._generation += 1
            self._stop_cancelled = 0
            while True:
                try:
                    job = self.q.get_nowait()
                except queue.Empty:
                    break
                self._stop_cancelled += 1
                self._done(job[0], cancelled=True)
            for item, drained in self._lanes.cancel_waiting():
                self._stop_cancelled += 1
                if drained:
                    self._done(item.doc, cancelled=True)
            running = len(self.running) + len(self._lanes.ready)
            cancelled = self._stop_cancelled
            self._stop_requested = bool(self.queued)
        self._signal()
        self.log("[停止] 已取消排队 %d 篇，等待当前 %d 篇跑完" % (cancelled, running))
        self._review_if_idle()
        return running, cancelled

    def is_stopping(self):
        with self.lock:
            return self._stop_requested

    def timing_totals(self):
        with self.lock:
            return self._timing_ocr, self._timing_llm

    def ocr_waits(self):
        with self.lock:
            return self._lanes.stats()

    def channel_details(self):
        with self.lock:
            return {doc: item.progress() for doc, item in self._lanes.jobs.items()}

    def _remote_waits(self):
        # Caller holds the runner lock. Keep ownership distinct from actual work.
        return {doc: state for doc, item in self._lanes.jobs.items()
                if doc in self.running and (state := item.remote_wait())}

    def cloud_waits(self):
        with self.lock:
            return self._remote_waits()

    def _next_local(self):
        if self._closed and not self.queued:
            return False
        if not self._automatic and len(self._local) + len(self._finishing) >= self.parallel:
            return None
        # A long merge/NER batch must not prevent other PDFs from reaching the upload queues.
        if self._lanes.ready and len(self._finishing) < self.parallel:
            item = self._lanes.ready.popleft()
            args = item.args
            self._finishing.add(item.doc)
        else:
            # Leave work in the input queue while every provider has a backlog.
            # As soon as any lane needs work, prepare more, regardless of the
            # number of documents still waiting for a slower lane.
            if self._stop_requested or len(self._local) >= self.parallel:
                return None
            if not self._lookups_waiting and all(self._lanes.queues.values()):
                with self.q.mutex:
                    head = self.q.queue[0] if self.q.queue else None
                if head and "acquire" in head[2]:
                    return None
            try:
                job = self.q.get_nowait()
            except queue.Empty:
                return None
            doc, pdf, ids, clear, trigger, _, out_root, history_fp, field_review = job
            self._lookups_waiting.discard(doc)
            args = (doc, pdf, ids, clear, trigger, out_root, history_fp, field_review)
            item = None
            self._local.add(doc)
        self.running[args[0]] = (args[4], time.time())
        return (*args, item)

    def _signal(self):
        loop = self._io_loop
        if loop is not None:
            loop.call_soon_threadsafe(self._wake.set)

    def close(self):
        with self.lock:
            self._closed = True
        self._signal()

    def _loop(self):
        asyncio.run(self._dispatch())

    async def _dispatch(self):
        """One event loop per workspace, regardless of the number of remote jobs."""
        self._io_loop = asyncio.get_running_loop()
        requests = set()
        try:
            while True:
                self._wake.clear()
                with self.lock:
                    claims = list(self._lanes.claims())
                    args = self._next_local()
                for channel, item in claims:
                    task = asyncio.create_task(self._provider(channel, item))
                    requests.add(task)
                    task.add_done_callback(requests.discard)
                if args is False:
                    return
                if args:
                    try:
                        threading.Thread(target=self._task, args=args, daemon=True).start()
                    except RuntimeError as exc:
                        self.log("[异常] %s 未启动: %s" % (args[0], exc))
                        with self.lock:
                            self._done(args[0])
                        self._notify()
                if args or claims:
                    await asyncio.sleep(0)
                else:
                    await self._wake.wait()
        finally:
            self._io_loop = None

    async def _provider(self, channel, item):
        def log(line):
            if keep_run_log(line):
                self.log("[%s] %s" % (item.doc, line))

        def start():
            with self.lock:
                if not self._lanes.start(channel, item):
                    return False
                self.running.setdefault(item.doc, (item.args[4], time.time()))
            self._wake.set()
            return True

        def phase(name):
            with self.lock:
                item.phases[channel] = name

        def backlog():
            with self.lock:
                return channel in self._lanes.claiming or bool(self._lanes.queues[channel])

        source = retry = None
        redirected = False
        deadline = item.retry_deadlines.get(channel)

        def cancelled():
            return item.cancelled or (deadline is not None and time.monotonic() >= deadline)

        try:
            from desktop import ocr_http
            if self.receipts_ready is not None and not self.receipts_ready.is_set():
                await asyncio.to_thread(self.receipts_ready.wait)
            source = await ocr_http.fetch(item.request(channel), item.args[5], log,
                                          cancelled=cancelled, start=start, phase=phase, backlog=backlog)
            if source is ocr_http.NEEDS_UPLOAD:
                source = None
                with self.lock:
                    redirected = self._lanes.redirect_lookup(channel, item)
            if not source and not item.cancelled and cancelled():
                self.log("[警告] %s · %s 等待限流解除超时，保留已有结果" % (item.doc, channel))
        except ocr_capacity.Rejected as exc:
            retry = exc.timeout
        except Exception as exc:
            self.log("[警告] %s · %s 取数失败 · %s" % (item.doc, channel, exc))
        finally:
            if redirected:
                self._notify()
            else:
                self._provider_done(channel, item, source, retry)

    def _provider_done(self, channel, item, source, retry):
        with self.lock:
            retrying = (retry is not None and not self._stop_requested
                        and self._lanes.retry(channel, item, retry))
            cancelled = not retrying and self._lanes.finish(channel, item, source)
            if not item.active:
                self.running.pop(item.doc, None)
            if cancelled:
                self._done(item.doc, cancelled=True)
        if retry is not None:
            message = "限流未受理，稍后自动重试" if retrying else "限流未受理，停止重试"
            self.log("[OCR 并发] %s · %s %s" % (item.doc, channel, message))
        self._notify()

    def _done(self, doc, *, cancelled=False):
        """Called once under lock for each submit, including paused and cancelled work."""
        self.queued.discard(doc)
        self._lookups_waiting.discard(doc)
        self._forced.discard(doc)
        self._lanes.jobs.pop(doc, None)
        self._local.discard(doc)
        self._finishing.discard(doc)
        self.running.pop(doc, None)
        if not cancelled:
            self._batch_finished += 1
        self.q.task_done()

    def _notify(self):
        with self.lock:
            stopped = self._stop_requested and not self.queued
            if stopped:
                self._stop_requested = False
        self._signal()
        if stopped:
            self.log("[停止] 当前任务已跑完，可以重新提交")
        self._review_if_idle()

    def _active_count(self):
        with self.lock:
            return len(self.running)

    def _task(self, doc, pdf, ids, clear, trigger, out_root, history_fp, field_review=False, pending=None):
        result = None
        try:
            result = self._run_one(doc, pdf, ids, clear, trigger, out_root, history_fp, field_review, pending)
        except BaseException as e:
            self.log("[异常] %s 任务抛出: %s" % (doc, e))
        finally:
            with self.lock:
                if isinstance(result, Pending) and not self._stop_requested:
                    self._local.discard(doc)
                    self.running.pop(doc, None)
                    self._lanes.park(result)
                else:
                    cancelled = isinstance(result, Pending)
                    if cancelled:
                        self._stop_cancelled += 1
                    self._done(doc, cancelled=cancelled)
            self._notify()

    def _review_if_idle(self):
        with self.lock:
            if self.queued or self._submitting_batches or not self._review_docs:
                return
            batches, self._review_docs = self._review_docs, {}

        def review():
            for root, docs in batches.items():
                stages.review_layout_signals(root, list(docs), self.log, quiet=not verbose_run_log())

        threading.Thread(target=review, daemon=True).start()

    def _run_one(self, doc, pdf, ids, clear, trigger, out_root=None, history_fp=None, field_review=False,
                 pending=None):
        out_root, history_fp = out_root or self.out_root, history_fp or self.history_fp
        for ch in (() if pending else clear):
            for sub in (ch, ch + "_api"):
                d = os.path.join(out_root, doc, "raw", sub)
                if os.path.isdir(d):
                    shutil.rmtree(d, ignore_errors=True)
            if verbose_run_log():
                self.log("[重取] %s 渠道 %s 缓存已清" % (doc, ch))
        t0 = pending.started if pending else time.time()

        # 一篇一子进程: 子进程里 stdout/stderr 全部经 queue 回流, 所以这里只需给日志加篇名,
        # 并发时才知道哪一行属于哪篇。pipeline.log 的猴补丁不再需要(全局状态不能跨进程)。
        milestones = set()

        def _hook(s):
            line = str(s)
            if keep_run_log(s):
                self.log("[%s] %s" % (doc, line))
                return
            milestone = stages.STAGE_MILESTONE.match(line)
            if milestone:
                stage, seconds, detail = milestone.groups()
                if stage == "acquire":
                    detail = detail.removeprefix("已获取: ")
                    if seconds != "0":
                        detail += " · %ss" % seconds
                elif stage == "merge":
                    detail = detail.removeprefix("merged: ").replace(" / ", " · ")
                self.log("[%s] %s · %s" % (_MILESTONE_LABELS[stage], doc, detail))
                milestones.add(stage)
            elif line == "[阶段] ner 实体抽取 …":
                self.log("[实体] %s · 开始抽取" % doc)
            elif line == "[阶段] %s layoutx 元数据 …" % stages.ACTIVE_METADATA_ID:
                self.log("[元数据] %s · 开始抽取" % doc)

        job = {"doc": doc, "ids": list(ids), "pdf": pdf, "field_review": field_review,
               "workbench": bool(pdf), "review_scope": "binary", "force": doc in self._forced,
               "ocr_scheduling": "independent"}
        if pending:
            pending.resume(job)
        try:
            res = stages.run_one_child(job, log=_hook, out_root=out_root)
        except Exception as e:   # stages.run_one_child 内部已兜异常; 这里兜它自己(如进程起不来)
            res = {"ok": False, "results": {}, "error": str(e)[:200]}
        if pending:
            pending.combine(res)
        elif res.get("ocr_pending"):
            args = (doc, pdf, ids, clear, trigger, out_root, history_fp, field_review)
            res["ocr_pending"]["receipts"] = Book(out_root).receipt_times(doc).get(doc, {})
            return Pending(args, t0, res)
        resumed = res.get("resumed", [])
        ok = bool(res.get("ok")) and not res.get("incomplete")
        stage_results = res.get("results") or {}
        odps_synced = False
        if stages.ACTIVE_METADATA_ID in resumed or stage_results.get(stages.ACTIVE_METADATA_ID, {}).get("ok"):
            try:
                from odps.workbench_sync import refresh_document
                odps_synced = refresh_document(doc, out_root)
            except Exception as error:
                self.log("[警告] %s ODPS 同步失败: %s" % (doc, error))
        stage_elapsed = {k: int(v.get("elapsed") or 0) for k, v in stage_results.items()}
        ocr_s = stage_elapsed.get("acquire", 0)
        llm_s = stage_elapsed.get("ner", 0)
        with self.lock:
            self._timing_ocr += ocr_s
            self._timing_llm += llm_s
            parallel = len(self.running) if self._automatic else self.parallel
            if stages.needs_signal_review(res):
                self._review_docs.setdefault(out_root, set()).add(doc)
        rec = {"doc": doc, "trigger": trigger, "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)),
               "elapsed_s": int(time.time() - t0), "ok": ok, "err": res.get("error") or None,
               "selected": list(ids), "resumed": resumed, "incomplete": res.get("incomplete", []), "parallel": parallel, "field_review": field_review,
               "ocr_s": ocr_s, "llm_s": llm_s, "stage_elapsed": stage_elapsed,
               "stages": {k: ("ok" if v.get("ok") else ("skip" if v.get("skipped") else "fail"))
                          for k, v in stage_results.items()},
               "channels": {c: _ch_done(doc, c, out_root) for c in CH}}
        with self._hist_lock:
            append_history(rec, history_fp)
        if self.on_result is not None:
            self.on_result(doc, pdf, rec)
        completed = sum(result.get("ok", False) for result in stage_results.values())
        state = run_state(rec)
        parts = [f"[{state}] {doc}",
                 "%d/%d 段成功" % (completed, len(ids)), "总耗时 %ds" % rec["elapsed_s"]]
        if resumed:
            parts[1] = "复用 %d 段 · 新完成 %d 段" % (len(resumed), completed)
        if state == "待续跑":
            parts[1] = f"已执行 {completed}/{len(ids)} 段" if not resumed else f"复用 {len(resumed)} 段 · 执行 {completed} 段"
            parts.append("待续跑 " + pending_stages(rec))
        if ("acquire" in stage_results and "acquire" not in milestones
                and not stage_results["acquire"].get("skipped")):
            sources = stage_results["acquire"].get("log_details", {}).get("ocr_sources")
            if sources and all(sources.get(channel) == "API缓存" for channel in CH):
                parts.append("OCR 三路缓存")
            else:
                count = "（%d/%d 路）" % (len(sources), len(CH)) if sources is not None else ""
                parts.append("OCR %ds%s" % (ocr_s, count))
        if "ner" in stage_results and not stage_results["ner"].get("skipped"):
            parts.append("实体 LLM %ds" % llm_s)
        if stages.ACTIVE_METADATA_ID in stage_elapsed and stage_results[stages.ACTIVE_METADATA_ID].get("ok"):
            parts.append("元数据 %ds" % stage_elapsed[stages.ACTIVE_METADATA_ID])
        details = stage_results.get(stages.ACTIVE_METADATA_ID, {}).get("log_details") or {}
        gate = details.get("fieldgate")
        if gate:
            language = gate.get("language", "韩文")
            method = "二分类" if language == "韩文" else "OCR 证据筛查"
            parts.append("%s · %s命中 %d 项 · AI 送审 %d 项 · 采纳修改 %d 项" % (
                language, method,
                len(gate.get("requested") or []), len(gate.get("sent") or []),
                len(gate.get("changed") or [])))
            outcome = {"local_only": "仅本地筛查", "not_required": "无需 AI 复核",
                       "unconfigured": "AI 未配置", "unavailable": "AI 调用失败",
                       "invalid_json": "AI 答复格式无效", "validation_failed": "复核校验失败",
                       "gate_failed": "疑点筛查失败"}.get(gate.get("status"))
            if gate.get("reason") == "no_profile":
                outcome = "跳过 AI 复核，未匹配语种规则"
            elif gate.get("reason") == "missing_korean_source":
                outcome = "跳过韩语复核，缺少标准工作区的原刊 PDF"
            elif gate.get("reason") == "no_verified_variant":
                outcome = "未发现可交叉核实的 OCR 候选"
            elif gate.get("manual"):
                outcome = "保留原刊，待人工核对 " + "、".join(gate["manual"])
            if outcome:
                parts.append(outcome)
        if odps_synced:
            parts.append("ODPS 报告与弹窗已同步")
        if stage_results.get("viewer", {}).get("ok") or (stage_results.get(stages.ACTIVE_METADATA_ID, {})
                .get("log_details", {}).get("viewer_refreshed")):
            parts.append("对照查看器已更新")
        elif "viewer" not in ids and any(stage_results.get(stage, {}).get("ok")
                                         for stage in (*stages.META_IDS, "ner")):
            parts.append("查看器待重建")
        if not ok:
            failed = next((stage for stage, result in stage_results.items()
                           if not result.get("ok") and not result.get("skipped")), None)
            if failed:
                parts.append(stages.BY_ID[failed][2] if failed in stages.BY_ID else failed)
            if rec["err"]:
                parts.append(" ".join(rec["err"].split()))
        self.log(" · ".join(parts))
        quality = stage_results.get("unify", {}).get("log_details", {}).get("quality_warning")
        if quality and "unify" not in milestones:
            self.log("[提醒] %s · %s" % (doc, quality))

    def view_snapshot(self):
        with self.lock:
            return frozenset(self.running), frozenset(self.queued)

    def status(self, *, include_channels=True):
        with self.lock:
            docs = sorted(self.running)
            cloud = len(self._remote_waits())
            stopping = self._stop_requested
            cancelled = self._stop_cancelled
            remaining = len(self.queued)
            finished = self._batch_finished
            elapsed = time.monotonic() - self._batch_start if self._batch_start is not None else 0
        n = remaining - len(docs)
        if stopping:
            return "正在停止：等待当前 %d 篇跑完 · 已取消排队 %d 篇" % (len(docs), cancelled)
        if remaining:
            text = "已结束 %d/%d 篇 · 运行 %d · 本地排队 %d · 等待云端 %d" % (
                finished, finished + remaining, len(docs) - cloud, n, cloud)
            text += " · 分渠道自动调度" if self._automatic else " · 手动并发 %d 篇" % self.parallel
            if include_channels:
                text += " · OCR 上传/当前并发 " + ocr_capacity.summary()
            if finished >= 3 and elapsed >= 10:
                text += " · %.1f 篇/分 · 预计剩余 %s" % (
                    60 * finished / elapsed, fmt_duration(max(1, round(remaining * elapsed / finished))))
            if docs and include_channels:
                text += " ｜ " + ", ".join(docs[:2]) + (" …" if len(docs) > 2 else "")
            return text
        return "空闲 · 自动调度 · 排队 %d" % n

    def is_busy(self):
        with self.lock:
            return bool(self.queued)

    def elapsed(self):
        """最久那篇已跑几秒(心跳用它: 并发下每篇起点不同, 报最大值才知道有没有真卡住)。"""
        with self.lock:
            ts = [v[1] for v in self.running.values()]
        return int(time.time() - min(ts)) if ts else 0

    def cur_doc(self):
        with self.lock:
            docs = sorted(self.running.keys() - self._remote_waits().keys())
        return (", ".join(docs[:3]) + (" …" if len(docs) > 3 else "")) if docs else ""


API_CONFIG_SCHEMA = [
    ("mineru_api", "MinerU 云端 API", [
        ("tokens", "访问令牌", "tokens"),
        ("model_version", "模型版本", ("pipeline", "vlm", "MinerU-HTML")),
        ("language", "识别语言", "text"), ("is_ocr", "启用 OCR（默认关=非OCR）", "bool"),
        ("enable_formula", "公式识别", "bool"), ("enable_table", "表格识别", "bool"),
        ("timeout", "超时（秒）", "int"),
    ]),
    ("paddle_api", "PaddleOCR 云端 API", [
        ("tokens", "访问令牌", "tokens"), ("model", "模型", "text"),
        ("base", "API 地址", "text"), ("timeout", "超时（秒）", "int"),
    ]),
    ("dots_api", "dots.ocr 云端 API", [
        ("base", "实例地址", "text"), ("model", "模型", ("auto", "dots.ocr2", "dots.mocr", "dots.mocr-svg")),
        ("prompt", "Prompt 键", "text"), ("timeout", "超时（秒）", "int"),
    ]),
]


def workbench_flow(ids, field_review=False):
    """Show the local screening and optional review in execution order."""
    names = {"render": "渲染", "acquire": "OCR 取数", "merge": "合并",
             "unify": "归一化", "m3": "跨页拼接", "ner": "NER 实体抽取",
             "viewer": "查看器"}
    steps = []
    for sid in stages.ORDER:
        if sid not in ids:
            continue
        if sid == stages.ACTIVE_METADATA_ID:
            steps.extend(["字段抽取", "疑点筛查（韩语二分类，俄法葡核对 OCR）"])
            if field_review:
                steps.append("AI 复核疑点")
        else:
            steps.append(names.get(sid, stages.BY_ID[sid][2]))
    if not steps:
        return "未选择阶段"
    suffix = "（调用外部模型）" if "ner" in ids or (field_review and stages.ACTIVE_METADATA_ID in ids) else (
        "（AI 复核关闭）" if stages.ACTIVE_METADATA_ID in ids else "")
    return " → ".join(steps) + suffix


def workbench_presets():
    for label, ids in stages.PRESETS:
        if list(ids) == list(stages.ORDER):
            label = "全流程 · 含 OCR、NER 和 AI 复核"
        elif list(ids) == list(stages.LEAN_IDS):
            label = "本地重提取 · 筛查疑点，不调用 AI"
        elif list(ids) == list(stages.POST_IDS):
            label = "NER 实体抽取 + 本地筛查"
        yield label, ids, list(ids) == list(stages.ORDER)
    yield "AI 复核（复用 OCR）", stages.LEAN_IDS, True



class App(QMainWindow):
    if __name__ != "__mp_main__":
        reviewAvailabilityChanged = Signal(str)

    quality_text = staticmethod(qc_display)
    history_text = staticmethod(history_text)
    run_state = staticmethod(run_state)
    timing_text = staticmethod(timing_display)
    duration = staticmethod(fmt_duration)
    flow_text = staticmethod(workbench_flow)
    api_schema = API_CONFIG_SCHEMA

    def __init__(self, workspace=None, *, autoload=True):
        application = ui.application()
        super().__init__()
        self.application = application
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(800, 580)
        screen = self.screen().availableGeometry()
        self.resize(min(1350, screen.width()-54), min(874, screen.height()-86))
        self._prefs = load_prefs()
        self.theme = "light" if self._prefs.get("theme") == "light" else "dark"
        ui.apply_theme(application, self.theme)
        self._workspace_paths = self._prefs.get("workspace_paths", {})
        self.workspace = workspace or self._workspace(self._prefs.get("workspace", "main"))
        self._notes = load_notes(self.workspace.notes)
        self._runners = {}
        self._receipt_scan = None
        self._ocr_cfg_stamp = self._channel_config_stamp()
        self._ocr_routes = ocr_credentials.route_names(pipeline_io.load_cfg())
        self._channel_details = {}
        self._cloud_waits = {}
        self._events = queue.SimpleQueue()
        self._log_buffer = _LogBuffer()
        self._log_views = {}
        self._log_height = 146
        self._qc_queue = queue.SimpleQueue()
        self._qc_generation = 0
        self._qc_results = {}
        self._qc_pending = []
        self._qc_revised = set()
        self._scan_gen = 0
        self._logged_scan_counts = {}
        self._scanning = False
        self._during_scan = set()
        self._webapp_on = False
        self._web_probe_running = False
        self._entity_gen = 0
        self._entity_lock = threading.Lock()
        self._entity_loading = False
        self._ent_cache = {}
        self._exporting = False
        self.entities = False
        self.docs = {}
        self.hist = {}
        self.stats = Counter()
        self.qc_checked = self.qc_total = self.retry_count = 0
        self._running_view_key = None
        self._last_beat = 0
        self._was_busy = False
        self._restarting = False
        self._closing = False
        self._cost_next = 0
        self._cost_gen = 0
        self._cost_loading = False
        self.runner = self._runner_for(self.workspace)
        self.stage_ids = [sid for sid in stages.ORDER if sid != "ner"]
        self.field_review = False
        spaces = workspaces.list_workspaces(ROOT, self._workspace_paths)
        if workspace is not None:
            name = self._register_workspace(workspace, spaces)
            self.workspace.name = name
            if name not in spaces:
                spaces.append(name)
        ui.navigation(self, spaces)
        self._build_stage_menu()
        self._apply_view()
        self._refresh_activity()
        self._shortcuts = []
        for key, action in (("Ctrl+F", self._find), ("F5", self.refresh_deferred),
                            ("Escape", self._escape), ("Ctrl+C", self._copy_selected),
                            ("Return", self._open_viewer), ("F2", self._edit_note)):
            target = self.tree if key in ("Ctrl+C", "Return", "F2") else self
            shortcut = QShortcut(key, target)
            if target is self.tree:
                shortcut.setContext(Qt.WidgetShortcut)
            shortcut.activated.connect(action)
            self._shortcuts.append(shortcut)
        self._filter_refresh = QTimer(self, singleShot=True, interval=300)
        self._filter_refresh.timeout.connect(self._apply_view)
        self._timers = []
        if autoload:
            self._recover_receipts(spaces)
            for interval, slot in ((80, self._pump), (1000, self._tick_status), (31000, self._probe_webapp)):
                timer = QTimer(self)
                timer.timeout.connect(slot)
                timer.start(interval)
                self._timers.append(timer)
            self.refresh_deferred()
        self._log("[就绪] " + self.workspace.name + " · 默认续跑，按住 Shift 点击一键重跑可强制执行所选阶段")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "tree"):
            ui.adapt(self)

    def _set_theme(self, mode):
        if mode == self.theme:
            return
        bar = self.logtxt.verticalScrollBar()
        top, follow = bar.value(), self.log_follow.isChecked()
        self.theme = mode
        self._prefs["theme"] = self.theme
        if not save_prefs(self._prefs):
            self._log("[警告] 主题已切换，本机偏好无法保存")
        self.sidebar.setProperty("scheme", self.theme)
        ui.apply_theme(self.application, self.theme)
        self.sidebar.show_theme()
        self.sidebar.show_view(self.entities)
        self.search_icon.setIcon(ui.icon("search"))
        self.btn_rerun.setIcon(ui.icon("run", "onAccent"))
        self.log_arrow.setIcon(ui.icon("down" if self.log_toggle.isChecked() else "up"))
        self._build_stage_menu()
        self.log_colors.update_theme()
        self.activity._mode = None
        self._refresh_activity()
        self.tree.viewport().update()
        self.tree.horizontalHeader().viewport().update()
        bar.setValue(bar.maximum() if follow else top)
        self.log_follow.setChecked(follow)

    def _workspace(self, name):
        if name in self._workspace_paths:
            ws = workspaces.custom_workspace(self._workspace_paths[name])
            ws.name = name
            return ws
        return workspaces.get_workspace(ROOT, name)

    def _runner_for(self, workspace):
        key = workspace.root
        if key not in self._runners:
            runner = Runner(lambda msg, root=key: self._log(msg, workspace_root=root),
                            out_root=workspace.out, history_fp=workspace.history)
            runner.receipts_ready = self._receipt_scan
            runner.on_result = lambda doc, pdf, record: self._result_worker(workspace, doc, pdf, record)
            self._runners[key] = runner
        return self._runners[key]

    def _recover_receipts(self, spaces):
        # Reconcile existing receipts before the first new upload, off the UI thread.
        roots = []
        for name in spaces:
            try:
                roots.append(self._workspace(name).out)
            except (ValueError, OSError):
                continue
        previous = self._receipt_scan
        ready = self._receipt_scan = threading.Event()
        for runner in self._runners.values():
            runner.receipts_ready = ready

        def restore():
            try:
                from desktop import ocr_http
                if previous is not None:
                    previous.wait()
                ocr_http.recover_prefetch(roots)
            finally:
                ready.set()

        def done(_, error):
            if error:
                self._log("[警告] OCR 历史排队统计未完成 · " + error)
            self._refresh_activity()

        self._background(restore, done)

    def _on_workspace(self, name):
        if not name or name == self.workspace.name:
            return
        try:
            ws = self._workspace(name).ensure()
        except (ValueError, OSError) as exc:
            with QSignalBlocker(self.workspace_box):
                self.workspace_box.setCurrentText(self.workspace.name)
            QMessageBox.critical(self, "无法切换工作区", str(exc))
            return
        self._save_log_view()
        self.workspace = ws
        self.runner = self._runner_for(ws)
        self._running_view_key = None
        self._restore_log_view()
        self._last_beat = self._cost_next = 0
        self._was_busy = self.runner.is_busy()
        self._cost_gen += 1
        self._cost_loading = False
        self.cost_label.setProperty("summary", None)
        self.cost_label.setText("成本统计")
        self.cost_label.setToolTip("查看调用明细和设置单价")
        ui.fit_labels(self)
        self._notes = load_notes(ws.notes)
        self._prefs["workspace"] = name
        save_prefs(self._prefs)
        self.docs, self.hist, self._qc_results, self._ent_cache = {}, {}, {}, {}
        self.field_review = False
        self._entity_gen += 1
        self._entity_loading = False
        self.tree.clearSelection()
        self._reset_filters()
        self._recount()
        self.refresh_deferred()
        self._log("[工作区] 已切换到 " + name)

    def _register_workspace(self, ws, spaces):
        # CLI paths and folders chosen in the dialog may share a basename.
        root = os.path.normcase(os.path.realpath(ws.root))
        for name in spaces:
            try:
                candidate = self._workspace(name)
            except ValueError:
                continue
            if os.path.normcase(os.path.realpath(candidate.root)) == root:
                return name
        name, suffix = ws.name, 2
        while name in spaces:
            name = f"{ws.name}-{suffix}"
            suffix += 1
        self._workspace_paths[name] = ws.root
        self._prefs["workspace_paths"] = self._workspace_paths
        return name

    def _new_workspace(self):
        path = QFileDialog.getExistingDirectory(self, "选择工作区文件夹", self.workspace.root)
        if not path:
            return
        try:
            ws = workspaces.custom_workspace(path).ensure()
        except OSError as exc:
            QMessageBox.critical(self, "无法添加工作区", str(exc))
            return
        spaces = [self.workspace_box.itemText(i) for i in range(self.workspace_box.count())]
        name = self._register_workspace(ws, spaces)
        if name not in spaces:
            self._recover_receipts([name])
            self.workspace_box.addItem(name, name)
        self.workspace_box.setCurrentText(name)

    # Threads only publish Python data. All Qt operations, including error dialogs,
    # are performed on the main thread by _pump.
    def _background(self, work, callback):
        events = self._events

        def worker():
            try:
                result = work()
            except Exception as exc:
                events.put((callback, None, str(exc) or type(exc).__name__))
            else:
                events.put((callback, result, None))

        threading.Thread(target=worker, daemon=True).start()

    def _pump(self):
        for _ in range(50):
            try:
                callback, value, error = self._events.get_nowait()
            except queue.Empty:
                break
            callback(value, error)
        self._drain_qc()
        self._drain()

    def _probe_webapp(self):
        if self._web_probe_running:
            return
        self._web_probe_running = True

        def done(port, error):
            self._web_probe_running = False
            self._webapp_on = port
            self._show_webapp_conflict()

        self._background(webapp_alive, done)

    def _show_webapp_conflict(self):
        self.conflict_lbl.setVisible(bool(self._webapp_on))
        if self._webapp_on:
            self.conflict_lbl.setText(f"检测到 web 服务（端口 {self._webapp_on}），请勿在两端同时解析同一篇文档。")

    @staticmethod
    def _scan(ws):
        docs = scan_docs(ws.uploads, ws.out, ws.ner_root, include_archived=True, arch_root=ws.archive)
        for doc, times in Book(ws.out).receipt_times().items():
            if doc in docs:
                docs[doc]["receipts"] = {ch: t for ch, t in times.items()
                                         if ch in docs[doc].get("miss", ())}
        return docs, load_history(ws.history)

    def refresh(self):
        """Synchronous scan for offline callers. All interactive paths use refresh_deferred."""
        self._scan_gen += 1
        self._webapp_on = webapp_alive()
        self._show_webapp_conflict()
        self._accept_scan(self._scan_gen, self._scan(self.workspace), None)

    def refresh_deferred(self):
        self._scan_gen += 1
        self._qc_generation += 1
        self._scanning = True
        self._during_scan.clear()
        self._qc_pending = []
        self._entity_gen += 1
        self._entity_loading = False
        self._probe_webapp()
        self._sync_buttons()
        self._refresh_activity()
        self.status_lbl.setText(f"正在扫描 {self.workspace.name} 的文档目录…")
        gen, ws = self._scan_gen, self.workspace
        self._background(lambda: self._scan(ws), lambda data, error: self._accept_scan(gen, data, error))

    def _accept_scan(self, gen, data, error):
        if gen != self._scan_gen:
            return
        self._scanning = False
        if error:
            self._log("[扫描] 失败: " + error)
            self.status_lbl.setText("扫描失败  ·  " + error)
            self._sync_buttons()
            self._refresh_activity()
            return
        docs, hist = data
        # A paper can finish after the worker has already scanned its directory.
        for doc in self._during_scan:
            if doc in self.docs:
                docs[doc], hist[doc] = self.docs[doc], self.hist[doc]
        self._during_scan.clear()
        self.docs, self.hist = docs, hist
        self._qc_generation += 1
        self._qc_pending = sorted(doc for doc, data in self.docs.items() if data.get("state") != "未跑")
        self._qc_revised.clear()
        self._notes = load_notes(self.workspace.notes)
        # Keep the last known language and quality while rechecking. Resetting these
        # would temporarily hide filtered rows and silently discard their selection.
        self._qc_results = {doc: qc.with_manual_note(self._qc_results[doc], self._notes.get(doc))
                            for doc in self._qc_pending if doc in self._qc_results}
        self._recount()
        self._apply_view()
        self._refresh_activity()
        self._start_qc_loader()
        if self.entities:
            self._refresh_entities()
        root = self.workspace.root
        if verbose_run_log() or self._logged_scan_counts.get(root) != len(self.docs):
            self._log("[载入] 已扫描 %d 篇" % len(self.docs))
        self._logged_scan_counts[root] = len(self.docs)
        self._show_status()

    def _start_qc_loader(self):
        if not self._qc_pending:
            return
        generation = self._qc_generation
        ws, pending = self.workspace, self._qc_pending

        def load():
            for doc in pending:
                if generation != self._qc_generation:
                    return
                try:
                    result = qc.qc_cached(doc, out_dir=ws.out, ner_root=ws.ner_root)
                except Exception as exc:
                    result = {"label": "检查失败", "issues": [str(exc)], "level": "bad", "language": "未知"}
                    self._log(f"[警告] {doc} 质检失败  {exc}", ws.root)
                self._qc_queue.put((generation, doc, result))
            self._qc_queue.put((generation, None, None))

        threading.Thread(target=load, daemon=True).start()

    def _drain_qc(self):
        changed = []
        for _ in range(350):
            try:
                gen, doc, result = self._qc_queue.get_nowait()
            except queue.Empty:
                break
            if gen != self._qc_generation or doc in self._qc_revised:
                continue
            if doc is None:
                self._qc_pending = []
                continue
            previous = self._qc_results.get(doc)
            result = qc.with_manual_note(result, self._notes.get(doc))
            self._qc_results[doc] = result
            self.qc_checked += int(previous is None)
            self.stats["未通过"] += int(result.get("level") == "bad") - int((previous or {}).get("level") == "bad")
            changed.append(doc)
        if changed:
            self.model.changed(changed)
            self._sync_buttons()
            if self.filter_box.currentData() in ("异常", "未通过", "特殊") or self.lang_box.currentData() != "全部":
                if not self._filter_refresh.isActive():
                    self._filter_refresh.start()
            if not self._qc_pending:
                self._refresh_activity()

    def _result_worker(self, ws, doc, pdf, record):
        """Read back just the finished paper during long batches, without scanning the library."""
        try:
            data = scan_document(doc, pdf, ws.out, ws.ner_root)
            result = (qc.qc_cached(doc, out_dir=ws.out, ner_root=ws.ner_root)
                      if data["state"] != "未跑" else None)
        except Exception as exc:
            self._log(f"[警告] {doc} 结果读取失败  {exc}", ws.root)
            return
        self._events.put((self._accept_result, (ws.root, doc, data, result, record), None))

    def _accept_result(self, payload, error):
        root, doc, data, result, record = payload
        if root != self.workspace.root or doc not in self.docs:
            return
        if self._scanning:
            self._during_scan.add(doc)
        self.docs[doc] = data
        history = self.hist.setdefault(doc, [])
        if not history or history[-1] != record:
            history.append(record)
        self._qc_revised.add(doc)
        if result:
            self._qc_results[doc] = qc.with_manual_note(result, self._notes.get(doc))
        else:
            self._qc_results.pop(doc, None)
        self._recount()
        self.model.changed([doc])
        self._sync_buttons()
        if self.filter_box.currentData() != "全部" or self.lang_box.currentData() != "全部":
            if not self._filter_refresh.isActive():
                self._filter_refresh.start()

    def _recount(self):
        self.stats = Counter(self._display_state(doc) for doc in self.docs)
        self.stats["未通过"] = sum(q.get("level") == "bad" for q in self._qc_results.values())
        self.qc_checked = len(self._qc_results)
        self.qc_total = sum(d.get("state") != "未跑" for d in self.docs.values())
        self.retry_count = sum(can_retry_missing(data) for data in self.docs.values())
        self.stats["缺渠道"] = self.retry_count
        self.btn_retry.setText(f" 一键重试缺失渠道（{self.retry_count:,} 篇）")
        self.btn_retry.setEnabled(bool(self.retry_count) and not self.runner.is_stopping() and not self._scanning)

    def _display_state(self, doc):
        if doc in self.runner.running:
            return self._cloud_waits.get(doc, "运行中")
        if doc in self.runner.queued:
            return "排队"
        if self.docs[doc].get("receipts"):
            return "待续跑"
        history = self.hist.get(doc)
        if history and not history[-1].get("ok"):
            return run_state(history[-1])
        return self.docs[doc].get("state", "未跑")

    def _visible_docs(self):
        query = self.search.text().strip().casefold()
        mode, language = self.filter_box.currentData(), self.lang_box.currentData()
        for doc in sorted(self.docs):
            if query and query not in doc.casefold():
                continue
            qr = self._qc_results.get(doc) or {}
            if language != "全部" and qr.get("language", "未知") != language:
                continue
            state = self._display_state(doc)
            if mode == "运行中":
                match = state in ("运行中", "已提交", "云端排队", "排队")
            elif mode == "异常":
                match = state in ("失败", "待续跑", "缺渠道", "未完成", "无PDF") or qr.get("level") == "bad"
            elif mode == "缺渠道":
                match = can_retry_missing(self.docs[doc])
            elif mode == "未通过":
                match = qr.get("level") == "bad"
            elif mode == "特殊":
                match = qr.get("special_type")
            elif mode == "未跑NER":
                match = not self.docs[doc].get("ner")
            else:
                match = mode == "全部" or mode == state
            if match:
                yield doc

    def _apply_view(self):
        if hasattr(self, '_filter_refresh'):
            self._filter_refresh.stop()
        selected = self._selected()
        before = self._current_doc()
        scroll = self.tree.verticalScrollBar()
        top = scroll.value()
        rows = tuple(self._visible_docs())
        with QSignalBlocker(self.tree.selectionModel()):
            self.model.replace(rows, self.entities)
            self.tree.fit_columns()
            if selected:
                self._select_docs(selected, before)
        scroll.setValue(top)
        self.tree._selection_changed()
        self.count_lbl.setText(f"{len(rows):,} / {len(self.docs):,} 篇" if len(rows) != len(self.docs)
                               else f"{len(rows):,} 篇")
        self.btn_reset.setVisible(bool(self.search.text() or self.filter_box.currentIndex() or self.lang_box.currentIndex()))
        self._sync_buttons()

    def _find(self):
        self.search.setFocus()
        self.search.selectAll()

    def _escape(self):
        if self.search.hasFocus():
            self.search.clear()
            self.tree.setFocus()
        else:
            self.tree.clearSelection()

    def _reset_filters(self):
        with QSignalBlocker(self.filter_box), QSignalBlocker(self.lang_box), QSignalBlocker(self.search):
            self.filter_box.setCurrentIndex(0)
            self.lang_box.setCurrentIndex(0)
            self.search.clear()
        self._apply_view()

    def _selected(self):
        # The table only selects full rows. Reading Qt's contiguous ranges avoids
        # constructing one QModelIndex for each document on every selection change.
        rows = self.model.rows
        spans = sorted((r.top(), r.bottom()) for r in self.tree.selectionModel().selection() if r.left() == 0)
        return [doc for first, last in spans for doc in rows[first:last+1]]

    def _current_doc(self):
        index = self.tree.currentIndex()
        if index.isValid() and index.row() < len(self.model.rows) and self.tree.selectionModel().isSelected(index):
            return self.model.rows[index.row()]
        return next(iter(self._selected()), None)

    def _select_docs(self, docs, current=None):
        positions = sorted(self.model.positions[d] for d in docs if d in self.model.positions)
        selection = self.tree.selectionModel()
        if not positions:
            selection.clear()
            return
        ranges = QItemSelection()
        first = last = positions[0]
        for n in positions[1:]:
            if n > last + 1:
                ranges.select(self.model.index(first, 0), self.model.index(last, self.model.columnCount()-1))
                first = n
            last = n
        ranges.select(self.model.index(first, 0), self.model.index(last, self.model.columnCount()-1))
        selection.select(ranges, QItemSelectionModel.ClearAndSelect)
        row = self.model.positions.get(current, positions[0])
        selection.setCurrentIndex(self.model.index(row, 1), QItemSelectionModel.NoUpdate)

    def _toggle_select_all(self):
        if self.model.rows and len(self._selected()) == len(self.model.rows):
            self.tree.clearSelection()
        else:
            self.tree.selectAll()

    def _review_block_reason(self, docs):
        """Only a verified per-language classifier can enable desktop AI review."""
        if not docs:
            return "请选择有专属二分类模型的文献，目前仅支持韩语。"
        if self.runner.is_stopping():
            return "正在停止排队，暂时无法提交复核。"
        from metapy.document_language import CODES
        from localblocks.fieldgate import model_available
        languages = set()
        for doc in docs:
            if not self.docs.get(doc, {}).get("pdf"):
                return "选中文献缺少原稿 PDF，无法复核。"
            language = (self._qc_results.get(doc) or {}).get("language")
            languages.add(CODES.get(language, "unknown"))
        if languages & {"unknown", "mixed"}:
            return "选中文献含混合或未识别语种，无法匹配专属二分类模型。"
        if not all(model_available(code) for code in languages):
            if languages == {"ko"}:
                return "韩语二分类模型缺失或校验失败，暂时无法复核。"
            return "选中文献缺少专属二分类模型，目前仅支持韩语 AI 复核。"
        return ""

    def _sync_buttons(self):
        docs = self._selected()
        n = len(docs)
        runnable = any(self.docs.get(d, {}).get("pdf") for d in docs) and not self.runner.is_stopping()
        blocked = self._review_block_reason(docs)
        if blocked and docs:
            self.field_review = False
        self.btn_rerun.setEnabled(runnable)
        self.btn_rerun.setText(" 一键重跑" if self.stage_ids else " 选择阶段")
        self.btn_rerun.setToolTip(workbench_flow(self.stage_ids, self.field_review) +
                                  "\n默认续跑，按住 Shift 强制执行所选阶段。")
        self.btn_flow.setText(f" {len(self.stage_ids)} 段")
        self.btn_ner.setEnabled(runnable)
        self.btn_review.setEnabled(not blocked)
        self.btn_review.setToolTip(blocked or "复用 OCR，通过韩语二分类筛查疑点后送审，不执行 NER。")
        self._sync_review_presets(self._review_actions, blocked)
        if blocked != getattr(self, "_review_blocked", None):
            self._review_blocked = blocked
            self.reviewAvailabilityChanged.emit(blocked)
        self.btn_view.setEnabled(bool(n))
        self.btn_archive.setEnabled(bool(n))
        self.btn_ent_refresh.setEnabled(not self._entity_loading and not self._scanning)
        self.btn_ent_export.setEnabled(bool(self.docs) and not self._exporting and not self._entity_loading)
        self.btn_retry.setEnabled(bool(self.retry_count) and not self.runner.is_stopping() and not self._scanning)
        self.btn_clear_sel.setEnabled(bool(self.model.rows))
        self.btn_clear_sel.setText("清除" if n and n == len(self.model.rows) else "全选")
        self.sel_lbl.setText(f"已选 {n:,} 篇" if n else "未选中")
        hint = ("正在扫描文档…" if self._scanning else "没有匹配的文档，请调整筛选条件。"
                if self.docs else "工作区暂无文档\n请从「目录」打开原稿目录，放入 PDF 后刷新。")
        self.empty_hint.setText(hint)
        self.empty_hint.setVisible(not self.model.rows)

    def _update_queue_rows(self, previous, current):
        if self.filter_box.currentData() in ("运行中", "排队", "异常", "未跑", "完成", "缺渠道", "失败", "待续跑"):
            self._apply_view()
            return
        old_running, old_queued = previous or (frozenset(), frozenset())
        self.model.changed((current[0] ^ old_running) | (current[1] ^ old_queued))


    def _switch_view(self, entities):
        self.sidebar.show_view(entities)
        if self.entities == entities:
            return
        self.entities = entities
        self.list_heading.setText("实体视图" if entities else "解析任务")
        for widget in (self.btn_ent_refresh, self.btn_ent_export):
            widget.setVisible(entities)
        self.tree.horizontalScrollBar().setValue(0)
        self._apply_view()
        if entities and not self._scanning:
            self._refresh_entities()

    def _refresh_entities(self):
        if not self.docs or self._entity_loading:
            return
        self._entity_gen += 1
        generation, ws, docs = self._entity_gen, self.workspace, sorted(self.docs)
        self._entity_loading = True
        start = time.monotonic()
        self._sync_buttons()
        self._show_status()

        def read():
            with self._entity_lock:
                if generation != self._entity_gen:
                    return {}
                return entview.matrix(docs, ws.out, ws.ner_root)

        def finish(cells, error):
            if generation != self._entity_gen:
                return
            self._entity_loading = False
            if error:
                self._log("[实体视图] 读取失败  " + error)
                QMessageBox.warning(self, "无法读取实体", error)
            else:
                self._ent_cache = cells
                count = sum(any(row.get(k) for k, *_ in entview.KINDS) for row in cells.values())
                self._log(f"[实体视图] 已载入 {len(cells)} 篇，含实体 {count} 篇，用时 {time.monotonic()-start:.1f}s")
                if self.entities:
                    self.model.changed(self.model.rows)
            self._sync_buttons()
            self._show_status()

        self._background(read, finish)

    def _export_entity_xlsx(self):
        ws = self.workspace
        default = os.path.join(ws.root, time.strftime("实体视图_%Y%m%d_%H%M%S.xlsx"))
        path, _ = QFileDialog.getSaveFileName(self, "导出全部文档的实体视图", default, "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        docs = sorted(self.docs)
        self._exporting = True
        self._sync_buttons()
        self._show_status()

        def export():
            with self._entity_lock:
                return entview.export_xlsx(path, docs, ws.out, ws.ner_root)

        def finish(count, error):
            self._exporting = False
            self._sync_buttons()
            self._show_status()
            if error:
                QMessageBox.critical(self, "导出失败", error)
            else:
                self._log(f"[实体视图] 已导出 {count} 篇至 {path}", ws.root)
                QMessageBox.information(self, "导出完成", f"已导出 {count} 篇至\n{path}")

        self._background(export, finish)

    def _build_stage_menu(self):
        menu = self.stage_menu
        menu.clear()
        menu.addAction(ui.icon("settings"), "自定义阶段…", self._edit_flow)
        menu.addAction(ui.icon("run"), "执行选中阶段", self._run_selected)
        menu.addSeparator()
        self._review_actions = self._presets(menu)

    @staticmethod
    def _sync_review_presets(actions, blocked):
        for action, title, ids in actions:
            full = list(ids) == list(stages.ORDER)
            action.setEnabled(full or not blocked)
            action.setData(not blocked)
            action.setText("全流程 · 含 OCR、NER，无 AI 复核" if full and blocked else title)
            action.setToolTip(blocked if blocked and not full else workbench_flow(ids, not blocked))

    def _presets(self, menu, doc=None):
        def submit(ids, action):
            if not action.isEnabled():
                return
            if doc is not None:
                # A context-menu preset targets the clicked paper, even when a
                # whole batch is selected. The toolbar presets act on the batch.
                self._select_docs([doc])
            self._run_stages(ids, action.text(), field_review=bool(action.data()))

        actions = []
        for title, ids, review in workbench_presets():
            action = menu.addAction(title)
            action.setToolTip(workbench_flow(ids, review))
            action.triggered.connect(lambda _, i=list(ids), a=action: submit(i, a))
            if review:
                actions.append((action, title, ids))

        def refresh():
            docs = [doc] if doc is not None else self._selected()
            self._sync_review_presets(actions, self._review_block_reason(docs))
        refresh()
        if doc is not None:
            menu.aboutToShow.connect(refresh)
        menu.setToolTipsVisible(True)
        return actions

    def _edit_flow(self):
        FlowWindow(self).exec()

    def _set_stages(self, ids, *, field_review=False):
        self.stage_ids = [sid for sid in stages.ORDER if sid in ids]
        self.field_review = (field_review and stages.ACTIVE_METADATA_ID in ids
                             and not self._review_block_reason(self._selected()))
        self._sync_buttons()

    def _on_rerun_click(self):
        if self.stage_ids:
            self._run_selected(force=bool(QApplication.keyboardModifiers() & Qt.ShiftModifier))
        else:
            self._edit_flow()

    def _stop_batch(self):
        self.runner.stop_after_current()
        self._tick_status()

    def _run_selected(self, *, force=False):
        self._run_stages(self.stage_ids, field_review=self.field_review, force=force)

    def _run_stages(self, ids, trigger=None, *, field_review=False, force=False):
        """按给定阶段子集批量提交(预设/自定义走同一入口)。"""
        ids = [i for i in stages.ORDER if i in ids]
        if not ids:
            self._log("[阶段] 未选择任何阶段")
            return
        docs = self._selected()
        if field_review:
            blocked = self._review_block_reason(docs)
            if blocked:
                self._sync_buttons()
                self._log("[复核] " + blocked)
                return
        self.runner.out_root = self.workspace.out
        self.runner.history_fp = self.workspace.history
        jobs = []
        skipped = []
        for doc in docs:
            pdf = self.docs.get(doc, {}).get("pdf")
            if not pdf:
                skipped.append(doc)
                continue
            jobs.append((doc, pdf, ids, trigger or ("执行选中 %d 段" % len(ids)), (),
                         field_review and stages.ACTIVE_METADATA_ID in ids))
        n = self.runner.submit_many(jobs, force=True) if force else self.runner.submit_many(jobs)
        if n:
            self._tick_status()
            detail = " · 执行流程 " + workbench_flow(ids, field_review)
            self._log("[批量] 已提交 %d 篇 · %d 个阶段%s" % (n, len(ids), detail))
        if skipped:
            self._log("[批量] 跳过 %d 篇(无 PDF 源文件): %s" % (len(skipped), ", ".join(skipped[:5])))

    def _rerun_fast(self):
        self._run_stages(list(stages.LEAN_IDS), "本地重提取 · 筛查疑点")

    def _rerun_review(self):
        if self.btn_review.isEnabled():
            self._run_stages(list(stages.LEAN_IDS), "AI 复核", field_review=True)

    def _rerun_ner(self):
        self._run_stages(["ner", "viewer"], "NER 实体抽取")

    def _retry_missing(self):
        jobs = [(doc, self.docs[doc]) for doc in sorted(self.docs)
                if can_retry_missing(self.docs[doc])]
        if not jobs:
            self._log("[批量] 当前没有缺失渠道的文档")
            return
        # 2026-11-30 用户定：多次重试仍缺的渠道后调。三家 API 在 fetch_channels 里
        # 本来就并行，所以"后调"落在文档队列——顽固篇排后面，先让可救的篇拿到名额。
        hist = getattr(self, "hist", None) or {}   # 无历史时全部按 0 分，顺序不变
        scored = [(doc, d, stubborn_retries(doc, hist, d["miss"])) for doc, d in jobs]
        scored.sort(key=lambda x: x[2])   # 稳定排序：同分保持文档号顺序
        jobs = [(doc, d) for doc, d, _s in scored]
        late = [doc for doc, _d, s in scored if s >= 2]
        counts = {c: sum(c in d["miss"] for _doc, d in jobs) for c in CH}
        msg = ("将重试当前工作区全部 %d 篇文档的缺失渠道，不限于当前筛选或选中项。\n\n"
               "MinerU %d 篇 ｜ dots.ocr %d 篇 ｜ PaddleOCR %d 篇\n\n"
               "只清除缺失渠道的 raw 缓存并重新调用 API；已有渠道继续复用。\n"
               "本次不执行 NER，不产生该阶段的 LLM 用时。\n"
               + ("其中 %d 篇含连续重试仍缺的渠道，已排到队列后面。\n" % len(late) if late else "")
               + "确定继续吗？")
        if not confirm(self, "确认重试全部缺失渠道",
                       msg % (len(jobs), counts["mineru"], counts["dots"], counts["paddle"])):
            return
        ids = [sid for sid in stages.ORDER if sid != "ner"]
        self.runner.out_root = self.workspace.out
        self.runner.history_fp = self.workspace.history
        n = self.runner.submit_many((doc, d["pdf"], ids, "重试缺失:" + "/".join(d["miss"]), tuple(d["miss"]))
                                    for doc, d in jobs)
        if n:
            self._tick_status()
            self._log("[批量] 重试缺失渠道已提交 %d 篇%s" % (
                n, (" · %d 篇顽固渠道后置" % len(late)) if late else ""))


    def _display_note(self, doc, qr):
        special_type = (qr or {}).get("special_type")
        note = self._notes.get(doc, "")
        note = " ｜ ".join(x for x in (note, (qr or {}).get("source_note")) if x)
        if special_type:
            return "特殊 · %s%s" % (special_type, " ｜ " + note if note else "")
        return note


    def _on_double_click(self, index):
        key = self.model.columns[index.column()][0]
        if key == "note":
            self._edit_note()
        elif key != "select":
            self._open_viewer()

    def _edit_note(self):
        doc = self._current_doc()
        if doc:
            NoteWindow(self, doc).exec()

    def _save_note(self, doc, value, win=None):
        notes = self._notes.copy()
        if value.strip():
            notes[doc] = value.strip()
        else:
            notes.pop(doc, None)
        try:
            save_notes(notes, self.workspace.notes)
        except OSError as exc:
            QMessageBox.critical(self, "备注保存失败", str(exc))
            return
        self._notes = notes
        current = self._qc_results.get(doc)
        if doc in self.docs and current and "has_manual_note" in current:
            self._qc_results[doc] = qc.with_manual_note(current, notes.get(doc))
            self._recount()
            self._apply_view()
            self._refresh_activity()
        self.model.changed([doc])
        if win is not None:
            win.accept()

    def _copy_selected(self):
        docs = self._selected()
        if docs:
            QApplication.clipboard().setText("\n".join(docs))
            self._log(f"[复制] {len(docs)} 个文档 ID")

    def _context_menu(self, point):
        index = self.tree.indexAt(point)
        if not index.isValid():
            return
        doc = self.model.rows[index.row()]
        if doc not in self._selected():
            self.tree.selectRow(index.row())
        self.tree.selectionModel().setCurrentIndex(index, QItemSelectionModel.NoUpdate)
        menu = QMenu(self)
        menu.addAction(ui.icon("edit"), "编辑备注", self._edit_note)
        menu.addAction(ui.icon("eye"), "打开对照查看器", self._open_viewer)
        menu.addAction(ui.icon("folder"), "打开产物目录", lambda: self._open(os.path.join(self.workspace.out, doc)))
        menu.addAction(ui.icon("copy"), "复制文档 ID", lambda: QApplication.clipboard().setText(doc))
        if self.entities and index.column() > 1:
            value = index.data()
            menu.addAction("复制单元格", lambda: QApplication.clipboard().setText(value))
        menu.addSeparator()
        self._presets(menu.addMenu(ui.icon("run"), "按预设重跑此篇"), doc)
        menu.addAction(ui.icon("archive"), "归档选中…", self._archive_selected)
        menu.exec(self.tree.viewport().mapToGlobal(point))
        menu.deleteLater()

    def _open_viewer(self):
        doc = self._current_doc()
        if doc:
            path = os.path.join(self.workspace.out, doc, "viewer_compare.html")
            if os.path.isfile(path):
                self._open(path)
            else:
                QMessageBox.information(self, "暂无对照查看器", f"{doc} 尚未生成对照查看器。")

    def _open(self, path):
        if not os.path.exists(path) or not QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(path))):
            QMessageBox.warning(self, "无法打开", f"请检查路径或文件关联。\n{path}")

    def _archive_selected(self):
        docs = [d for d in self._selected() if d in self.docs]
        if not docs:
            return
        busy = [d for d in docs if d in self.runner.queued]
        if busy:
            QMessageBox.warning(self, "正在运行", "正在运行或排队的文档无法归档。\n" + "、".join(busy[:10]))
            return
        rows, bad = [], 0
        ws = self.workspace
        try:
            for doc in docs:
                issues = qc_of(doc, out_dir=ws.out, ner_root=ws.ner_root)["issues"]
                bad += bool(issues)
                if len(rows) < 10:
                    rows.append(doc + "    " + ("、".join(issues) if issues else "质检通过"))
        except Exception as exc:
            QMessageBox.critical(self, "归档前质检失败", str(exc))
            return
        message = f"归档 {len(docs)} 篇，其中 {bad} 篇质检未通过。\n\n" + "\n".join(rows)
        if len(docs) > len(rows):
            message += f"\n…其余 {len(docs)-len(rows)} 篇"
        message += "\n\nPDF 与输出产物将移至 archive 目录，文档和缺项仅在「已归档文献」中显示，可随时恢复。"
        if not confirm(self, "确认归档", message):
            return
        reason, ok = QInputDialog.getText(self, "归档原因", "可留空。确定后将开始归档，取消则返回工作台。")
        if not ok:
            return
        try:
            result = archive.archive_docs(docs, out_root=ws.out, up_root=ws.uploads,
                                          arch_root=ws.archive, meta_note=self._notes, reason=reason)
        except Exception as exc:
            QMessageBox.critical(self, "归档失败", str(exc))
            return
        for doc in result["ok"]:
            qc.clear_cache(doc)
            self._log("[归档] " + doc)
        for key, title in (("skipped", "跳过"), ("warnings", "提示")):
            for doc, why in result[key]:
                self._log(f"[归档·{title}] {doc}  {why}")
        self._log("[归档] 完成 %d 篇 · 跳过 %d 篇" % (len(result["ok"]), len(result["skipped"])))
        if result["warnings"] or result["skipped"]:
            QMessageBox.information(self, "归档结果", "\n".join(f"{d}  {w}" for d, w in
                                                               result["warnings"] + result["skipped"]))
        self.tree.clearSelection()
        self.refresh_deferred()

    def _open_archive_list(self):
        ArchiveWindow(self).exec()

    def _open_api_config(self):
        ApiConfigWindow(self).exec()
        self._reload_channel_config()
        self._refresh_activity()

    @staticmethod
    def _channel_config_stamp():
        try:
            stat = os.stat(pipeline_io.LOCAL_CFG)
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def _reload_channel_config(self, *, external=False):
        stamp = self._channel_config_stamp()
        if external:
            if self._ocr_cfg_stamp == stamp:
                return
            # The browser workbench can save the same file in another process.
            for channel in ocr_credentials.CHANNELS:
                ocr_credentials.changed(channel)
        self._ocr_routes = ocr_credentials.route_names(pipeline_io.load_cfg())
        self._ocr_cfg_stamp = stamp


    def _open_report(self):
        from odps.workbench_sync import CONFIG_PATH
        try:
            report = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))["report"]
            if not isinstance(report, str) or not report.lower().endswith((".html", ".htm")) or not os.path.isfile(report):
                raise ValueError("绑定的 HTML 文件不存在")
            self._open(os.path.abspath(report))
        except (KeyError, TypeError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "ODPS 差异报告", "请检查工作台的报告绑定。\n%s" % exc)

    def _open_webapp(self):
        """Both frontends write to the same output, so warn before starting a second one."""
        if not self.workspace.is_main:
            QMessageBox.information(self, "实验区独立运行", "实验区请使用当前 GUI，不共用正式区的 Web 上传服务。")
            return
        import subprocess
        import sys
        import webbrowser
        _wport = webapp_alive()
        if _wport:
            webbrowser.open("http://127.0.0.1:%d" % _wport)
            self._log("[web] 已在运行(端口%d)，已打开浏览器 · 注意别与 GUI 同时解析同一篇" % _wport)
            return
        if self.runner.is_busy() and not confirm(self,
                "GUI 正在跑任务",
                "浏览器工作台同样会监视 uploads；两处同时解析同一篇会写坏产物。\n仍要启动吗？",
                ):
            return
        subprocess.Popen([sys.executable, os.path.join(ROOT, "webapp.py")],
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        self._log("[web] 已启动浏览器工作台(新窗口)，稍候自动打开 http://127.0.0.1:8765")

    def _restart(self):
        """一键重启: 确保"只有一个 GUI"地换新进程, 以加载 gui.py 等外壳改动。

        2026-11-17 修复"越重启越多"——旧实现先 Popen 新进程再 destroy 自己窗口,
        但窗口关闭 ≠ 进程退出: Runner 的 daemon 线程 + 在跑的 daemon=False 子进程
        (stages.run_batch) 会让进程吊着, 端口迟迟不放; 新进程抢不到就打印"已在运行"
        后自行退出, 于是旧进程还在、新进程没了。反复点就叠出多个 GUI 进程, 名额被
        占满 → 任务卡住。

        现在反过来做: ①停任务、②终止子进程、③真正释放端口/名额、④拉新进程、
        ⑤确认新进程接管后本进程 os._exit 硬退出(不走 mainloop 的自然退出)。
        """
        if self._exporting:
            QMessageBox.information(self, "正在导出", "请在 Excel 导出结束后再重启。")
            return
        if self._restarting:
            self._log("[重启] 正在重启中, 忽略重复点击")
            return
        if any(r.is_busy() for r in self._runners.values()):
            if not confirm(self, "重启", "有任务正在运行/排队。\n"
                                                "重启会终止这些任务(含后台子进程)，然后开一个干净的新工作台。\n确定要重启吗?"):
                return
        self._restarting = True
        self.setEnabled(False)
        self._log("[重启] 停止任务并终止子进程…")
        # ① 取消排队 + 递增 generation; 不写假失败记录(进程随即退出, 产物由新进程重扫)
        for r in self._runners.values():
            r.stop_after_current()
        # ② 终止本进程起的全部子进程(daemon=False, 否则会拖住本进程退出、占着名额)
        kids = self._terminate_children()
        # ③ 释放单实例端口与自己的名额: 让新进程立刻接管, 不误删别的进程(如 webapp)占的槽
        sock = getattr(self, "_instance_sock", None)
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
            self._instance_sock = None
        freed = self._free_own_slots(kids)
        self._log("[重启] 已终止 %d 个子进程, 释放 %d 个自己的名额" % (len(kids), freed))
        # ④ 拉新进程
        import subprocess, sys
        try:
            subprocess.Popen([sys.executable, os.path.abspath(__file__),
                              "--workspace-root", self.workspace.root],
                             close_fds=True,
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        except Exception as e:
            self.setEnabled(True)
            self._restarting = False
            self._instance_sock = _acquire_instance_sock(attempts=1)
            QMessageBox.critical(self, "重启失败", str(e))
            return
        self._log("[重启] 新进程已拉起, 本进程立即退出(不等待, 避免与新版并存)")
        # ⑤ 硬退出: 不 destroy 窗口后靠 mainloop 自然退——那样 daemon 线程/子进程
        #    会吊住进程, 出现"两个 GUI 并存"。os._exit 保证本进程即刻消失。
        self._exit_after_restart()

    def _exit_after_restart(self):
        def exit_workbench():
            try:
                ocr_capacity.release_for_restart()
            finally:
                os._exit(0)
        QTimer.singleShot(200, exit_workbench)

    @staticmethod
    def _terminate_children():
        """终止本进程起的全部 multiprocessing 子进程, 返回其 pid 列表。"""
        import multiprocessing as mp
        kids = list(mp.active_children())
        pids = [p.pid for p in kids if getattr(p, "pid", None)]
        for p in kids:
            try:
                p.terminate()
            except Exception:
                pass
        for p in kids:
            try:
                p.join(timeout=1.5)
            except Exception:
                pass
        return pids

    @staticmethod
    def _free_own_slots(child_pids):
        """只清 pid 属于本进程/本进程子进程的名额文件, 不动其他进程(如 webapp)占的槽。

        槽文件首字段是 pid(见 crossproc.Slots._try)。子进程被 terminate 时不会走
        __exit__, 槽会残留到 ttl 过期 —— 重启必须当场清掉, 否则新界面的重跑要等。
        """
        mine = set(child_pids or ()) | {os.getpid()}
        n = 0
        try:
            import crossproc
            for name in os.listdir(crossproc.LOCK_ROOT):
                d = os.path.join(crossproc.LOCK_ROOT, name)
                if not os.path.isdir(d):
                    continue
                for f in os.listdir(d):
                    if not f.startswith("slot_"):
                        continue
                    fp = os.path.join(d, f)
                    try:
                        with io.open(fp, encoding="utf-8") as fh:
                            pid = int(fh.read().split()[0])
                    except Exception:
                        continue
                    if pid in mine:
                        try:
                            os.remove(fp)
                            n += 1
                        except OSError:
                            pass
        except Exception:
            pass
        return n


    def closeEvent(self, event):
        if self._closing:
            event.accept()
            return
        if self._exporting:
            QMessageBox.information(self, "正在导出", "请等待 Excel 导出完成后再退出。")
            event.ignore()
            return
        busy = [r for r in self._runners.values() if r.is_busy()]
        if busy:
            count = sum(r._active_count() for r in busy)
            if not confirm(self, "任务仍在运行", f"当前运行 {count} 篇。已提交的 OCR 请求会继续取回结果，尚未提交的请求和排队任务会取消。\n确定退出吗？"):
                event.ignore()
                return
            for runner in busy:
                runner.stop_after_current()
        self._closing = True
        self._scan_gen += 1
        self._qc_generation += 1
        self._entity_gen += 1
        for timer in self._timers:
            timer.stop()
        self._filter_refresh.stop()
        for runner in self._runners.values():
            runner.close()
        super().closeEvent(event)

    def _log(self, s, workspace_root=None):
        root = workspace_root or self.workspace.root
        s = stages.limit_log_line(str(s))
        self._log_buffer.append(root, time.strftime("%H:%M:%S ") + s + "\n", _log_priority(s))

    def _save_log_view(self):
        self._log_views[self.workspace.root] = (self.logtxt.toPlainText(),
                                               self.logtxt.verticalScrollBar().value(),
                                               self.log_follow.isChecked())

    def _restore_log_view(self):
        text, top, follow = self._log_views.pop(self.workspace.root, ("", 0, True))
        self.logtxt.setPlainText(text)
        scroll = self.logtxt.verticalScrollBar()
        scroll.setValue(scroll.maximum() if follow else top)
        self.log_follow.setChecked(follow)

    def _toggle_log(self, expanded):
        if expanded:
            self.log_panel.setMinimumHeight(114)
            self.log_panel.setMaximumHeight(16777215)
        else:
            self._log_height = self.log_panel.height()
            self.log_panel.setFixedHeight(44)
        for widget in (self.log_follow, self.clear_log, self.logtxt):
            widget.setVisible(expanded)
        self.log_arrow.setIcon(ui.icon("down" if expanded else "up"))
        ui.fit_labels(self)
        height = min(self._log_height, self.main_panes.height()//2) if expanded else 44
        self.main_panes.setSizes([max(150, self.main_panes.height()-height-10), height])
        if expanded and self.log_follow.isChecked():
            self._follow_changed(True)

    def _follow_changed(self, enabled):
        if enabled:
            bar = self.logtxt.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _sync_log_follow(self):
        if self.logtxt.isVisible() and not getattr(self, "_log_updating", False):
            scroll = self.logtxt.verticalScrollBar()
            self.log_follow.setChecked(scroll.value() >= scroll.maximum()-1)

    def _clear_log_view(self):
        self.logtxt.clear()
        self.log_follow.setChecked(True)

    def _drain(self):
        rows, omitted = self._log_buffer.take(300)
        views = {}
        for root, line in rows:
            views.setdefault(root, []).append(line)
        active = views.pop(self.workspace.root, [])
        for root, lines in views.items():
            text, top, follow = self._log_views.get(root, ("", 0, True))
            self._log_views[root] = ((text + ("\n" if text else "") + "".join(lines).rstrip("\n"))[-500000:],
                                     top, follow)
        if omitted:
            active.append(time.strftime("%H:%M:%S ") + "[日志] 窗口队列已满，省略 %d 条日志\n" % omitted)
        if active:
            bar = self.logtxt.verticalScrollBar()
            old = bar.value()
            self._log_updating = True
            try:
                self.logtxt.appendPlainText("".join(active).rstrip("\n"))
                bar.setValue(bar.maximum() if self.log_follow.isChecked() else old)
            finally:
                self._log_updating = False

    def _refresh_cost(self):
        self._cost_gen += 1
        gen = self._cost_gen
        self._cost_loading = True
        book = Book(self.runner.out_root)

        def finish(rows, error):
            if gen != self._cost_gen:
                return
            self._cost_loading = False
            if error:
                self.cost_label.setProperty("summary", None)
                self.cost_label.setText("成本统计暂不可用")
                self.cost_label.setToolTip(error)
                return
            count = sum(r[3] for r in rows)
            unknown = sum(r[9] for r in rows)
            total = sum(r[6] or 0 for r in rows)
            charge = sum(r[8] or 0 for r in rows)
            text = f" 成本  ·  {count:,} 次  ·  {total:,} Token"
            if count > unknown:
                text += f"  ·  估算 ¥{charge:.4f}"
            if unknown:
                text += f"  ·  未计价 {unknown:,} 次"
            brief = f" 成本  ·  {count:,} 次"
            if count > unknown:
                brief += f"  ·  估算 ¥{charge:.4f}"
            elif unknown:
                brief += "  ·  未计价"
            self.cost_label.setProperty("compactSummary", brief)
            self.cost_label.setProperty("summary", text)
            self.cost_label.setToolTip(text + "\n查看调用明细和设置单价")
            ui.fit_labels(self)

        self._background(book.costs, finish)

    def _edit_rates(self):
        book = Book(self.runner.out_root)
        try:
            rows = book.costs()
        except Exception as exc:
            QMessageBox.warning(self, "读取成本失败", str(exc))
            return
        if not rows:
            QMessageBox.information(self, "成本统计", "当前工作区暂无调用记录。")
            return
        if RatesWindow(self, book, rows).exec():
            self._refresh_cost()

    def _tick_cost(self):
        if (not self._cost_next or self._was_busy and not self.runner.is_busy()
                or self._was_busy and time.monotonic() >= self._cost_next and not self._cost_loading):
            self._cost_next = time.monotonic() + 5
            self._refresh_cost()

    def _show_status(self):
        if self._scanning:
            return
        if self._exporting:
            self.status_lbl.setText("正在导出 Excel…")
        elif self.entities and self._entity_loading:
            self.status_lbl.setText("正在读取元数据和实体…")
        else:
            ocr_total, llm_total = self.runner.timing_totals()
            active = self.runner.cur_doc()
            text = "正在处理  " + active if active else ("等待渠道调度" if self.runner.is_busy() else "自动调度已就绪")
            if not active and self._cloud_waits:
                text = "等待云端处理  %d 篇" % len(self._cloud_waits)
            text += f"      ·      本次累计    OCR  {fmt_duration(ocr_total)}     LLM  {fmt_duration(llm_total)}"
            others = sum(r.is_busy() for r in self._runners.values() if r is not self.runner)
            if others:
                text += f"      ·      另有 {others} 个工作区正在运行"
            self.status_lbl.setText(text)
            self.status_lbl.setToolTip(text)

    def _refresh_activity(self):
        self._cloud_waits = self.runner.cloud_waits()
        previous, self._channel_details = self._channel_details, self.runner.channel_details()
        if previous != self._channel_details and not self.entities:
            self.model.changed(doc for doc in previous.keys() | self._channel_details.keys()
                               if previous.get(doc) != self._channel_details.get(doc))
        self.activity.update_view(self.runner, self.runner.status(include_channels=False),
                                  self._ocr_routes, self._scanning)

    def _tick_status(self):
        self._tick_cost()
        self._reload_channel_config(external=True)
        self._refresh_activity()
        self._show_status()
        busy = self.runner.is_busy()
        elapsed = self.runner.elapsed() if busy else 0
        beat = elapsed // 15
        if beat and beat != self._last_beat:
            self._log("[心跳] 正在跑 %s, 已 %ds" % (self.runner.cur_doc(), elapsed))
        self._last_beat = beat
        if self._was_busy and not busy:
            self.refresh_deferred()
        self._was_busy = busy
        running_key = self.runner.view_snapshot()
        if running_key != self._running_view_key:
            previous = self._running_view_key
            self._running_view_key = running_key
            self._update_queue_rows(previous, running_key)
            self._sync_buttons()


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--workspace-root")
    root = parser.parse_args(argv).workspace_root
    workspace = None
    if root:
        workspace = (workspaces.get_workspace(ROOT)
                     if os.path.normcase(os.path.realpath(root)) == os.path.normcase(os.path.realpath(ROOT))
                     else workspaces.custom_workspace(root))
    application = ui.application()
    sock = _acquire_instance_sock()
    if sock is None:
        QMessageBox.information(None, APP_NAME, "工作台已在运行，请切换到任务栏中的现有窗口。")
        return
    try:
        app = App(workspace=workspace)
        os.makedirs(app.workspace.uploads, exist_ok=True)
        app._instance_sock = sock
        app.show()
        result = application.exec()
        # Keep the single-instance lock until the final worker has written its history.
        for runner in app._runners.values():
            runner.q.join()
        return result
    finally:
        sock.close()


if __name__ == "__main__":
    main()
