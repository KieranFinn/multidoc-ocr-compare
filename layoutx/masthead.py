# -*- coding: utf-8 -*-
"""刊源的 layout 候选：刊头、页眉页脚、DOI 区和印刷页码序列。"""
import io
import json
import os
import re

from metapy import issue as grammar
from metapy.common import STRUCT_TYPES, channel_lines, read_unified
from metapy import langid as _langid


def _fold(text):
    return re.sub(r"\s+", "", text or "")


def _source_regions(pdata, pages):
    source, page_values, last_body = [], {}, None
    for p in pages:
        page = pdata[p]
        for u in page["unified"]:
            text = u.get("main_text") or ""
            if u["type"] not in STRUCT_TYPES and text.strip():
                last_body = p
            if u["type"] == "Page-number":
                for line in text.splitlines():
                    value = grammar._pageno_of(line)
                    if value is not None:
                        page_values[p] = value
                        break
            elif u["type"] == "Page-header":
                # 无独立 Page-number 时，运行页眉首尾的独立数字可能是印刷页码
                # （'... 제7권 제2호 39' / '40 아파트브랜드 ...'）。先暂存，稍后按
                # 跨页连续递增证据统一采纳，孤立数字不生效。
                for line in text.splitlines():
                    m = re.search(r"(?:^|\s)(\d{1,4})(?=\s|$)", line.strip())
                    if m:
                        page_values.setdefault("_header_%d" % p, int(m.group(1)))
                        break
            y1, y3 = u["box"][1], u["box"][3]
            first_zone = p == 0 and (u["type"] in STRUCT_TYPES or y1 < .12 * page["h"])
            # 普通脚注即使落在页底几何区，也不是本刊刊源证据：
            # 被引书的卷号/页码会覆盖本篇字段。显式 Page-footer 仍保留。
            running_zone = (u["type"] in ("Page-header", "Page-footer") or (
                p > 0 and u["type"] != "Footnote"
                and (y3 < .10 * page["h"] or y1 > .90 * page["h"])))
            biblio_zone = p == 0 and grammar._front_biblio_text(text)
            late_biblio = p > 1 and len(_fold(text)) <= 100 and grammar._LATE_MAST.search(text)
            if not (first_zone or running_zone or biblio_zone or late_biblio):
                continue
            for line in text.splitlines():
                if line.strip():
                    source.append((p, u["uid"], line.strip()))
        if p not in page_values:
            page_values[p] = None
    # 运行页眉页码只在有连续递增证据时采纳：至少 3 页、相邻差 1、且不与卷期号冲突。
    header_candidates = {int(k[len("_header_"):]): v for k, v in page_values.items()
                         if isinstance(k, str) and k.startswith("_header_") and p_is_page(k, pages)}
    for k in [k for k in page_values if isinstance(k, str) and k.startswith("_header_")]:
        del page_values[k]
    if header_candidates and not any(page_values.values()):
        ordered = sorted(header_candidates.items())
        runs, cur = [], [ordered[0]]
        for (p0, v0), (p1, v1) in zip(ordered, ordered[1:]):
            if p1 == p0 + 1 and v1 == v0 + 1:
                cur.append((p1, v1))
            else:
                runs.append(cur)
                cur = [(p1, v1)]
        runs.append(cur)
        best = max(runs, key=len)
        if len(best) >= 3:
            for p, v in best:
                page_values[p] = v
    return source, page_values, last_body


def p_is_page(key, pages):
    """页眉暂存键的页码是否落在有效页范围内。"""
    try:
        return 0 <= int(key[len("_header_"):]) < len(pages)
    except (ValueError, IndexError):
        return False


def _excluded(meta):
    out = set()
    for field in ("title", "title_en"):
        value = (meta.get(field) or {}).get("value")
        if value:
            out.add(_fold(value))
    for author in meta.get("authors") or []:
        if author.get("name"):
            out.add(_fold(author["name"]))
    out |= {grammar._fold_accent(x) for x in list(out)}
    return out


def _channel_page_heights(doc_dir):
    """merged.json 页号(1基)→页高, 与 channel_blocks 同口径; 供刊源兜底判相对页边。只读。"""
    fp = os.path.join(doc_dir, "merged.json")
    if not os.path.isfile(fp):
        return {}
    try:
        with io.open(fp, encoding="utf-8") as fh:
            mj = json.load(fh)
    except Exception:
        return {}
    out = {}
    for pg in mj.get("page_data") or []:
        try:
            out[int(pg.get("page") or 0)] = float(pg.get("h") or 0)
        except (TypeError, ValueError):
            continue
    return out


def _channel_regions(doc_dir):
    """只取原始渠道页顶/页底块, 不把脚注/正文里的被引卷期当本刊卷期。

    channel_lines 丢掉 cat/box, "前四页短行"会收进被引脚注里的卷期号。
    改读 channel_blocks: 脚注类一律不进; 有坐标时只认页顶/页底几何, 无坐标时只认
    页眉/页脚/页码结构类别; 同页同文只留一条。原有行级闸保持不变。
    """
    from metapy.common import channel_blocks
    heights = _channel_page_heights(doc_dir)
    rows, seen = [], set()
    for page, blocks in channel_blocks(doc_dir).items():
        if page < 1 or page > 4:
            continue
        h = heights.get(page) or 0.0
        for _ch, cat, box, text in blocks:
            if cat == "Footnote":
                continue
            y1 = y3 = None
            if len(box) >= 4:
                try:
                    y1, y3 = float(box[1]), float(box[3])
                except (TypeError, ValueError):
                    y1 = y3 = None
            if y1 is not None and h > 0:
                top = .12 if page == 1 else .10
                keep = (y3 <= top * h) or (y1 >= .90 * h)
            else:
                keep = cat in STRUCT_TYPES
            if not keep:
                continue
            for line in text.splitlines():
                line = line.strip()
                folded = _fold(line)
                key = (page, folded)
                if (not line or len(folded) > grammar._CH_LINE_MAX
                        or grammar._FN_ENTRY_HEAD.match(line) or key in seen):
                    continue
                if re.search(r"\b(?:I\.?D\.?|Subject|RG\s*\d|Entry\s*\d|Fig\.?|Table|©|Copyright|Abstract|Keywords)\b",
                             line, re.I):
                    continue
                seen.add(key)
                rows.append((page - 1, None, line))
    return rows


def _strong_en_masthead(source, pdata, pages, excluded, lang):
    """主刊名缺失时的强英文刊头兜底。

    只认页顶/页底结构块内、带 Vol./No. 卷期边界的英文刊名前缀；正文自引与书目行
    不在可信 uid 集里，不能独立当本刊刊头。返回 (刊名, uid, level) 或 None。
    """
    if lang != "en":
        return None
    reliable = set()
    for p in pages:
        page = pdata[p]
        for u in page["unified"]:
            typ = u.get("type")
            y1, y3 = u["box"][1], u["box"][3]
            if typ in ("Page-header", "Page-footer") or (
                    p > 0 and (y3 < .10 * page["h"] or y1 > .90 * page["h"])):
                reliable.add(u["uid"])
    votes = {}
    for page, uid, line in source:
        if uid not in reliable or re.search(u"[가-힣]", line):
            continue
        if not (grammar._VOLEN.search(line) and grammar._NOEN.search(line)):
            continue
        got = grammar._jname_from_line(line)
        if not got or not got[1]:
            continue
        name = got[1]
        folded = _fold(name)
        if not (2 <= len(folded) <= 50) or not grammar._ENKEY.search(name):
            continue
        if folded in excluded or grammar._fold_accent(name) in excluded:
            continue
        votes.setdefault(name, []).append((page, uid, bool(grammar._DOI.search(line))))
    if not votes:
        return None

    def _rank(item):
        rows = item[1]
        seen = {r[0] for r in rows}
        return (any(r[0] == 0 for r in rows), len(seen), -min(r[0] for r in rows))

    winner = max(votes.items(), key=_rank)[0]
    rows = sorted(votes[winner], key=lambda r: (r[0], r[1] or ""))
    seen = {r[0] for r in rows}
    if len(seen) < 2 and not any(r[0] == 0 and r[2] for r in rows):
        return None
    return winner, rows[0][1], ("high" if len(seen) >= 2 else "mid")


def extract_masthead(doc, out_root, *, issue_root=None):
    doc_dir = os.path.join(out_root, doc)
    pages, pdata = read_unified(os.path.join(doc_dir, "unified"))
    with io.open(os.path.join(doc_dir, "metadata.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    source, page_values, last_body = _source_regions(pdata, pages)
    lang = _langid.classify_page(pdata[0])
    excluded = _excluded(meta)
    result = grammar.extract(source, len(pages), excluded, lang=lang)
    if result["journal"]["value"] is None:
        candidates = {}
        for page, uid, line in source:
            if not re.search(r"[가-힣]", line):
                continue
            got = grammar._jname_from_line(line)
            if got and got[0] and _fold(got[0]) not in excluded:
                candidates.setdefault(got[0], set()).add(page)
        if candidates:
            winner = max(candidates, key=lambda x: (len(candidates[x]), -min(candidates[x])))
            result["journal"] = {"value": winner, "uid": None,
                                 "confidence": {"level": "high" if len(candidates[winner]) >= 2 else "mid",
                                                "source": "layoutx_running_masthead"}}
        if result["journal"]["value"] is None:
            strong = _strong_en_masthead(source, pdata, pages, excluded, lang)
            if strong:
                name, uid, level = strong
                result["journal"] = {"value": name, "uid": uid,
                                     "confidence": {"level": level,
                                                    "source": "layoutx_en_masthead"}}
    # T22/D09: 真实英文刊头（grammar 锚点或强英文刊头兜底）已写进 journal 时，
    # 用同一已核证据补空 journal_en。纯本地语刊名不复制成英刊名。
    if (result["journal_en"]["value"] is None
            and result["journal"]["value"]
            and result["journal"]["uid"]
            and (result["journal"].get("confidence") or {}).get("source") in (
                "regex", "layoutx_en_masthead")):
        jname, juid = result["journal"]["value"], result["journal"]["uid"]
        folded = _fold(jname)
        if re.search(r"[A-Za-z]", jname) and not re.search(u"[가-힣]", jname):
            anchored = False
            for p in pages:
                page = pdata[p]
                for u in page["unified"]:
                    if u["uid"] != juid:
                        continue
                    y1, y3 = u["box"][1], u["box"][3]
                    if (u.get("type") in ("Page-header", "Page-footer")
                            or (p == 0 and (u.get("type") in STRUCT_TYPES
                                            or y1 < .12 * page["h"]))
                            or (p > 0 and (y3 < .10 * page["h"] or y1 > .90 * page["h"]))):
                        anchored = True
            if anchored:
                for _p, uid, line in source:
                    if uid != juid or folded not in _fold(line):
                        continue
                    got = grammar._latin_jname(line, lang)
                    if not (got and got[0] and _fold(got[0]) == folded):
                        got = grammar._jname_from_line(line)
                        got = (got[1], None) if got else None
                    if got and got[0] and _fold(got[0]) == folded:
                        result["journal_en"] = {"value": jname, "uid": juid,
                                                "confidence": {"level": "mid",
                                                               "source": "layoutx_en_masthead"}}
                        break
    grammar._apply_year_ladder(result, source, pdata)
    derived = grammar._derive_pages(page_values, last_body)
    internal = result.get("_internal") or {}
    if derived and (result["pages"]["value"] is None or not internal.get("pages_pp")):
        first, last, support, offset = derived
        result["pages"]["value"] = "%d-%d" % (first, last)
        result["pages"]["confidence"] = {"level": "mid" if support >= 3 else "low",
                                         "source": "layoutx_page_series"}

    # 统一层缺块时，只补空缺字段；年份不从这个低置信候选集回填。
    if any(result[k]["value"] is None for k in ("journal", "journal_en", "volume", "issue", "pages")):
        fallback = grammar.extract(_channel_regions(doc_dir), len(pages), excluded, lang=lang)
        for field in ("journal", "journal_en", "volume", "issue", "pages"):
            if result[field]["value"] is None and fallback[field]["value"] is not None:
                result[field] = {"value": fallback[field]["value"], "uid": None,
                                 "confidence": {"level": "mid", "source": "layoutx_channel_margin"}}

    full_source = source + [(p, None, line) for p, _ch, text in channel_lines(doc_dir)
                            for line in text.splitlines()]
    if lang in ("ru", "pt", "fr", "en"):
        grammar._apply_latin_running_journal(result, pdata, pages, excluded)
    else:
        grammar._apply_running_journal(result, full_source, excluded)
    grammar._apply_doi_series(result, full_source)
    registry_journal = grammar._apply_journal_registry(result, source)
    grammar._latin_biblio_overrides(result, source, lang)

    if result["issue"]["value"] is not None and result["issue"]["value"] == result["volume"]["value"]:
        audit = result.get("_audit") or {}
        ip = sorted((audit.get("issue_candidates") or {}).get(str(result["issue"]["value"])) or [])
        vp = sorted(sum((v for k, v in (audit.get("volume_candidates") or {}).items()
                         if k.endswith(":%d" % result["volume"]["value"])), []))
        if ((result["volume"]["value"] or 0) > 20 or (ip and ip == vp)) \
                and not any(grammar._DOI_YIV.search(line) for _, _, line in source):
            result["issue"] = {"value": None, "uid": None,
                               "confidence": {"level": "low", "source": "layoutx_duplicate_volume"}}
    sibling = None
    if issue_root is not None:
        sibling = grammar._apply_sibling_issue(result, lambda: grammar.jreg.issue_ledger(issue_root),
                                               exclude_doc=doc)
    audit = result.pop("_audit", {})
    result.pop("_internal", None)
    if registry_journal:
        audit["journal_registry"] = registry_journal
    if sibling:
        audit["issue_sibling_inherit"] = dict(zip(("year", "volume", "issue"), sibling))
    audit["layout_candidate_count"] = len(source)
    if derived:
        audit["layout_page_series"] = {"first": derived[0], "last": derived[1],
                                       "support": derived[2], "offset": derived[3]}
    meta.update(result)
    with io.open(os.path.join(doc_dir, "metadata.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    return result, audit
