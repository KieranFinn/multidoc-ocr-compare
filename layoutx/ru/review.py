"""Read workspace annotations for QC only. Never use a catalog entry to fill a field."""

import csv
import json
import os
import re
from difflib import SequenceMatcher
from functools import lru_cache


def _stamp(out_dir, filename):
    if out_dir is None:
        return None
    path = os.path.join(os.path.dirname(os.path.abspath(out_dir)), filename)
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        return None
    return path, stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=16)
def _marked(stamp):
    with open(stamp[0], encoding="utf-8-sig") as stream:
        notes = json.load(stream)
    if not isinstance(notes, dict):
        raise TypeError("工作区备注格式异常")
    return frozenset(doc for doc, value in notes.items() if str(value or "").strip())


def has_note(doc, out_dir):
    stamp = _stamp(out_dir, "gui_notes.json")
    return stamp is not None and doc in _marked(stamp)


def catalog_stamp(out_dir):
    return _stamp(out_dir, "manifest.csv")


@lru_cache(maxsize=8)
def _catalog(stamp):
    entries = {}
    with open(stamp[0], encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            doc = os.path.splitext(os.path.basename(row.get("文件名") or ""))[0]
            if doc:
                entries[doc] = tuple((row.get(k) or "").strip() for k in ("标题", "年份", "SHA256"))
    return entries


def _norm(value):
    return re.sub(r"[\W_]+", "", value.lower()).replace("ё", "е")


def catalog_warnings(meta, out_dir):
    """Keep the same year and severe title discrepancies visible in every QC view."""
    stamp = catalog_stamp(out_dir)
    entry = _catalog(stamp).get(meta.get("doc")) if stamp else None
    if not entry:
        return []
    title, year, digest = entry
    detail = meta.get("ru_extraction") or meta.get("latin_extraction") or {}
    if digest and digest.lower() != detail.get("sha256"):
        return ["采集清单与原文文件校验值不一致，需核对。"]

    def value(key):
        item = meta.get(key)
        return str((item.get("value") if isinstance(item, dict) else item) or "").strip()

    warnings = []
    printed = value("year")
    if year and printed and year != printed:
        warnings.append(f"PDF 出版年 {printed}，采集清单记为 {year}，按原刊著录。")
    actual = value("title")
    if title and actual and SequenceMatcher(None, _norm(actual), _norm(title), autojunk=False).ratio() < 0.35:
        warnings.append("原刊题名与采集题名差异较大，按原刊著录。")
    elif title and detail.get("profile") == "pt" and actual.startswith("Entrevista "):
        # A stray repeated initial and equals sign can be part of the actual print.
        # Only describe the discrepancy if the catalog otherwise agrees exactly.
        token = re.search(r"(?<!\w)([a-z])=([A-ZÀ-Ý][a-zà-ÿ]{3,})\b", actual)
        if token and token[1] == token[2][0].lower():
            cleaned = actual[:token.start()] + actual[token.start(2):]
            if " ".join(cleaned.split()) == " ".join(title.split()):
                warnings.append(f"PDF 题名印作「{token[0]}」，采集清单记为「{token[2]}」，已保留原字。")
    return warnings
