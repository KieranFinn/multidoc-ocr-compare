"""Rebuild a reference only inside printed margins independently attested by saved OCR.

An OCR unit can end before its printed row or repeat a last line. Use the
printed column to set both ends, then check the structural breaks and all rows.
The original raw string and record identifier stay attached to the result.
"""
import re

from printed.reference_pages import key, plain
from printed.reference_register import _corrected_areas, _linegroup
from printed.reference_turns import _aligned
from printed import reference_insets


NAMES = (
    "headline_at_dated_fold", "closed_quoted_report", "series_inside_numbered_title",
    "bracket_after_case_heading", "book_series_before_publication_place",
    "book_subtitle_inside_raised_letters", "question_before_serial_subtitle",
    "serial_list_in_initials", "duplicated_last_imprint_line",
    "translated_heading_repeated_byline", "split_journal_after_subtitle",
    "byline_in_other_column",
) + reference_insets.NAMES


def _bounded(flow, n, raw):
    matches = []
    if len(raw) < 26 or not 0 < n <= flow.count:
        return
    for c, column in enumerate(flow.at(n)["columns"]):
        for i, first in enumerate(column):
            if not key(first["text"]).startswith(raw[:8]):
                continue
            for end in range(i + 1, min(i + 10, len(column)) + 1):
                if not key(column[end - 1]["text"]).endswith(raw[-8:]):
                    continue
                band = column[i:end]
                p = key("".join(t["text"] for t in band))
                if (not _linegroup(band) or p not in flow.at(n)["stream"]
                        or flow.locate(n, p) != (c, i, end - 1, 0, 0)):
                    continue
                matches.append((c, band, p))
    if len(matches) == 1:
        return matches[0]


def _attest(flow, n, col, band, p, base):
    votes = flow.ocr(n, p)
    by_line = [flow.ocr(n, key(r["text"])) for r in band]
    proof = dict(page=n, column=col, rows=band, base_rule=base, ocr=votes,
                 ocr_by_row=by_line, mode="printed_column_by_line")
    if not votes:
        if not all(by_line):
            # A visibly printed first word may be lost in the transcription
            # that correctly reads the line ending. Require overlapping runs.
            if (base != "serial_comma_in_title" or len(band) < 3 or by_line[0]
                    or any(len(v) < 2 for v in by_line[1:])):
                return
            s = key(band[0]["text"])
            if len(s) < 35:
                return
            windows = [dict(start=i, text=s[i:i+20], channels=flow.ocr(n, s[i:i+20]))
                       for i in sorted(set(range(0, len(s)-19, 7)) | {len(s)-20})]
            if not all(v["channels"] for v in windows):
                return
            proof.update(windows=windows, first_tokens=windows[0]["channels"],
                         middle_tokens=by_line[1], last_tokens=by_line[-1])
        else:
            center = p[len(p)//2-5:len(p)//2+5]
            mid = flow.ocr(n, center)
            if not mid:
                return
            proof.update(first_tokens=by_line[0], middle_tokens=mid,
                         center_run=center, last_tokens=by_line[-1])
    return proof


def _unchanged_numbers(fields, row):
    return all(not row.get(k) or key(u) == key(row[k]) for k, u in fields.items()
               if k in ("volume", "issue", "pages", "year", "doi"))


def _inside(flow, row, fields, base, proof, text, p):
    from printed.complete_references import _internal, _short_journal
    old = key(row["raw"])
    title, source = fields["title"], fields["source"]
    areas = _corrected_areas(old, p, title, source)
    before = key(row["title"])
    if not areas:
        if (base != "city_after_title" or not re.search(r"(?i)<(?:sub|sup)>", row["raw"])
                or len(proof["rows"]) < 3
                or not re.fullmatch(r"[^,:.]{3,26}: [^:.]{3,60} Press", source)):
            return
        again = _internal(dict(row, raw=text))
        if not again or again[0] != base or again[1]["source"] != source:
            return
        longer = again[1]["title"].strip()
        if (not key(longer).startswith(key(title)) or not key(title).startswith(before)
                or not re.fullmatch(r"[A-Za-z ,'’-]{5,90}: [A-Z][A-Za-z '\-]{4,90}",
                                    longer[len(title.rstrip()):].strip())):
            return
        return 5, dict(fields, title=longer)
    t, s = areas
    repaired = dict(fields, title=t, source=s)
    if len(key(t)) < len(before) + 3 or not before or "," not in t:
        return
    if base == "comma_before_edition_date":
        if (key(t.split(",")[0]) == before and re.search(r"‘[^’]{2,45}’", t)
                and len(proof["rows"]) == 2 and key(proof["rows"][-1]["text"]) == key(s)
                and re.fullmatch(r"[가-힣 ]{2,18}\d{1,2}월\s*\d{1,2}일", s)):
            return 0, repaired
    if base == "title_before_press":
        if (re.fullmatch(r"‘[^’]+,[^’]+’ [^.,]{4,80}", t) and
                re.fullmatch(r"[가-힣 ]{2,22}(연구원|연구소|센터)", s)
                and min(map(len, proof["ocr_by_row"])) >= 2):
            return 1, repaired
        m = re.fullmatch(r"([^,.]+: [^,.]+, [^,.]+ and [A-Z][a-z]{2,29}), ([A-Z][a-z]{4,19})", t)
        if (m and re.fullmatch(r"[A-Z][A-Za-z ]{1,40} University Press", s)
                and key(t.split(",")[0]) == before and len(proof["ocr"]) >= 2
                and key(m[2]+"."+s) in p):
            return 4, dict(fields, title=m[1], source=m[2]+". "+s)
    if (base == "period_in_short_journal" and row["style"] == "numbered"
            and _short_journal(s) and fields.get("issue") and fields.get("pages")
            and re.fullmatch(r"[가-힣 ]+,[가-힣 ]+,[가-힣 ]+", t)
            and re.search(r"\(\d+\)\s*:\s*\d+\s*[-–]\s*\d+\.?$", text)
            and proof["ocr"]):
        return 2, repaired
    if base == "bracketed_journal_delimiter" and re.search(r"‘[^’]+’", t) and t.endswith(("-", "–")):
        m = re.fullmatch(r"(<[^<> \d]{2,22}>),\s*(\d+)권,\s*(\d+[-–]\d+)", s)
        if m and key(proof["rows"][-1]["text"]) == key(s) and proof["ocr"]:
            return 3, dict(repaired, source=m[1], volume=m[2], pages=m[3])


def _serial(row, fields, base, proof, text, p):
    from printed.complete_references import _body, _imprint, _boundary, _closed_run
    body = _body(row, text)
    if not body or not fields.get("volume") or not fields.get("pages"):
        return
    if row.get("doi"):
        tail = re.search(r" https?://doi\.org/(\S+)$", body)
        if not tail or key(tail[1]) != key(row["doi"]):
            return
        body = body[:tail.start()]
    result = _imprint(body)
    if not result or any(key(result[1].get(k)) != key(fields.get(k))
                         for k in ("volume", "issue", "pages")):
        return
    lead = result[0]
    if base == "serial_quote_in_title" and row.get("doi") and proof["ocr"]:
        title = re.fullmatch(r"(“([^“”]{5,95})”:\s+[^.]{12,140})\. ([A-Z][a-z]+ of [A-Za-z \-&]{6,100})", lead)
        if (title and key(title[2]) == key(row["title"]) and fields.get("issue")
                and key(fields["source"])[-16:] == key(title[3])[-16:]
                and key(title[1])[-8:] == key(fields["title"])[-8:]):
            return 6, dict(fields, title=title[1], source=title[3])
    if base != "serial_comma_in_title":
        return
    bound = _boundary(lead)
    if not bound:
        return
    t, s, delim = bound
    if ("windows" in proof and row["style"] == "numbered" and key(s) == key(fields["source"])
            and re.search(r", [^,]*\b(?:[A-Z]\.){2,} and [A-Z][a-z]+$", t) and fields.get("issue")
            and (gap := _closed_run(key(fields["title"]), key(t)))
            and len(gap[0]) == 1 and not gap[1] and key(fields["title"]).startswith(key(row["title"]))):
        return 7, dict(fields, title=t, source=s)
    if (len(proof["rows"]) >= 2 and delim == "abbreviation" and len(proof["ocr"]) >= 2
            and key(row["raw"]) == p + key(proof["rows"][-1]["text"]) and
            key(row["title"]) == key(t+s)+key(fields["volume"])):
        return 8, dict(fields, title=t, source=s)



def _repeat(flow, row, fields, base):
    n, y = row["page"], str(row["year"])
    if base != "city_after_title" or not re.search(r"역$", row["authors_raw"]):
        return
    m = re.fullmatch(r"([가-힣]{2,6} [가-힣]{2,6}) ([가-힣]{2,4}역)", row["authors_raw"])
    if not m or row.get("authors") != row["authors_raw"].split():
        return
    old = key(row["raw"])
    name = key(m[1])
    if old.count(name) != 2 or not old.startswith(name):
        return
    matches = []
    for c, column in enumerate(flow.at(n)["columns"]):
        for i, item in enumerate(column):
            text = plain(item["text"])
            u = re.fullmatch(r"([가-힣]{2,6} [가-힣]{2,6})[.,]?\s*"+re.escape(m[2])
                             + r"\s*\("+y+r"\)\.\s*(<[^<>]+:\s*[^<>]+,\s*[^<>]+ 편>)\.\s*"
                             r"([가-힣]{2,7}:\s*[가-힣]{2,14})\.?", text)
            if not u:
                continue
            p, printed = key(text), key(u[1])
            if (len(name) != len(printed) or sum(a != b for a,b in zip(name,printed)) != 1
                    or old.replace(name, printed) != p or printed not in key(u[2])
                    or flow.locate(n,p) != (c,i,i,0,0) or p not in flow.at(n)["stream"]
                    or key(u[3]) != key(fields["source"]) or not flow.ocr(n,p)):
                continue
            end = flow.ocr(n,key(u[2].split(",")[-1]+u[3]))
            if len(end) < 2:
                continue
            title = re.sub(r"\s+,", ",", u[2])
            names = u[1]+" "+m[2]
            patch = dict(fields, title=title, source=u[3], authors=names.split(), authors_raw=names)
            proof = dict(page=n, column=c, rows=[item], base_rule=base, full_text=text,
                         ocr=flow.ocr(n,p), ocr_end=end, mode="twice_in_same_row")
            matches.append((NAMES[9], patch, proof))
    if len(matches) == 1:
        return matches[0]


def _wrap(flow, row, fields, base):
    n = row["page"]
    if (base != "serial_quote_in_title" or not row["title"].rstrip().endswith(":")
            or not fields.get("pages") or not fields.get("issue") or n >= flow.count):
        return
    source = fields["source"]
    if not (re.fullmatch(r"[가-힣]{4,16}", source) and "「"+source+"」" in fields["title"]
            and key(fields["title"]).startswith(key(row["title"]))):
        return
    a,b = flow.at(n),flow.at(n+1)
    if len(a["columns"]) != 1 or len(b["columns"]) != 1:
        return
    prev, following = a["columns"][0],b["columns"][0]
    if len(prev)<3 or len(following)<2:
        return
    head, footer = prev[-2:]
    size = head["size"]
    if (head["baseline"] < .70*a["height"] or footer["baseline"]-head["baseline"] < 2*size
            or not key(footer["text"]).isdigit() or abs(footer["box"][0]-.5*a["width"])>.12*a["width"]):
        return
    for j,tail in enumerate(following[:min(4,len(following)-1)]):
        next_item = following[j+1]
        if (tail["baseline"] > .25*b["height"] or abs(size-tail["size"]) > .55
                or abs(next_item["box"][0]-head["box"][0])>.5*size
                or abs(prev[-3]["box"][0]-tail["box"][0])>.5*size
                or tail["box"][0]-head["box"][0]<.75*size
                or any(x["baseline"]>tail["baseline"]-1.9*size for x in following[:j])):
            continue
        m = re.fullmatch(r"([가-힣]{1,9}),\s*(\d+)\((\d+)\),\s*(\d+\s*[-–]\s*\d+)\.?", plain(tail["text"]))
        if (not m or not source.endswith(m[1]) or not 0<len(m[1])<len(source)
                or not head["text"].rstrip().endswith(source[:-len(m[1])])
                or any(key(fields.get(k))!=key(v) for k,v in zip(("volume","issue","pages"),m.groups()[1:]))):
            continue
        x,y = key(head["text"]),key(tail["text"])
        if (x+y!=key(row["raw"]) or key(fields["title"]+source) not in x+y
                or flow.locate(n,x)!=(0,len(prev)-2,len(prev)-2,0,0)
                or flow.locate(n+1,y)!=(0,j,j,0,0)):
            continue
        fst,snd = flow.ocr(n,x),flow.ocr(n+1,y)
        if min(len(fst),len(snd))<2:
            continue
        return NAMES[10], fields, dict(
            first_page=n, last_page=n+1, first_column=0, last_column=0,
            first=[head], tail=[tail], style="page", ocr_first=fst, ocr_tail=snd,
            ignored_top=following[:j], ignored_foot=[footer], base_rule=base,
            full_text=plain(head["text"]+tail["text"]), mode="repeated_journal_after_folio")


def _column_byline(flow, rows, i, fields, base):
    """A left-column author group may have been joined to the *next page*.
    Require the true group after the DOI in the right column and the complete
    printed continuation, including its own DOI, before editing any byline.
    """
    from printed.reference_turns import _interval
    from printed.complete_references import _joined
    row = rows[i]
    n = row["page"]
    if (base!="serial_comma_in_title" or i==0 or n>=flow.count or not fields.get("issue")
            or not row.get("pages") or row.get("doi") or row.get("et_al")
            or not key(fields["title"]).startswith(key(row["title"]))
            or rows[i-1].get("page")!=n or len(flow.at(n)["columns"])!=2):
        return
    prior = plain(rows[i-1].get("raw"))
    if not prior.endswith("&"):
        return
    before = flow.at(n)["columns"][-1]
    after = flow.at(n+1)["columns"][0]
    if not before or not before[-1]["text"].rstrip().endswith("&"):
        return
    prior_doi = [k for k,x in enumerate(before[-8:],len(before)-min(len(before),8))
                 if re.fullmatch(r"https?://doi\.org/10\.\d{4,9}/\S+",x["text"].strip())]
    next_doi = [k for k,x in enumerate(after[:10])
                if re.fullmatch(r"https?://doi\.org/10\.\d{4,9}/\S+",x["text"].strip())]
    if not prior_doi or not next_doi or next_doi[0]+1>=len(after):
        return
    h = before[prior_doi[-1]+1:]
    k = next_doi[0]
    if len(h)<2 or not _linegroup(h) or not key(prior).endswith(key("".join(t["text"]for t in before[prior_doi[-1]:]))):
        return
    m = next((j for j in range(min(4,k)) if re.fullmatch(
        r"[A-Z][a-z'-]+, (?:[A-Z]\. ){1,3}\("+str(row["year"])+r"\)\. .+", plain(after[j]["text"]))), None)
    if m is None:
        return
    t = after[m:k+1]
    if not _aligned(t,h[0]["size"]) or t[0]["box"][0]-after[k+1]["box"][0]<.7*h[0]["size"]:
        return
    suffix = key("".join(v["text"] for v in t[:-1]))
    original = key(row["raw"])
    rest = key("".join(str(fields[x]) for x in ("title","source","volume","issue","pages")))
    if not (suffix.endswith(str(row["year"])+rest) and original.endswith(suffix) and len(original)>len(suffix)+14):
        return
    misplaced = original[:-len(suffix)]
    wrong = flow.locate(n,misplaced)
    if not wrong or wrong[0] or wrong[3:]!=(0,0):
        return
    prefix = flow.at(n)["columns"][0][wrong[1]:wrong[2]+1]
    if not _linegroup(prefix) or not prefix[-1]["text"].endswith(",") or not flow.ocr(n,misplaced):
        return
    text = _joined(h[0]["text"], h[1:]+t)
    proof = _interval(flow,n,key(text))
    if (not proof or not proof["original_span"] or proof["first"]!=h or proof["tail"]!=t
            or min(len(proof["ocr_first"]),len(proof["ocr_tail"]))<2):
        return
    names = text.split("("+str(row["year"])+")",1)[0].strip()
    parsed = re.findall(r"([A-Z][a-z'-]+), ((?:[A-Z]\.\s*){1,3})",names)
    byline = [surname+" "+ini.strip().rstrip(".") for surname,ini in parsed]
    if (len(byline)<3 or key("".join(byline))!=key(names) or not row.get("authors")
            or key(byline[-1])!=key(row["authors"][-1])):
        return
    doi = t[-1]["text"].split("doi.org/",1)[1].strip()
    proof.update(base_rule=base, full_text=text, displaced_column=prefix, mode="other_column_above_year")
    return NAMES[11], dict(fields, authors=byline, authors_raw=names.rstrip("."),doi=doi), proof


def again(flow, rows, i, base, fields):
    from printed.complete_references import _joined, title_ok
    row = rows[i]
    if (row.get("style") not in ("authoryear","numbered") or not row.get("year")
            or not row.get("title") or not row.get("authors_raw")
            or (row.get("confidence")or{}).get("source")!="layoutx_region"
            or not fields or not base):
        return
    n = row["page"]
    if not 0<n<=flow.count:
        return
    indirect = ((_repeat(flow,row,fields,base), _wrap(flow,row,fields,base),
                 _column_byline(flow,rows,i,fields,base)) if fields.get("title") and fields.get("source") else ())
    for candidate in indirect:
        if candidate and title_ok(candidate[1]["title"]) and _unchanged_numbers(candidate[1],row):
            return candidate
    span = _bounded(flow,n,key(row["raw"]))
    if not span:
        return
    col, band, p = span
    proof = _attest(flow,n,col,band,p,base)
    if not proof:
        return
    text = _joined(band[0]["text"],band[1:])
    if key(text)!=p:
        return
    if base in (reference_insets._NUMERIC | reference_insets._TRANSFER | reference_insets._MARKED):
        return reference_insets.read_panel(flow,row,fields,base,proof,text,p)
    if not fields.get("title") or not fields.get("source") or not _unchanged_numbers(fields,row):
        return
    result = (_inside(flow,row,fields,base,proof,text,p)
              or _serial(row,fields,base,proof,text,p))
    if not result:
        return
    number,patch = result
    pair = key(patch["title"]+patch["source"])
    if (not title_ok(patch["title"]) or not _unchanged_numbers(patch,row)
            or p.count(pair)!=1 or str(row["year"])not in p[:p.index(pair)]):
        return
    proof.update(full_text=text,printed_title=patch["title"],printed_source=patch["source"])
    return NAMES[number], patch, proof

