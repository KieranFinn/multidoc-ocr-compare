# -*- coding: utf-8 -*-
"""刊源的 layout 候选：刊头、页眉页脚、DOI 区和印刷页码序列。"""
import html
import io
import json
import os
import re

from metapy import issue as grammar
from metapy.common import STRUCT_TYPES, channel_blocks, channel_lines, read_unified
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
                # 引文/脚注里的 '제66호 (2013)' / '최근 70호까지' 不是本期期号。
                if re.search(u"인용|참조|재인용|까지|"
                             r"[A-Za-z][^,]{0,40},\s*(?:19|20)\d{2}\b|"
                             r"\b(?:cited|quoted|op\.?\s*cit)\b", line, re.I):
                    continue
                seen.add(key)
                rows.append((page - 1, None, line))
    return rows


def _channel_issue_fields(doc_dir, result):
    """Recover a complete printed year/volume/issue tuple lost in OCR merging."""
    if all(result[field]["value"] is not None for field in ("year", "volume", "issue")):
        return
    candidates = set()
    for page in (1, 2):
        for _ch, cat, _box, text in channel_blocks(doc_dir).get(page, ()):
            if cat not in ("Page-header", "Page-footer"):
                continue
            printable = grammar._DOI.sub("", text).strip()
            for row in (*printable.splitlines(), printable):
                if len(_fold(row)) > 110 or grammar._FN_ENTRY_HEAD.match(row):
                    continue
                vol = grammar._VOLEN.search(row)
                issue = grammar._NOEN.search(row)
                years = {int(m[1]) for m in grammar._YEAR.finditer(row) if int(m[1]) in grammar.YEAR_OK}
                if vol and issue and len(years) == 1 and 0 < int(vol[1]) < 1000 and 0 < int(issue[1]) < 1000:
                    candidates.add((years.pop(), int(vol[1]), int(issue[1])))
    if len(candidates) != 1:
        return
    values = dict(zip(("year", "volume", "issue"), candidates.pop()))
    if any(result[field]["value"] not in (None, value) for field, value in values.items()):
        return
    for field, value in values.items():
        if result[field]["value"] is None and result[field]["confidence"]["source"] != "volume_only":
            result[field] = {"value": value, "uid": None,
                             "confidence": {"level": "mid", "source": "layoutx_channel_issue_header"}}


def _channel_editorial_year(doc_dir, pages):
    channels = channel_blocks(doc_dir)
    years = set()
    for page in {1, 2, *(p + 1 for p in pages[-3:])}:
        lines = {}
        for channel, kind, _box, text in channels.get(page, ()):
            if kind in ("Page-footer", "Footnote", "Text"):
                lines.setdefault(channel, []).extend(text.splitlines())
        for channel_lines_on_page in lines.values():
            year = grammar._editorial_note_year(channel_lines_on_page)
            if year:
                years.add(year)
    return next(iter(years)) if len(years) == 1 else None


def _channel_doi_masthead(doc_dir, result, source, meta=None):
    """Accept a short printed journal label only when the article DOI agrees."""
    current = result["journal"]
    existing = current["value"] or ""
    replace = False
    if existing:
        if current["confidence"]["source"] == "doi_registry":
            return
        titles = [_title_key(((meta or {}).get(field) or {}).get("value") or "")
                  for field in ("title", "title_en")]
        old_key = _title_key(existing)
        is_article = any(len(old_key) >= 3 and old_key in title for title in titles if title)
        is_citation_or_list = bool(re.search(r"[『』「」<>]|참고문헌|,\s*[^,]+,", existing))
        replace = is_article or is_citation_or_list
        if not replace:
            return
    dois = {name.casefold() for page, _, line in source if page <= 1
            for name in re.findall(r"\b10\.\d{4,9}/([a-z][a-z0-9]+)\.", line, re.I)}
    volume = result["volume"]["value"]
    if len(dois) != 1 or volume is None:
        return
    evidence = {}
    for page in (1, 2, 3):
        for channel, kind, _box, text in channel_blocks(doc_dir).get(page, ()):
            if kind not in ("Page-header", "Page-footer", "Text"):
                continue
            match = re.fullmatch(r"\s*([A-Za-z][A-Za-z0-9]{2,})\s*[-–]\s*(\d{1,3})\s*", text)
            if not match or match[1].casefold() not in dois or int(match[2]) != volume:
                continue
            support = evidence.setdefault(match[1].casefold(), set())
            support.add((page, channel))
            if kind in ("Page-header", "Page-footer") or len(support) >= 2:
                result["journal"] = {"value": match[1] + "-", "uid": None,
                                     "confidence": {"level": "mid", "source": "layoutx_doi_masthead"}}
                return


_NAMED_KO_MASTHEAD = re.compile(
    r"^\s*(?:\d{1,4}\s+[·|]?\s*)?([가-힣][가-힣 ·]{2,35}?)\s+"
    r"제?\s*(\d{1,3})\s*권\s*제?\s*(\d{1,3})\s*호(?=\s|[().,]|$)")
_NAMED_EN_MASTHEAD = re.compile(
    r"^\s*(?:\d{1,4}\s+)?([A-Za-z][A-Za-z &'-]{4,75}?)\s+"
    r"Vol\.?\s*(\d{1,3})[\s,]+No\.?\s*(\d{1,3})(?=\D|$)", re.I)


def _channel_named_masthead(doc_dir, result, excluded):
    """Recover a short journal name from repeated headers with matching volume and issue."""
    if result["journal"]["value"] or not all(result[key]["value"] is not None for key in ("volume", "issue")):
        return
    volume, issue = (result[key]["value"] for key in ("volume", "issue"))
    votes = {}
    for page, blocks in channel_blocks(doc_dir).items():
        for _, kind, _box, text in blocks:
            if kind not in ("Page-header", "Page-footer"):
                continue
            for line in text.splitlines():
                match = _NAMED_KO_MASTHEAD.match(line) or _NAMED_EN_MASTHEAD.match(line)
                if not match or (int(match[2]), int(match[3])) != (volume, issue):
                    continue
                name = match[1].strip()
                if _fold(name) in excluded or grammar._JOURNAL_NOISE.fullmatch(name):
                    continue
                votes.setdefault(name, set()).add(page)
    supported = [name for name, pages in votes.items() if len(pages) >= 2]
    if len(supported) == 1:
        result["journal"] = {"value": supported[0], "uid": None,
                             "confidence": {"level": "mid", "source": "layoutx_repeated_named_masthead"}}


_CHANNEL_OCR_JOURNAL = re.compile(
    r"[가-힣][가-힣 ·]{1,48}?(?:학회지|학술지|논문집|학보|회지|저널)")


def _within_one_edit(left, right):
    if left == right or abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right)) == 1
    if len(left) > len(right):
        left, right = right, left
    positions = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
    if not positions:
        return True
    i = positions[0]
    return left[:i] == right[:i] and left[i:] == right[i + 1:]


def _correct_channel_ocr_typo(result, rows):
    """用首页原始渠道页眉纠正单字 OCR 错读；年卷期锚定，唯一候选才覆盖 regex 值。

    非结构行、无年卷期、跨字改名和多候选均拒绝；证据保留渠道及原文行。
    回滚时移除 analyze_masthead 中的调用即可恢复统一层候选。
    """
    current = result["journal"]
    old = current["value"]
    if not old or current["uid"] is None or current["confidence"]["source"] != "regex":
        return None
    votes = {}
    for channel, kind, text in rows:
        if kind != "Page-header":
            continue
        printable = html.unescape(re.sub(r"<[^>]*>", " ", text))
        volume = grammar._KWAN.search(printable)
        if not volume or not grammar._HO.search(printable) or not grammar._YEAR.search(printable):
            continue
        prefix = printable[:volume.start()]
        for match in _CHANNEL_OCR_JOURNAL.finditer(prefix):
            name = match.group().strip()
            if _within_one_edit(old, name):
                votes.setdefault(name, {})[channel] = printable.strip()
    if len(votes) != 1:
        return None
    name, evidence = next(iter(votes.items()))
    result["journal"] = {"value": name, "uid": current["uid"],
                         "confidence": {"level": "high" if len(evidence) >= 2 else "mid",
                                        "source": "layoutx_channel_ocr_typo"}}
    return {"old": old, "new": name, "channels": evidence}


_IMPRINT_LINE = re.compile(
    r"^([가-힣][가-힣 ·]{2,35}?)(?:\s*\([A-Za-z][^()\n]{3,90}\))?\s+"
    r"((?:19|20)\d{2})\s*년\s*제\s*(\d{1,3})\s*권\s*[/·]?\s*제\s*(\d{1,3})\s*호")


def _apply_channel_imprint(doc_dir, result, pages):
    """Extract the journal's own issue imprint when bound into the article PDF."""
    fields = ("journal", "year", "volume", "issue")
    if all(result[field]["value"] is not None for field in fields):
        return
    candidates = set()
    channels = channel_blocks(doc_dir)
    for p in pages[-3:]:
        reads = {}
        for channel, kind, _box, text in channels.get(p + 1, ()):
            if kind in ("Table", "Text", "Section-header"):
                text = re.sub(r"(?i)</tr\s*>", "\n", html.unescape(text))
                reads.setdefault(channel, []).append(re.sub(r"<[^>]*>", " ", text))
        for blocks in reads.values():
            text = "\n".join(blocks)
            if not all(re.search(term + r"\s*[:：]", text) for term in ("발행처", "발행인", "발행일")):
                continue
            for line in text.splitlines():
                match = _IMPRINT_LINE.match(line.strip())
                if match and int(match[2]) in grammar.YEAR_OK and int(match[3]) > 0 and int(match[4]) > 0:
                    candidates.add((match[1].strip(), *(int(v) for v in match.groups()[1:])))
    if len(candidates) != 1:
        return
    for field, value in zip(fields, candidates.pop()):
        previous = result[field]
        replace_journal = field == "journal" and previous["confidence"]["source"] == "running_header"
        if replace_journal or (previous["value"] is None and previous["confidence"]["source"] != "volume_only"):
            result[field] = {"value": value, "uid": None,
                             "confidence": {"level": "high", "source": "layoutx_printed_imprint"}}


def _channel_page_series(doc_dir, pages, last_body):
    """Read standalone raw-channel folios when the merged blocks lost them."""
    offsets = {}
    page_set = set(pages)
    for page, blocks in channel_blocks(doc_dir).items():
        index = page - 1
        if index not in page_set:
            continue
        for _ch, kind, _box, text in blocks:
            if kind not in ("Page-number", "Page-footer"):
                continue
            match = re.fullmatch(r"\s*[-–—]?\s*(\d{1,4})\s*[-–—]?\s*", text)
            if match and (offset := int(match[1]) - index) > 0:
                offsets.setdefault(offset, set()).add(index)
    if not offsets or len(pages) < 2:
        return None
    offset, support = max(offsets.items(), key=lambda item: len(item[1]))
    if len(support) < min(3, len(pages)) or len(support) * 2 <= len(pages) or any(
            other != offset and len(indexes) >= len(support) for other, indexes in offsets.items()):
        return None
    page_values = {page: page + offset if page in support else None for page in pages}
    return grammar._derive_pages(page_values, last_body)


def _prefer_page_series(result, derived, page_values, source, pdata):
    if not derived or derived[0] <= 0 or derived[3] <= 0:
        return
    first, last, support, offset = derived
    value = f"{first}-{last}"
    pages = result["pages"]
    if pages["value"] == value:
        return
    if pages["value"] is not None:
        observations = sum(number is not None for number in page_values.values())
        if support < 3 or support * 2 <= observations:
            return
        locations = {(page, uid) for page, uid, _ in source if uid == pages["uid"]}
        for page, uid in locations:
            for unit in pdata[page]["unified"]:
                if unit["uid"] != uid:
                    continue
                if unit["type"] in STRUCT_TYPES or (page == 0 and (
                        unit["box"][1] < .12 * pdata[page]["h"]
                        or grammar._front_biblio_text(unit.get("main_text") or ""))):
                    return
    result["pages"] = {"value": value, "uid": None,
                       "confidence": {"level": "mid" if support >= 3 else "low",
                                      "source": "layoutx_page_series"}}


def _resolve_equal_issue_numbers(result, source):
    """Keep independently labeled numbers and discard a duplicate inferred number."""
    value = result["issue"]["value"]
    if value is None or value != result["volume"]["value"]:
        return
    audit = result.get("_audit") or {}
    issue_pages = sorted((audit.get("issue_candidates") or {}).get(str(value)) or [])
    volume_pages = sorted(page for key, pages in (audit.get("volume_candidates") or {}).items()
                          if key.endswith(f":{value}") for page in pages)
    if not (value > 20 or (issue_pages and issue_pages == volume_pages)):
        return
    if any(grammar._DOI_YIV.search(line) for _, _, line in source):
        return
    labeled_volume = any(int(m[1]) == value for _, _, line in source
                         for pat in (grammar._VOLEN, grammar._KWAN_BARE) for m in pat.finditer(line))
    labeled_issue = any(int(m[1]) == value for _, _, line in source
                        for pat in (grammar._NOEN, grammar._HO) for m in pat.finditer(line))
    if labeled_volume and labeled_issue:
        return
    field = "volume" if labeled_issue else "issue"
    result[field] = {"value": None, "uid": None,
                     "confidence": {"level": "low", "source": f"layoutx_duplicate_{field}"}}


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


def _correct_month_journal_fragment(result, source, pdata, pages, excluded, lang):
    current = result["journal"]
    if not re.fullmatch(r"(?i)january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec",
                        current["value"] or ""):
        return None
    strong = _strong_en_masthead(source, pdata, pages, excluded, "en")
    if not strong:
        return None
    name, uid, level = strong
    if _title_key(result["journal_en"]["value"] or "") != _title_key(name):
        return None
    old = current["value"]
    result["journal"] = {"value": name, "uid": uid,
                         "confidence": {"level": level, "source": "layoutx_en_masthead"}}
    return {"old": old, "new": name, "uid": uid}


def _title_key(value):
    return re.sub(r"[^\w]+", "", value.casefold())


_PRINTED_QUOTED_JOURNAL = re.compile(
    r"[『「｢]([^』」｣]{2,45})[』」｣]\s*(?:제\s*)?\d{1,4}\s*[권호집]")
_PRINTED_JOURNAL_BOUNDARY = re.compile(
    r"(?i)(?:\s*(?:[pe][ -]?)?ISSN\s*[:：]?\s*\d{4}\s*[-–]\s*\d{3}[\dX]"
    r"|\s*\(\s*(?:19|20)\d{2}\s*년\s*(?:봄|여름|가을|겨울)\s*호\s*\)"
    r"|\s*통권\s*(?=제?\s*\d{1,4}\s*호)"
    r"|\s*제\s*권\s*제\s*호(?=\s+(?:19|20)\d{2}\s*년)"
    r"|\s*(?:제\s*)?\d{1,4}\s*권\s*(?:제\s*)?\d{1,4}\s*호"
    r"|\s*(?:제\s*)?\d{1,4}\s*호\s*(?=\s|[.,(]|$)"
    r"|\s+\d{1,3}\s*\(\s*\d{1,3}\s*\)\s*:"
    r"|\s*(?:[, ]+(?:19|20)\d{2}\s*,?)?\s+\bVol(?:ume)?\.?\s*\d)")
_PRINTED_KO_NAME = re.compile(r"[가-힣一-鿿][가-힣一-鿿0-9·ㆍ・:：&(),. \-]{2,64}")
_JOURNAL_NAME_SUFFIX = re.compile(r"(?:학회지|학술지|학보|논문지|학연구|저널|논총|학지)$")
_PRINTED_PUBLISHER_SUFFIX = re.compile(r"(?:학회|협회|학술원|연구원|연구소)$")
_HANGUL_AUTHOR_SEQUENCE = re.compile(r"[가-힣]{2,4}(?:[,·ㆍ][가-힣]{2,4}){1,5}")
_PRINTED_NLM_CITATION = re.compile(r"\s+(?:19|20)\d{2}\s*;\s*\d{1,4}(?:\s*\(\d{1,3}\))?\s*:")
_PRINTED_ARTICLE_RUBRICS = {"case report", "letter", "original article", "review article",
                             "research article", "brief report", "editorial"}
_PRINTED_RUBRIC_KEYS = {_title_key(rubric) for rubric in _PRINTED_ARTICLE_RUBRICS}
_ISSUE_RUBRIC = re.compile(r"(?:특별|특집|증간|기념|창간)\s*호")


def _primary_journal_cue(text):
    """Return a printed name and the citation marker that anchors its boundary."""
    text = re.sub(r"[\x00-\x1f]", " ", text).strip()
    text = grammar._strip_jrubric_prefix(text)
    if re.match(r"^(?:[pe][ -]?)?ISSN\b", text, re.I):
        text = re.sub(r"^(?:[pe][ -]?)?ISSN\s*[:：]?\s*\d{4}\s*[-–]\s*\d{3}[\dX]\s*", "", text, flags=re.I)
    if match := _PRINTED_QUOTED_JOURNAL.search(text):
        return match[1].strip(), "quoted_issue"
    if match := _PRINTED_JOURNAL_BOUNDARY.search(text):
        prefix = text[:match.start()].strip(" ,.;|")
        if prefix:
            return prefix, "citation"
    return text, None


def _running_band(page, box, height):
    return page > 0 and len(box) == 4 and (box[3] < .10 * height or box[1] > .90 * height)


def _prefer_primary_printed_journal(result, doc_dir, pdata, pages, meta, excluded):
    """Prefer the primary Korean or Hanja name when the article prints it with corroboration."""
    primary = result["journal"]
    if (primary.get("confidence") or {}).get("source") == "layoutx_channel_ocr_typo":
        return None
    existing = primary["value"] or ""
    old_key = _title_key(existing)
    is_latin = bool(re.search(r"[A-Za-z]{2}", existing) and not re.search(r"[가-힣]", existing))
    votes = {}
    front = pdata[pages[0]]
    height = (front.get("h") or 1)
    titles = [_title_key((meta.get(k) or {}).get("value") or "") for k in ("title", "title_en")]

    def add(page, channel, uid, text, kind, in_front_band, nearby_citation=False, in_running_band=False):
        has_context = kind in ("Page-header", "Page-footer") or in_front_band or in_running_band
        if not has_context:
            return
        for line in text.splitlines():
            if is_latin and kind == "Page-header" and (nlm := _PRINTED_NLM_CITATION.search(line)):
                printed = line[:nlm.start()].strip()
                key = _title_key(printed)
                if key and old_key.endswith(key) and old_key[:-len(key)] in _PRINTED_RUBRIC_KEYS:
                    votes.setdefault(key, []).append((page, channel, uid, printed, "nlm_rubric", line.strip()))
                    continue
            name, cue = _primary_journal_cue(line)
            if cue is None and kind != "Page-header" and not (in_front_band or in_running_band):
                continue
            name = re.sub(r"^\s*\d{1,4}\s+[/|· ]*", "", name).strip(" 「」『』｢｣,·|")
            english = re.search(
                r"\s*(?:\(?(?:The\s+)?(?:Korean\s+)?Journal\s+of\s+.+"
                r"|[∙·•|]\s*[A-Za-z]+(?:\s+[A-Za-z][\w&'-]*){1,10})\)?$", name, re.I)
            if english and re.search(r"[가-힣]", name[:english.start()]):
                name = name[:english.start()].rstrip(" (")
                cue = cue or "bilingual"
            if (nearby_citation and len(name.split()) <= 3 and len(_title_key(name)) <= 14
                    and not _PRINTED_PUBLISHER_SUFFIX.search(name)):
                cue = cue or "adjacent_issue"
            if (not _PRINTED_KO_NAME.fullmatch(name) or grammar._JOURNAL_NOISE.fullmatch(name)
                    or _ISSUE_RUBRIC.fullmatch(name)
                    or (_HANGUL_AUTHOR_SEQUENCE.fullmatch(re.sub(r"\s+", "", name))
                        and not name.endswith("연구"))):
                continue
            key = _title_key(name)
            strongly_anchored = cue in ("citation", "quoted_issue", "bilingual", "adjacent_issue")
            if (len(key) < 3 or (not strongly_anchored and _fold(name) in excluded)
                    or (not strongly_anchored and any(
                        len(key) >= 8 and (key == title or grammar._gdice(key, title[:len(key)]) >= .9)
                        for title in titles if title))):
                continue
            votes.setdefault(key, []).append((page, channel, uid, name, cue, line.strip()))

    for page in pages[:8]:
        for unit in pdata[page]["unified"]:
            box = unit.get("box") or [0, 0, 0, 0]
            add(page, "unified", unit["uid"], unit.get("main_text") or "", unit["type"],
                page == 0 and box[1] <= .28 * height and unit["type"] in ("Text", "Section-header"),
                in_running_band=_running_band(page, box, height))
    raw = channel_blocks(doc_dir)
    for page in range(1, min(9, len(pages) + 1)):
        blocks = raw.get(page, ())
        citation_rows = [(channel, box[1]) for channel, kind, box, source in blocks
                         if page == 1 and kind in ("Text", "Page-header") and len(box) == 4
                         and box[1] <= .28 * height and
                         (grammar._VOLEN.search(source) and grammar._NOEN.search(source)
                          or re.search(r"^\s*제\s*\d+\s*권\s*제\s*\d+\s*호", source)
                          or re.search(r"^\s*제\s*\d+\s*호\s*[·]?\s*(?:19|20)\d{2}\s*년", source))]
        for channel, kind, box, source in blocks:
            own_citation = bool(grammar._VOLEN.search(source) and grammar._NOEN.search(source)
                                or re.search(r"(?:^|\n)\s*제\s*\d+\s*권\s*제\s*\d+\s*호", source)
                                or re.search(r"(?:^|\n)\s*제\s*\d+\s*호\s*[·]?\s*(?:19|20)\d{2}\s*년", source))
            near = (page == 1 and kind in ("Text", "Page-header") and len(box) == 4
                    and (own_citation or any(
                        other == channel and 0 < y - box[1] <= .08 * height for other, y in citation_rows)))
            add(page - 1, channel, None, source, kind,
                page == 1 and len(box) == 4 and box[1] <= .28 * height and kind in ("Text", "Section-header"),
                near, in_running_band=_running_band(page - 1, box, pdata[page - 1].get("h") or height))

    source_citation = False
    source_anchored = False
    if primary["uid"]:
        for page in pages:
            for unit in pdata[page]["unified"]:
                if unit["uid"] != primary["uid"]:
                    continue
                for line in (unit.get("main_text") or "").splitlines():
                    if existing not in line:
                        continue
                    if grammar._BOUNDARY.search(line) or grammar._ISSN.search(line) or grammar._DOI.search(line):
                        source_anchored = True
                    tail = line.split(existing, 1)[1]
                    if re.match(r"\s*(?:\((?:19|20)\d{2}\)|[』」])", tail):
                        source_citation = True
    source_unanchored = bool(primary["uid"]) and not source_anchored

    author_keys = [_title_key(author.get("name") or "") for author in meta.get("authors") or []]
    author_keys = [key for key in author_keys if key]
    current_authors = bool(author_keys and all(key in old_key for key in author_keys)
                           and sum(len(key) for key in author_keys) * 2 >= len(old_key))
    current_unsupported = bool(existing) and not any(
        key == old_key and any(row[4] for row in rows) for key, rows in votes.items())

    # A channel can glue an institutional publisher to the journal name.
    # Only corroborate a shorter name that another channel prints directly.
    glued = {}
    for key, rows in votes.items():
        if not any(r[4] for r in rows):
            continue
        for longer, long_rows in votes.items():
            if longer != key and longer.endswith(key) and _PRINTED_PUBLISHER_SUFFIX.search(longer[:-len(key)]):
                glued.setdefault(key, []).extend(r for r in long_rows if r[4])

    scored = []
    fused_keys = {_title_key(r[3]) for rows in glued.values() for r in rows}
    for key, rows in votes.items():
        if key == old_key or key in fused_keys:
            continue
        if (old_key.startswith(key) and re.search(r"[가-힣]", existing)
                and re.search(r"[A-Za-z]", existing)):
            continue
        anchored = [r for r in rows if r[4]]
        corroboration = rows + glued.get(key, [])
        channels = {r[1] for r in corroboration if r[1] != "unified"}
        anchored_channels = {r[1] for r in corroboration if r[4] and r[1] != "unified"}
        unified_pages = {r[0] for r in corroboration if r[1] == "unified" and r[4]}
        earlier = any(r[0] == 0 for r in rows)
        standalone_journal = len(key) <= 14 and any(
            r[0] == 0 and _JOURNAL_NAME_SUFFIX.search(r[3]) and re.fullmatch(r"[가-힣 ]+", r[3])
            for r in rows)
        distinct_pages = len({r[0] for r in corroboration})
        quote = any(r[4] == "quoted_issue" for r in anchored)
        front_doi = any(r[0] == 0 and r[4] == "citation" and grammar._DOI.search(r[5])
                        and grammar._VOLEN.search(r[5]) and grammar._NOEN.search(r[5]) for r in corroboration)
        if not (len(anchored_channels) >= 2 or (anchored and distinct_pages >= 2 and len(channels) >= 2)
                or (len(unified_pages) >= 2 and len(channels) >= 1 and distinct_pages >= 3)
                or (front_doi and len(channels) >= 1)
                or (quote and earlier and len(channels) >= 2)
                or (standalone_journal and len(channels) >= 2 and (is_latin or not existing))):
            continue
        is_polluted = bool(re.search(r"(?i)ISSN|https?://|\bDOI\b|\d\s*[권호]|^[제\s\d권호]+$", existing))
        is_publisher = bool(_PRINTED_PUBLISHER_SUFFIX.search(existing) or
                            re.search(r"학회(?:\s*논문집|\s*\[.*\])$", existing))
        shares_name = old_key.startswith(key) or old_key.endswith(key)
        is_article = any(len(old_key) >= 3 and old_key in title for title in titles if title)
        is_author_list = current_authors or (earlier and bool(anchored) and bool(
            _HANGUL_AUTHOR_SEQUENCE.fullmatch(re.sub(r"\s+", "", existing))))
        is_prose = bool(len(old_key) > 60 or existing.count(",") >= 2
                        or re.search(r"^(?:본 연구|셋째|다음으로|마지막으로|또한|관계회사|금융시장)|[<>#]|[가-힣][.!?](?:\s|$)", existing))
        if existing and not (is_latin or is_polluted or is_publisher or shares_name or is_article
                             or is_author_list or source_citation or source_unanchored or current_unsupported
                             or is_prose or quote):
            continue
        score = (quote, bool(anchored), earlier, len(anchored_channels), distinct_pages, len(channels))
        scored.append((score, rows, corroboration))
    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored or (len(scored) > 1 and scored[0][0] == scored[1][0]):
        return None
    _, rows, corroboration = scored[0]
    row = next((r for r in rows if r[4] == "quoted_issue"), None)
    if row is None:
        row = next((r for r in rows if r[4] and r[2]), None) or next((r for r in rows if r[4]), rows[0])
    page, channel, uid, name, cue, line = row
    result["journal"] = {"value": name, "uid": uid,
                         "confidence": {"level": "high" if cue else "mid",
                                        "source": "layoutx_primary_printed_journal"}}
    return {"page": page + 1, "channel": channel, "cue": cue, "line": line,
            "support": len({(r[0], r[1]) for r in corroboration})}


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
        if grammar._JOURNAL_NOISE.fullmatch(label) or re.fullmatch(
                r"(?i)january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec",
                str(label)):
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


def extract_masthead(doc, out_root, *, source_only=False):
    doc_dir = os.path.join(out_root, doc)
    metadata_path = os.path.join(doc_dir, "metadata.json")
    with io.open(metadata_path, encoding="utf-8") as fh:
        meta = json.load(fh)
    result, audit = analyze_masthead(doc_dir, meta, source_only=source_only)
    meta.update(result)
    with io.open(metadata_path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    return result, audit


def analyze_masthead(doc_dir, meta, *, source_only=False):
    """Extract bibliographic fields without updating the source metadata."""
    pages, pdata = read_unified(os.path.join(doc_dir, "unified"))
    source, page_values, last_body = _source_regions(pdata, pages)
    lang = _langid.classify_page(pdata[0])
    excluded = _excluded(meta)
    result = grammar.extract(source, len(pages), excluded, lang=lang)
    channel_ocr = _correct_channel_ocr_typo(result, [
        (channel, kind, text)
        for channel, kind, _box, text in channel_blocks(doc_dir).get(1, ())])
    if channel_ocr:
        result.setdefault("_audit", {})["journal_channel_ocr"] = channel_ocr
    if result["volume"]["value"] is None:
        header_ids = {u["uid"] for p in pages for u in pdata[p]["unified"]
                      if u["type"] in ("Page-header", "Page-footer")}
        if header_ids:
            headers = grammar.extract(source, len(pages), excluded, lang=lang, header_uids=header_ids)
            if headers["volume"]["value"] is not None:
                result["volume"] = headers["volume"]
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
    _prefer_page_series(result, derived, page_values, source, pdata)
    channel_series = None
    if result["pages"]["value"] is None:
        channel_series = _channel_page_series(doc_dir, pages, last_body)
        if channel_series:
            first, last, _, _ = channel_series
            result["pages"] = {"value": f"{first}-{last}", "uid": None,
                               "confidence": {"level": "mid", "source": "layoutx_channel_page_series"}}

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
    grammar._apply_doi_series(result, full_source, printed_source=source, source_only=source_only)
    grammar._apply_nlm_vi(result, source)   # 2026-12-02 T05: 页眉 NLM 'YYYY;V(I):P-P' 补卷期
    registry_journal = None if source_only else grammar._apply_journal_registry(result, source)
    grammar._latin_biblio_overrides(result, source, lang)
    _channel_issue_fields(doc_dir, result)
    _apply_channel_imprint(doc_dir, result, pages)
    _channel_doi_masthead(doc_dir, result, source, meta)
    _channel_named_masthead(doc_dir, result, _excluded({k: meta.get(k) for k in ("title", "title_en")}))
    month_fragment = _correct_month_journal_fragment(result, source, pdata, pages, excluded, lang)
    if result["year"]["value"] is None:
        year = _channel_editorial_year(doc_dir, pages)
        if year:
            result["year"] = {"value": year, "uid": None,
                              "confidence": {"level": "mid", "source": "layoutx_channel_editorial_note"}}
    _resolve_equal_issue_numbers(result, source)
    if result["journal"]["confidence"]["source"] != "doi_registry":
        _correct_printed_journal(result, pdata, pages, meta)
    journal_selection = _prefer_primary_printed_journal(result, doc_dir, pdata, pages, meta, excluded)
    audit = result.pop("_audit", {})
    result.pop("_internal", None)
    if registry_journal:
        audit["journal_registry"] = registry_journal
    if month_fragment:
        audit["journal_month_fragment"] = month_fragment
    if journal_selection:
        audit["journal_masthead_selection"] = journal_selection
    audit["layout_candidate_count"] = len(source)
    if derived:
        audit["layout_page_series"] = {"first": derived[0], "last": derived[1],
                                       "support": derived[2], "offset": derived[3]}
    if channel_series:
        audit["layout_channel_page_series"] = dict(zip(("first", "last", "support", "offset"), channel_series))
    return result, audit
