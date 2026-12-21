"""Read physical style runs inside a uniquely located, signed reference."""
import re
from printed.reference_pages import plain,key

def faces(page):
    spans=[]
    for block in page.get_text("dict",flags=0)["blocks"]:
        for line in block.get("lines",[]):
            if line["dir"][0]<.98:continue
            for s in line['spans']:
                text=plain(s['text'])
                if not text:continue
                flag=s['flags']&2 or re.search("italic|oblique|slant",s['font'],re.I)
                spans.append([text,bool(flag),s["font"],[round(x,2)for x in s["bbox"]]])
    return spans
def part(maps,r):
    raw=key(r['raw']);spans=maps
    if not raw or len(raw)<15 or not any(q[1]for q in spans):return
    text=''.join(key(v[0])for v in spans)
    if text.count(raw)!=1:return
    start=text.index(raw);end=start+len(raw)
    pos=0;items=[]
    for t,a,f,bb in spans:
        right=pos+len(key(t))
        if pos<end and right>start:
            if not items or items[-1][0]!=a:items.append([a,t,pos-start,right-start])
            else:items[-1][1]+=' '+t;items[-1][3]=right-start
        pos=right
        if pos>=end:break
    if not any(q[0]for q in items):return
    return items

NAMES=("italic_book_after_credit","italic_book_before_date","italic_title_with_inner_quote",
       "italic_publisher_in_heading","italic_version_after_book","journal_break_in_italic_run")


def _block(s,j,k):
    offsets=[i for i,c in enumerate(s)if c.isalnum()]
    return s[offsets[j]:offsets[k-1]+1]


def _closed(p):
    return not re.search(r"[\ufffd\ue000-\uf8ff]|[^\s]\s*https?://|\b(?:In|ed|pp?)\s*[.:]|\b(?:and|of|for|or|by|with|the|in|a|an)$",p,re.I)


def interpret(row,runs):
    from printed.complete_references import title_ok,_balanced,_imprint
    if (not runs or len(runs) not in (2,3)or runs[0][0]or not runs[1][0]or runs[0][2]!=0
            or len(runs)==3 and runs[2][0] or not row.get('authors_raw')):return
    raw=plain(row["raw"]);old=key(row.get("title"))
    if len(raw)>620 or len(old)<4 or runs[-1][3]!=len(key(raw)):return
    title=plain(runs[1][1]).strip(" *.,")
    head=key(runs[0][1]);t=key(title);a=key(row["authors_raw"])
    suffix=plain(runs[2][1]).strip(" .,") if len(runs)==3 else ""
    if (not t or len(t)<10 or key(raw)!=head+t+key(suffix)or len(a)<4 or not head.startswith(a)
            or head==t or t==old or not _balanced(title) or not _closed(title)):return
    year=key(row.get("year"))
    if not re.fullmatch(r"(?:18|19|20)\d{2}",year):return
    signed=head==a+year
    end_date=head==a and year in key(suffix) and not re.search(r"\d",a)
    # If the emphasized text is a periodical name, require a complete printed locator
    # and an original heading that was the periodical or contaminated by its title.
    if not signed and not end_date:
        if (len(runs)==3 and (old in t or t in old or old.startswith(t[:-2]))
            and (article:=re.fullmatch(r"(.{2,150}?\(\d{4}\)[.]\s*)(.{12,310})",plain(runs[0][1])))
            and key(article[1])==a+year and article[2].endswith((".","?","!"))):
            joined=plain(runs[1][1])+plain(runs[2][1])
            serial=_imprint(joined)
            if not serial:return
            name=serial[0].strip(" .,*")
            place=serial[1]
            if (not place.get("volume")or not place.get("pages") or len(key(name))<9 or
                not all(not row.get(z)or key(row[z])==key(place.get(z)) for z in ("volume","issue","pages"))
                or not re.fullmatch(r"[A-Za-zÀ-ž][A-Za-zÀ-ž&\-: ,'.]{6,100}",name)
                or re.search(r"(?i)\b(and|of|or|in|for|on)$",name)
                or not (old in key(name)or key(name) in old)):return
            new=article[2].rstrip(".")
            if not title_ok(new)or not _balanced(new)or not _closed(new)or not key(new)in key(raw):return
            if not (old in key(name)or old.startswith(key(new))):return
            return NAMES[5],dict(title=new,source=name,**place)
        return
    if (not title_ok(title)or row.get('pages')or row.get('issue')or
            row.get("container_title")or row.get("publisher")or row.get('editor')):return
    normalized=key(raw)
    if normalized.count(t)!=1 or len([c for c in raw if c.isalnum()])!=len(normalized):return
    # The PDF owns both boundaries. Reuse spaces and symbols of the stored text only
    # when every normalized character, in order, agrees with this font run.
    aligned=_block(raw,len(head),len(head)+len(t))
    prefix=title[:len(title)-len(title.lstrip('“‘"('))]
    ending=title[len(title.rstrip('?!")”’]')):]
    if key(aligned)==t and _balanced(prefix+aligned+ending):
        candidate=prefix+aligned+ending
        if not re.search(r"[*]|[\u0000-\u0008]",candidate):title=candidate
    if not _closed(title) or not _balanced(title) or len(t)>240:return
    if not suffix:
        if (not signed or old not in t or len(t)<len(old)+8 or
            (not re.search(r'"[^"]+"|“[^”]+”',title)and not re.search(r",.+,\s*(?:and|or)\b",title,re.I))
            or row.get("source")and key(row['source'])not in t):return
        return NAMES[2],dict(title=title)
    if not (old in t or t in old):return
    # A compositor may carry the city into the slanted run, leaving only
    # ", country: publisher" or ": publisher" upright. Leave the heading alone.
    if suffix.startswith(':') or (
        plain(runs[-1][1]).lstrip().startswith(',') and
        re.match(r"^[A-ZÀ-Ž][A-Za-zÀ-ž .-]{0,32}:",suffix)):return
    src=re.split(r"(?i)https?://|www[.]|doi[: ]",suffix)[0].strip(" .,")
    if (not 3<=len(src)<148 or not _balanced(src)or re.search(r"(?i)\b(?:in |ed\. by|eds?[, ]|retrieved)\b|\d+\s*[-–]\s*\d+",src)):return
    fix=(":"in src or re.search(r"(?i)\b(?:Press|Publishers?|Publishing Company|Books|Verlag|Associates|University|Institute|Department|Society|Paperback|Foundation|Association)\b",src))
    if old in t:
        if (len(t)<len(old)+4 or not re.search(r"[,;:]",title)or
            re.search(r"(?i)\b(?:ed|edition|editions|vol|part)\.?\)?$",title)
            or not(t.startswith(old)or t.endswith(old))):return
        if end_date:
            if not re.fullmatch(r"[A-ZÀ-Ž][^()]{1,74}[: ,]+[^()]{3,80}(?:18|19|20)\d{2}(?:\((?:18|19|20)\d{2}\))?",src):return
            return NAMES[1],dict(title=title,source=src)
        if not fix:return
        return NAMES[0],dict(title=title,source=src)
    # Discarding words from a title is only possible when the whole removed interval is
    # independently typeset publisher or edition information and will remain under source.
    if (not signed or not old.startswith(t)or len(old)<len(t)+4 or len(t)<14 or not fix
            or key(row.get('source')) or not (t+key(suffix)).startswith(old) or
            re.search(r"(?i)\b(?:(?:ed|vol|chapter)\.)|[;:]\s*$",title)):return
    if "(" in src and re.match(r"^\(\d{1,2}(?:nd|rd|th|st)? .*?ed\.\)",src,re.I):
        return NAMES[4],dict(title=title,source=src)
    if (not re.match(r"^[A-ZÀ-Ž]",src) or
        re.search(r"(?:[,;]\s*(?:19|20)\d{2}|\bIn\s| \d{1,5}\b|[\[\]])",src)):return
    return NAMES[3],dict(title=title,source=src)


def read_italic(flow,row):
    if not row.get('year')or not row.get("title")or not row.get("authors_raw"):return
    n=row['page']
    if not hasattr(flow,"style")or n<1 or n>flow.count:return
    runs=part(flow.style(n),row)
    parsed=interpret(row,runs)
    if not parsed:return
    rule,change=parsed;raw=plain(row['raw'])
    proof=flow.witness(n,raw)
    if not proof or not proof.get('rows')or proof['left']>3 or proof['right']>2:return
    if (not proof['ocr']or len(flow.ocr(n,key(change['title'])))<2 or
        not any(row["uid"]in ids for ids in proof["ocr"].values())):return
    if change.get("source")and not flow.ocr(n,key(change["source"])):return
    if change.get("source")and key(row.get("container_title")) and key(row["container_title"])==key(row.get("source")):
        change["container_title"]=change["source"]
    proof.update(printed_title=change["title"],style_runs=runs,attestation="type_change_after_author_or_before_locator")
    return rule,change,proof

