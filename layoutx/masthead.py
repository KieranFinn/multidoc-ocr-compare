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


def _header_uids(pdata, pages):
    """页顶/页底结构块 uid: 只有这里的行才算运行刊头证据。"""
    reliable = set()
    for p in pages:
        page = pdata[p]
        for u in page["unified"]:
            typ = u.get("type")
            y1, y3 = u["box"][1], u["box"][3]
            if typ in ("Page-header", "Page-footer") or (
                    p > 0 and (y3 < .10 * page["h"] or y1 > .90 * page["h"])):
                reliable.add(u["uid"])
    return reliable


def _strong_en_masthead(source, pdata, pages, excluded, lang):
    """主刊名缺失时的强英文刊头兜底。

    只认页顶/页底结构块内、带 Vol./No. 卷期边界的英文刊名前缀；正文自引与书目行
    不在可信 uid 集里，不能独立当本刊刊头。返回 (刊名, uid, level) 或 None。
    """
    if lang != "en":
        return None
    reliable = _header_uids(pdata, pages)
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


def _title_key(value):
    return re.sub(r"[^\w]+", "", value.casefold())


def _correct_journal_name_boundary(result, rows):
    """Resolve a glued publisher or a split English name with a second printed header."""
    current = result["journal"]
    english = result["journal_en"]
    for page, uid, kind, line in rows:
        if uid != current["uid"] or kind not in ("Page-header", "Text"):
            continue
        boundary = grammar._BOUNDARY.search(line)
        if not boundary:
            continue
        printed = grammar._clean_jname(line[:boundary.start()])
        printed = re.sub(r"[\s,]+(?:19|20)\d{2}$", "", printed).strip()
        for other_page, other_uid, other_kind, other_line in rows:
            if other_page == page or other_kind != "Page-header" or not grammar._BOUNDARY.search(other_line):
                continue
            volume_issue = re.search(r"\s+(?:제\s*)?\d{1,4}\s*권\s+(?:제\s*)?\d{1,4}\s*호", other_line)
            parsed = grammar._jname_from_line(other_line)
            korean = (grammar._clean_jname(other_line[:volume_issue.start()]) if volume_issue
                      else parsed[0] if parsed else None)
            if not korean or not re.search(r"[가-힣]", korean):
                continue
            head, name = _title_key(printed), _title_key(korean)
            if (head == _title_key(current["value"]) and head.endswith(name)
                    and re.search(r"(?:학회|협회|학술원|연구원|연구소)$", head[:-len(name)])):
                result["journal"] = {"value": korean, "uid": other_uid,
                                     "confidence": {"level": "high", "source": "layoutx_printed_masthead"}}
                return True

            # Keep case as printed in the masthead. Lowercase surname-like words can be part of a title.
            mixed = re.fullmatch(r"(.+?)\s+((?:The\s+)?(?:Journal|Review)\s+of\s+[A-Za-z][A-Za-z '\-]+)", printed)
            if not mixed or _title_key(mixed[1]) != name or not grammar._is_journal_fragment(english["value"]):
                continue
            tail = re.sub(r"^(?:The\s+)?(?:Journal|Review)\s+of\s+", "", mixed[2])
            if _title_key(current["value"]) != name + _title_key(tail):
                continue
            result["journal"] = {"value": korean, "uid": other_uid,
                                 "confidence": {"level": "high", "source": "layoutx_printed_masthead"}}
            result["journal_en"] = {"value": mixed[2], "uid": uid,
                                    "confidence": {"level": "high", "source": "layoutx_printed_masthead"}}
            return True
    return False


def _correct_printed_journal(result, pdata, pages, meta):
    """Prefer independently printed mastheads over article headers and note text."""
    current = result["journal"]
    name = current["value"]
    if not name:
        return

    rows = [(page, unit["uid"], unit["type"], line.strip())
            for page in pages for unit in pdata[page]["unified"]
            if unit["type"] in ("Page-header", "Page-footer", "Page-number")
            for line in (unit.get("main_text") or "").splitlines() if line.strip()]
    if not rows:
        return
    if current["uid"]:
        # A masthead marked as Text can corroborate a second, explicitly marked page header.
        title_rows = [(0, unit["uid"], "Text", line.strip())
                      for unit in pdata[0]["unified"]
                      if unit["uid"] == current["uid"] and unit["type"] == "Text"
                      and unit.get("box") and unit["box"][1] < .20 * pdata[0]["h"]
                      for line in (unit.get("main_text") or "").splitlines()
                      if grammar._VOLEN.search(line) and grammar._NOEN.search(line)]
        if _correct_journal_name_boundary(result, rows + title_rows):
            return

    # English aliases may be printed beside the Korean primary name in the folio.
    pair = re.fullmatch(r"(.+?)\s+[·•]\s+([A-Za-z][A-Za-z ,&’'\-]+)", name)
    if pair and re.search(r"[가-힣]", pair[1]) and len(pair[2].split()) >= 2:
        printed = next((uid for page, uid, kind, line in rows
                        if page == 0 and kind == "Page-header" and _title_key(line) == _title_key(pair[1])), None)
        if printed and any(_title_key(name) in _title_key(line) for _, _, _, line in rows):
            result["journal"] = {"value": pair[1], "uid": printed,
                                 "confidence": {"level": "high", "source": "layoutx_printed_masthead"}}
            if not result["journal_en"]["value"]:
                result["journal_en"] = {"value": pair[2], "uid": current["uid"],
                                        "confidence": {"level": "mid", "source": "layoutx_printed_masthead"}}
            return

    key = _title_key(name)
    title_keys = [_title_key((meta.get(field) or {}).get("value") or "")
                  for field in ("title", "title_en")]
    title_with_byline = any(uid == current["uid"] and "/" in line and key in _title_key(line)
                            for _, uid, _, line in rows)
    is_article_header = any(
        (len(key) >= 12 and len(title) >= 12 and grammar._gdice(key, title[:len(key)]) >= .88)
        or (title_with_byline and len(key) >= 4 and key in title)
        for title in title_keys)
    is_note = any(
        uid == current["uid"] and kind == "Page-footer"
        and re.search(r"^\d{1,3}\s+.+?\bpp?\.\s*\d+[-–~]\d+\s+\S", line, re.I)
        for _, uid, kind, line in rows)
    if not (is_article_header or is_note):
        return

    votes = {}
    for page, uid, kind, line in rows:
        parsed = grammar._jname_from_line(line)
        if parsed and grammar._BOUNDARY.search(line):
            label = parsed[0] or parsed[1]
            weight = 2
        elif kind == "Page-header" and re.fullmatch(r"[가-힣\s·]{4,35}", line):
            label, weight = line, 1
        else:
            continue
        ck = _title_key(label or "")
        if not ck or ck == key or any(ck in title for title in title_keys if len(title) > 7):
            continue
        if grammar._JOURNAL_NOISE.fullmatch(label):
            continue
        votes.setdefault(label, []).append((page, uid, weight))
    ranked = []
    for label, evidence in votes.items():
        first = min(evidence)
        support = len({page for page, _, _ in evidence})
        weight = max(w for _, _, w in evidence)
        if (weight == 2 and (first[0] <= 1 or support >= 2)) or (first[0] == 0 and support >= 2):
            ranked.append(((weight, support), label, first[1]))
    ranked.sort(reverse=True)
    if ranked and (len(ranked) == 1 or ranked[0][0] != ranked[1][0]):
        _, label, uid = ranked[0]
        result["journal"] = {"value": label, "uid": uid,
                             "confidence": {"level": "high", "source": "layoutx_printed_masthead"}}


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
    # JX-02: 页眉/页脚块内"刊名 vol./N권 …"整行过长时只把刊名前段喂回判据。
    if result["journal_en"]["value"] is None:
        header_ids = _header_uids(pdata, pages)
        for page, uid, line in source:
            if uid not in header_ids or not line.strip():
                continue
            got = grammar._header_journal_prefix(line)
            if not (got and got[1] and _fold(got[1]) not in excluded):
                continue
            if re.search(u"[가-힣]", got[1]) or len(_fold(got[1])) < 8:
                continue
            result["journal_en"] = {"value": got[1], "uid": uid,
                                    "confidence": {"level": "mid",
                                                   "source": "layoutx_header_prefix"}}
            break
    # JX-02: 跨页重复且带卷期/页码/ISSN/DOI 证据的完整刊名, 只填空不覆盖。
    grammar._apply_cross_page_masthead(result, source, excluded)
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
    grammar._apply_nlm_vi(result, source)   # 2026-12-02 T05: 页眉 NLM 'YYYY;V(I):P-P' 补卷期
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
    inherit_year = None
    if issue_root is not None:
        _ledger = lambda: grammar.jreg.issue_ledger(issue_root)
        sibling = grammar._apply_sibling_issue(result, _ledger, exclude_doc=doc)
        # 2026-12-02 收敛轮(T04): 同刊同卷唯一年份回填(只填空, 冲突/无佐证不填)
        if result["year"]["value"] is None:
            _y = grammar.jreg.year_by_volume(result["journal"]["value"],
                                             result["volume"]["value"], _ledger())
            if _y is not None:
                result["year"] = {"value": _y, "uid": None,
                                  "confidence": {"level": "mid", "source": "sibling_year"}}
                inherit_year = _y
    if result["journal"]["confidence"]["source"] != "doi_registry":
        _correct_printed_journal(result, pdata, pages, meta)
    audit = result.pop("_audit", {})
    result.pop("_internal", None)
    if registry_journal:
        audit["journal_registry"] = registry_journal
    if sibling:
        audit["issue_sibling_inherit"] = dict(zip(("year", "volume", "issue"), sibling))
    if inherit_year:
        audit["year_sibling_inherit"] = inherit_year
    audit["layout_candidate_count"] = len(source)
    if derived:
        audit["layout_page_series"] = {"first": derived[0], "last": derived[1],
                                       "support": derived[2], "offset": derived[3]}
    meta.update(result)
    with io.open(os.path.join(doc_dir, "metadata.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    return result, audit
