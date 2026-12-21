"""Footer series, first-page imprints and repeating running heads."""
import re

from printed.print_choice import Offer, field_text, key, normalize

VERSION = "complete_folios_v1"
RULES = ("imprint_and_folios", "terminal_numbered_header",
         "folio_after_front_matter", "section_above_journal")

IMPRINT = re.compile(r"([A-Z][A-Za-z .&-]+?)\s+((?:19|20)\d{2})"
                     r"(?:\s+[A-Za-z]{3,12})?;\s*(\d+)\((\d+)\)\s*:\s*(\d+)[-–](\d+)\.?$")


def _stamp(old, value, rule, page, uid):
    return dict(value=value, uid=uid, page=page, confidence=dict(level="low", source=VERSION),
                evidence=dict(rule=rule, source=VERSION, page=page, uid=uid,
                              prior_source=(old.get("confidence") or {}).get("source")))


def _number(art, n, value, bottom=True):
    text = str(value)
    label = re.compile(r"(?<!\d)"+text+r"(?!\d)")
    h = art.pdf[n-1].rect.height
    for row in art.lines(n):
        if (row.baseline < .82*h if bottom else row.baseline > .21*h):
            continue
        part = normalize(row.text)
        if not (part == text or part.startswith(text+" ") or part.endswith(" "+text)):
            continue
        if not label.search(art.reread(n, row)):
            continue
        for u in art.units(n):
            if u["type"] not in ("Page-number", "Page-footer" if bottom else "Page-header"):
                continue
            block = u.get("main_text") or ""
            if (label.search(block) and (key(block) == text or key(row.text) == key(block)
                                          or u["type"] == "Page-number")):
                return row, dict(page=n, number=value, uid=u["uid"], text=block)
    return None, None


def _spread(art, start, indices, bottom):
    bands, proof = [], []
    for n in indices:
        line, detail = _number(art, n, start+n-1, bottom)
        if not line:
            return [], []
        bands.append((n,[line]))
        proof.append(detail)
    return bands, proof


def _head(meta, art, row, match):
    name, year, vol, issue, first, last = match.groups()
    journal = field_text(meta,"journal")
    for label in art.lines(1)[:5]:
        text = normalize(label.text)
        if (label.baseline >= row.baseline or row.baseline-label.baseline > 2.6*row.size
                or label.size < 1.3*row.size or not re.fullmatch("[A-Z][A-Za-z ]+", text)
                or key(journal) != key(text+name) or not field_text(meta,"journal_en")
                or not re.fullmatch(r"(?i)correspondence|editorial|original article|review article|letter",text)):
            continue
        token = next((u["uid"] for u in art.units(1) if u["type"]=="Page-header"
                      and key(row.text) in key(u["main_text"])), None)
        if token:
            yield Offer(RULES[3], {"journal":_stamp(meta["journal"], name, RULES[3], 1, token)},
                        [(1,[label,row])], [(1,name),(1,text)],
                        "栏目标签字号较大，误并入下行刊头",
                        dict(section=text, imprint=row.text, unit=token))
    pages = str(field_text(meta,"pages"))
    p, q = int(first), int(last)
    stage = (meta.get("pages",{}).get("confidence") or {}).get("source")
    if (not pages or stage!="regex" or q-p+1!=art.count or art.count<3 or pages==first+"-"+last
            or str(field_text(meta,"volume"))!=vol or str(field_text(meta,"issue"))!=issue
            or str(field_text(meta,"year"))!=year):
        return
    uid = next((u["uid"] for u in art.units(1) if u["type"]=="Page-header"
                and key(row.text) in key(u["main_text"])), None)
    if not uid:
        return
    bands, proof = _spread(art, p, range(1,art.count+1), True)
    if proof:
        yield Offer(RULES[0], {"pages":_stamp(meta["pages"],first+"-"+last,RULES[0],1,uid)},
                    [(1,[row])]+bands, [(1,row.text)], "文内数字范围覆盖了首页刊头的起讫页",
                    dict(folios=proof,print_line=row.text,imprint_uid=uid))


def proposals(meta, art):
    old = meta.get("pages") or {}
    journal = meta.get("journal") or {}
    if not isinstance(old,dict) or not isinstance(journal,dict) or art.count<2:
        return
    for line in art.lines(1)[:6]:
        if line.baseline<.2*art.pdf[0].rect.height and (imprint:=IMPRINT.fullmatch(normalize(line.text))):
            yield from _head(meta,art,line,imprint)
    pages = str(old.get("value") or "")
    match = re.fullmatch(r"(-?\d+)-(\d+)",pages)
    if not match:
        return
    first, last = map(int, match.groups())
    size = art.count
    if (size>=7 and first>0 and last-first+2==size and
            (old.get("confidence") or {}).get("source")=="layoutx_page_series" and
            len(art.lines(size))==1):
        samples = [1,size-4,size-2,size]
        bands, proof = _spread(art,first,samples,False)
        if not proof:
            return
        faces = [rows[0] for n,rows in bands[1:]]
        labels = [re.sub(r"\s*\d+$","",normalize(row.text)) for row in faces]
        if (len(set(labels))!=1 or len(key(labels[0]))<3 or
                not key(field_text(meta,"title")).startswith(key(labels[0])) or
                any(abs(v.baseline-faces[0].baseline)>1 or abs(v.size-faces[0].size)>.3 for v in faces)):
            return
        updated = _stamp(old, f"{first}-{last+1}", RULES[1], size, proof[-1]["uid"])
        yield Offer(RULES[1], {"pages":updated}, bands, [(n,labels[0]) for n in samples[1:]],
                    "末页只有带题名的连续页眉，原页序检测提前停止", dict(folios=proof))
    title = meta.get("title") or {}
    if first>=0 or last<10 or not isinstance(title,dict):
        return
    begin = size-last+1
    if begin<=1 or begin!=title.get("page") or first!=2-begin:
        return
    lead = []
    for line in art.lines(begin)[:9]:
        if line.size<13 or line.baseline>.49*art.pdf[begin-1].rect.height:
            break
        lead.append(line)
        if key("".join(t.text for t in lead))==key(title.get("value")):
            break
    if not lead or key("".join(t.text for t in lead))!=key(title.get("value")):
        return
    bands, proof = [], []
    for n in range(begin+1,size+1):
        row, detail = _number(art,n,n-begin+1,True)
        if row:
            bands.append((n,[row]))
            proof.append(detail)
    if len(bands)>.8*last and bands[-1][0]==size and bands[0][0]<=begin+5:
        updated = _stamp(old, f"1-{last}", RULES[2], begin, title.get("uid"))
        yield Offer(RULES[2], {"pages":updated}, [(begin,lead)]+bands,
                    [(begin,t.text) for t in lead], "封面页被计入文章，逆推得出负起页",
                    dict(folios=proof, first_article_page=begin, inferred_start=True))
