# -*- coding: utf-8 -*-
"""layoutx 版面适配信号池：正常输出不变，把可疑结构留给后续规则开发。

每个工作区维护 <工作区>/layout_adaptation_signals.json。重跑后信号消失自动核销；
也可用 CLI resolve 显式核销已通过新规则验证的文档。文件同时保存相似特征聚合，
供 LLM 直接阅读，而不是让 LLM 从全库重新寻找候选。
"""
import argparse
import collections
import datetime
import hashlib
import io
import json
import os
import re
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.dirname(HERE)
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    from . import profile
except ImportError:
    import profile
from crossproc import Slots

FIELDS = ("title", "title_en", "authors", "affiliations", "keywords", "keywords_en")
SCHEMA_VERSION = 1
READY_FOR_LLM = 5


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _field(meta, field):
    value = meta.get(field)
    return value.get("value") if isinstance(value, dict) and "value" in value else value


def _brief(value, limit=240):
    if isinstance(value, dict):
        if "value" in value:
            return _brief(value.get("value"), limit)
        keep = ("name", "roman", "affiliation", "page", "box", "source", "parser")
        return {k: _brief(v, limit) for k, v in value.items() if k in keep}
    if isinstance(value, list):
        return [_brief(x, limit) for x in value[:16]]
    if isinstance(value, str):
        return value[:limit] + ("…" if len(value) > limit else "")
    return value


def _signal(signals, kind, field, reason):
    item = {"kind": kind, "field": field, "reason": reason}
    if item not in signals:
        signals.append(item)


def _heuristics(meta, fp, signals):
    title = _field(meta, "title") or ""
    title_en = _field(meta, "title_en") or ""
    authors = meta.get("authors") or []
    if not title:
        _signal(signals, "missing_title", "title", "题名仍为空")
    elif len(title) > 250 or re.match(r"^(?:본\s*연구는|본고는|In conclusion\b)", title, re.I):
        _signal(signals, "suspect_title_content", "title", "题名疑似正文或异常长文本")
    if re.match(r"^(?:keywords?\b|in conclusion\b|(?:senior|principal)\s+researcher\b)",
                title_en, re.I) or len(title_en) > 400:
        _signal(signals, "suspect_english_title_zone", "title_en", "英题疑似关键词、结论或署名区域")
    if meta.get("abstain"):
        _signal(signals, "author_abstain", "authors", meta.get("abstain_reason") or "作者弃权")
    normalized = [re.sub(r"\s+", "", str(a.get("name") or "")).casefold()
                  for a in authors if isinstance(a, dict) and a.get("name")]
    duplicates = sorted(x for x, n in collections.Counter(normalized).items() if x and n > 1)
    if duplicates:
        _signal(signals, "duplicate_authors", "authors", "重复作者: " + ",".join(duplicates[:4]))
    key = fp.get("cluster_key") or []
    keyword_location = key[6] if len(key) > 6 else "none"
    if keyword_location != "none" and not _field(meta, "keywords"):
        _signal(signals, "keyword_label_without_output", "keywords",
                "画像存在关键词位置 %s，但字段为空" % keyword_location)
    for field in ("keywords", "keywords_en"):
        values = _field(meta, field) or []
        if any(len(str(x)) > 140 or re.search(r"본고는|본\s*연구는|분석\s*결과|하였다|판단된다", str(x))
               for x in values):
            _signal(signals, "suspect_keyword_prose", field, "关键词疑似混入正文")


def build_record(doc, fp, old, new, verdict, root):
    """抽取结束后生成一条信号；没有可行动信号时返回 None。"""
    signals = []
    comparisons = {}
    for field in FIELDS:
        rec = (verdict.get("fields") or {}).get(field) or {}
        assessment = rec.get("assessment")
        if not rec.get("same") and assessment in ("new_worse", "different_unresolved"):
            _signal(signals, assessment, field, rec.get("reason") or "新旧结果未决或出现回退")
        if rec.get("evidence"):
            comparisons[field] = [{k: _brief(e.get(k)) for k in ("value", "channel_supported", "excerpt")}
                                  for e in rec["evidence"][:3]]
    _heuristics(new, fp, signals)
    if not signals:
        return None

    prof = profile.compute_profile(root, doc)
    priority = {"new_worse": 0, "different_unresolved": 1, "author_abstain": 2,
                "missing_title": 3, "keyword_label_without_output": 4}
    primary = sorted(signals, key=lambda x: (priority.get(x["kind"], 5), x["field"], x["kind"]))[0]
    labels = prof.get("labels") or {}
    group_key = {
        "fingerprint": fp.get("cluster_key"),
        "primary_field": primary["field"],
        "primary_kind": primary["kind"],
        "byline_shape": labels.get("byline_shape"),
        "signature_styles": labels.get("signature_styles"),
        "columns": labels.get("columns"),
        "abstract_pos": labels.get("abstract_pos"),
        "keyword_pos": labels.get("keyword_pos"),
    }
    signal_fields = sorted({x["field"] for x in signals})
    old_values = {f: _brief(_field(old, f)) for f in signal_fields}
    new_values = {f: _brief(_field(new, f)) for f in signal_fields}
    return {
        "doc": doc,
        "status": "open",
        "signals": signals,
        "group_key": group_key,
        "fingerprint": fp.get("cluster_key"),
        "observed_cluster_id": (new.get("layout") or {}).get("observed_cluster_id"),
        "template_id": (new.get("layout") or {}).get("template_id"),
        "profile_rules": (new.get("layout") or {}).get("profile_rules"),
        "signature_rules": (new.get("layout") or {}).get("signature_rules"),
        "features": {
            "labels": labels,
            "title_y_top": (prof.get("features") or {}).get("title_y_top"),
            "title_y_bottom": (prof.get("features") or {}).get("title_y_bottom"),
            "byline_count": (prof.get("features") or {}).get("byline_count"),
            "byline_gap": (prof.get("features") or {}).get("byline_gap"),
            "channel_agreement": (prof.get("features") or {}).get("channel_agreement"),
        },
        "evidence": prof.get("evidence") or {},
        "observed": {"old": old_values, "new": new_values},
        "comparisons": comparisons,
    }


def _load(path):
    if not os.path.isfile(path):
        return {"schema_version": SCHEMA_VERSION, "records": []}
    with io.open(path, encoding="utf-8") as fh:
        state = json.load(fh)
    if state.get("schema_version") != SCHEMA_VERSION or not isinstance(state.get("records"), list):
        raise ValueError("不支持的信号池格式: %s" % path)
    return state


def _group_records(records):
    grouped = collections.defaultdict(list)
    for rec in records:
        grouped[json.dumps(rec["group_key"], ensure_ascii=False, sort_keys=True)].append(rec)
    groups = []
    for key, rows in grouped.items():
        rows.sort(key=lambda x: x["doc"])
        decoded = json.loads(key)
        group_id = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
        groups.append({
            "group_id": group_id,
            "group_key": decoded,
            "doc_count": len(rows),
            "llm_candidate": len(rows) >= READY_FOR_LLM,
            "docs": [x["doc"] for x in rows],
            "fields": sorted({s["field"] for x in rows for s in x["signals"]}),
            "signal_kinds": sorted({s["kind"] for x in rows for s in x["signals"]}),
        })
    groups.sort(key=lambda x: (-x["doc_count"], x["group_id"]))
    return groups


def _save(path, state):
    state["updated_at"] = _now()
    records = sorted(state["records"], key=lambda x: x["doc"])
    state["records"] = records
    state["groups"] = _group_records(records)
    state["summary"] = {
        "open_records": len(records),
        "groups": len(state["groups"]),
        "llm_candidate_groups": sum(x["llm_candidate"] for x in state["groups"]),
        "llm_candidate_records": sum(x["doc_count"] for x in state["groups"] if x["llm_candidate"]),
    }
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, ".layout_adaptation_%s_%s.tmp" % (os.getpid(), uuid.uuid4().hex))
    try:
        with io.open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class _SignalPoolExclusive(object):
    """信号池专用跨进程排他锁：内核文件锁，进程退出自动回收，不看 mtime。

    Slots 的槽文件按 mtime 判活：存活持有者的槽被调旧时间就会被抢占，释放又
    只按槽路径删文件，可能删掉后来者的占位。本锁把整个读改写事务放进 OS 级
    排他区，崩溃由内核释放；等待超时置 degraded，由 _mutate 暴露为 TimeoutError。
    """

    def __init__(self, folder, wait=15.0):
        self.fp = os.path.join(folder, "guard")
        self.wait = max(0.0, float(wait))
        self.fh = None
        self.degraded = False
        self.waited = 0.0

    def __enter__(self):
        import time
        t0 = time.monotonic()

        def acquire():
            if os.name == "nt":
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

        try:
            self.fh = io.open(self.fp, "a+b")
            while True:
                try:
                    acquire()
                    break
                except OSError:
                    if time.monotonic() - t0 >= self.wait:
                        self.degraded = True
                        break
                    time.sleep(0.05)
        except OSError:
            self.degraded = True
        self.waited = time.monotonic() - t0
        return self

    def __exit__(self, *exc):
        if self.fh is None:
            return False
        try:
            if not self.degraded:
                if os.name == "nt":
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            self.fh.close()
        except OSError:
            pass
        self.fh = None
        return False


def _mutate(path, callback):
    path = os.path.abspath(path)
    # Windows 文件系统大小写不敏感：pool.json / POOL.json 以及相对/绝对拼写指向同一信号池，
    # 必须用同一把互斥锁。realpath 消解符号链接/junction，normcase 按平台消解大小写与
    # 分隔符差异（POSIX 上 normcase 恒等，保留大小写敏感语义）；完整路径参与哈希，
    # 因此不同工作区/不同目录下的同名文件仍各自隔离。
    identity = os.path.normcase(os.path.realpath(path))
    lock_name = "layout_adaptation_" + hashlib.sha1(identity.encode("utf-8")).hexdigest()[:16]
    with Slots(lock_name, n=1, ttl=60, wait=15) as lock:
        if lock.degraded:
            raise TimeoutError("等待信号池写入锁超时: %s" % path)
        with _SignalPoolExclusive(lock.dir, wait=lock.wait) as guard:
            if guard.degraded:
                raise TimeoutError("等待信号池写入锁超时: %s" % path)
            state = _load(path)
            action, detail = callback(state)
            if action != "noop":
                _save(path, state)
            result = {"action": action, "summary": state.get("summary") or {
                "open_records": len(state["records"]),
                "groups": len(_group_records(state["records"])),
            }}
            if detail:
                result.update(detail)
            return result


def sync(path, doc, record):
    """有信号则 upsert；重跑无信号则删除该 doc 的旧记录。"""
    if record is not None and record.get("doc") != doc:
        raise ValueError("信号 doc 与同步目标不一致")

    def update(state):
        rows = [x for x in state["records"] if x.get("doc") != doc]
        previous = next((x for x in state["records"] if x.get("doc") == doc), None)
        if record is None:
            if previous is None:
                return "noop", None
            state["records"] = rows
            return "resolved", {"doc": doc}
        now = _now()
        new_record = dict(record)
        new_record["first_seen"] = (previous or {}).get("first_seen") or now
        new_record["last_seen"] = now
        new_record["seen_count"] = int((previous or {}).get("seen_count") or 0) + 1
        rows.append(new_record)
        state["records"] = rows
        return "upsert", {"doc": doc, "group_key": new_record["group_key"]}

    return _mutate(path, update)


def resolve(path, docs):
    """核销已经由新规则验证的文档；不保留已解决的版面内容。"""
    wanted = set(docs)

    def update(state):
        before = len(state["records"])
        state["records"] = [x for x in state["records"] if x.get("doc") not in wanted]
        removed = before - len(state["records"])
        if not removed:
            return "noop", {"removed": 0}
        return "resolved", {"removed": removed}

    return _mutate(path, update)


def main():
    ap = argparse.ArgumentParser(description="读取或核销 layoutx 版面适配信号")
    sub = ap.add_subparsers(dest="cmd", required=True)
    show = sub.add_parser("show")
    show.add_argument("file")
    done = sub.add_parser("resolve")
    done.add_argument("file")
    done.add_argument("docs", nargs="+")
    args = ap.parse_args()
    if args.cmd == "show":
        print(json.dumps(_load(os.path.abspath(args.file)), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(resolve(args.file, args.docs), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
