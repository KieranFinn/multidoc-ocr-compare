"""Recover clipped inner titles without changing the printed entry or its links."""
import re
import hashlib
from copy import deepcopy
from printed.dual_selection import letters

RULES = ("citation_inner_comma", "citation_inner_quote", "citation_outer_quotes")
VERSION = "physical_citation_v1"
_SERIAL = re.compile(
    r"(?P<t>.{8,450}?[.!?])\s+(?P<s>[A-Za-z가-힣][^:;?!.,\d<>*]{2,80}?),?\s+"
    r"(?P<v>\d{1,3})(?:\((?P<i>\d{1,3})\))?,\s*(?P<p>\d{1,6}\s*[-–~]\s*\d{1,6})"
    r"\.?(?:\s+https?://(?:dx\.)?doi\.org/\S+)?$")
_QUOTED = re.compile(r"“(.{8,400}?)”\s*[.,]?\s*『([^『』]{2,75})』(?=[,.\s(])")


def propose(row):
    raw = " ".join((row.get("raw") or "").split())
    year = str(row.get("year") or "")
    old = letters(row.get("title"))
    if (row.get("printed_structure") or not row.get("uid") or not row.get("page") or
            not old or not re.fullmatch(r"(?:19|20)\d\d",year) or
            not row.get("authors_raw") or row.get("style")!="authoryear"):
        return
    match = re.match(r"(.{2,290}?)\s*\(?"+year+r"[a-z]?\)?[.,]\s+",raw)
    if not match or letters(match[1])!=letters(row["authors_raw"]):
        return
    rest = raw[match.end():]
    if re.search(r"[<>{}*]", rest.split("http")[0]):
        return
    m = _SERIAL.fullmatch(rest)
    if m:
        title, source = m["t"].removesuffix("."), m["s"].strip()
        if any(row.get(f) and letters(str(row[f]))!=letters(m[g]) for f,g in
               (("volume","v"),("issue","i"),("pages","p"))):
            return
        fields = dict(volume=m["v"],pages=m["p"])
        if m["i"]:
            fields["issue"] = m["i"]
        if "," in title and old == letters(title.split(",")[0]) and len(letters(title.split(",",1)[1])) >= 6:
            rule = RULES[0]
        elif any(old==letters(t) for t in re.findall(r"[「“‘『]([^」”’』]+)[」”’』]",title)):
            rule = RULES[1]
        else:
            return
    elif (m:=_QUOTED.match(rest)) and m[1].count("“")==m[1].count("”") and rest.count("『")==1:
        title, source, fields, rule = m[1].removesuffix("."), m[2], {}, RULES[2]
        if not (letters(title).startswith(old) or letters(title).endswith(old)):
            return
    else:
        return
    if (len(letters(title))<=len(old)+3 or not letters(source)
            or re.search(r"\.\s+[A-Z][a-z]+,\s+[A-Z]\.",title)
            or any(title.count(a)!=title.count(b) for a,b in ("()","[]","“”","「」","『』"))
            or row.get("source") and letters(source) not in letters(row["source"])):
        return
    fields["title"] = title.strip()
    if rule != RULES[2] or not row.get("source"):
        fields["source"] = source
    elif "『" in row["source"] and letters(row["source"].split("『")[0]):
        fields["source"] = "『"+row["source"].split("『",1)[1]
    return rule, fields


def choose(rows, pdf, disabled=()):
    pages = {}
    output, log = deepcopy(rows), []
    for i,r in enumerate(rows):
        result = propose(r)
        if not result or result[0] in disabled:
            continue
        rule, fields = result
        page = r["page"]
        if page not in pages:
            pg = pdf[page-1]
            pages[page] = [letters(pg.get_text(sort=v)) for v in (False,True)]
        raw = letters(r["raw"])
        seen = any(stream.count(raw)==1 for stream in pages[page])
        rec = dict(index=i,page=page,uid=r["uid"],rule=rule,raw=r["raw"],
                   raw_sha256=hashlib.sha256(r["raw"].encode()).hexdigest(),
                   before={k:r.get(k) for k in fields},after=fields,selected="B" if seen else "A")
        log.append(rec)
        if seen:
            output[i].update(fields,printed_structure=dict(version=VERSION,rule=rule,page=page,
                             fields=sorted(fields),source="complete_pdf_entry",uid=r["uid"]))
    return output,log
