"""A caption and its complete list must be adjacent to the end of the same printed summary."""

import re
from difflib import SequenceMatcher

from .anchors import local_votes
from .paragraphs import bands, compact
from .regions import JUNK, UNREADABLE, letters, page_view

LABEL = re.compile(
    r"^\s*(?:[※▪■●]\s*)?([【\[|]?)\s*(key[ -]*words?|주제어|주요어|핵심어|키워드|색인어)"
    r"\s*(?:([]】|])\s*[:：]?|[:：])\s*(.+)", re.I
)
END = {"【": "】", "[": "]", "|":"|"}
HEAD=re.compile(r"^(?:keywords?|주제어|주요어|핵심어|키워드|색인어)$",re.I)
MARKUP=re.compile(r"</?(?:table|tbody|thead|tr|th|td)\b[^>]*>",re.I)

def voting_text(s):
    # Separate links attached by OCR to the last member of a group.
    return letters(MARKUP.sub("",re.split(r"\s+(?:https?://|www\.)",s,1,flags=re.I)[0]))

def term_columns(rows):
    """Read across cells only after the two column boundaries agree.

    The left cell may occupy two lines, or sit on the midline between
    the right-hand baselines. Bind all words to one OCR group.
    """
    if len(rows)<3:return
    for count in (4,3):
        if len(rows)<count:continue
        group=rows[:count]
        if count==4:
            caption=[group[0],group[2]]
            body=[group[1],group[3]]
            if [r.key for r in caption]not in (["key","words"],["key","word"]):continue
            if any(abs(a.y-b.y)>a.pt*0.20 for a,b in zip(caption,body)):continue
        elif group[0].key=="key" and group[2].key in ("word","words"):
            caption=[group[0],group[2]]
            body=[group[1]]
            if abs(body[0].y-0.5*(caption[0].y+caption[1].y))>0.25*body[0].pt:continue
        else:
            caption=[group[1]]
            body=[group[0],group[2]]
            if not HEAD.fullmatch(caption[0].key):continue
            if abs(caption[0].y-0.5*(body[0].y+body[1].y))>0.25*caption[0].pt:continue
        size=max(r.pt for r in body)
        pair=body if len(body)==2 else caption
        if not (0.75*size<pair[1].y-pair[0].y<2.1*size and
                abs(pair[1].x-pair[0].x)<size and max(r.end for r in caption)+0.25*size<min(r.x for r in body)
                and all(0.85*size<=r.pt<=1.16*size and r.proof and not r.margin for r in group)
                and all(len(r.proof)>=2 for r in caption)):
            continue
        if not set.intersection(*({v["uid"]for v in r.proof.values()}for r in group)):continue
        listed=compact(" ".join(r.raw for r in body))
        if len(letters(listed))<15 or listed.count(",")+listed.count(";")<2:continue
        return caption,body,listed

def start_value(seq,i):
    first=seq[i]
    near=seq[i:i+3]
    cells=term_columns([r for b in near for r in b.rows])
    if cells:
        label,body,listed=cells
        n=len(label)+len(body)
        for width in range(1,len(near)+1):
            run=near[:width]
            if sum(len(v.rows)for v in run)==n:
                return "".join(r.key for r in label),listed,"",run
    match=LABEL.fullmatch(first.text)
    if match:
        if match[3] and END.get(match[1])!=match[3]:return
        closing=END[match[1]]if match[1] and not match[3]else ""
        return match[2],match[4],closing,[first]
    label=first.rows[0]
    if not HEAD.fullmatch(label.key)or len(label.proof)<2:return
    if len(first.rows)>1 and first.rows[1].x>label.end:
        return label.key,compact(" ".join(t.raw for t in first.rows[1:])).lstrip(":：| "), "", [first]
    if len(first.rows)==1 and i+1<len(seq):
        values=seq[i+1]
        if (values.supported and not values.margin and not values.rows[0].head and
            values.y-first.y<2.5*first.pt and values.pt<1.18*first.pt):
            return label.key,values.text,"",[first,values]

def previous_summary(doc,page,seq,i,summary):
    first=seq[i]
    if i:
        above=seq[i-1]
        if i>=2 and not above.supported and above.pt<0.86*first.pt and re.fullmatch(r"(?:\d{1,2}[)）]\s*){1,5}",above.text):
            above=seq[i-2]
        full=len(above.key)>=6 and summary.endswith(above.key)
        short=len(above.key)<6 and i>=2 and summary.endswith(seq[i-2].key+above.key)and len(seq[i-2].key)>=7 and seq[i-2].supported
        if (full or short)and first.y-above.y<=6*above.pt:return above
    if i>2 or first.y>0.22*page.height or str(page.number-1)not in doc["pages"]:return
    if any(not b.margin and not all(r.margin or r.key.isdecimal()for r in b.rows)for b in seq[:i]):return
    prior=page_view(doc,page.number-1)
    for b in reversed(bands(prior)):
        if b.margin:continue
        if b.supported and len(b.key)>=9 and summary.endswith(b.key):return b
        break


def term_candidates(doc, base, field):
    roman = field.endswith("_en")
    summary = letters((base.get("abstract_en" if roman else "abstract") or {}).get("value"))
    if len(summary) < 60:
        return
    for k, raw in doc["pages"].items():
        if raw["rotation"] or not any(LABEL.match(r["text"])or len(r["text"])<=24 and (
                HEAD.fullmatch(letters(r["text"])) or r["text"].strip().lower()=="key") for r in raw["rows"]):
            continue
        p = page_view(doc, k)
        stream = bands(p)
        for i, first in enumerate(stream):
            head=start_value(stream,i)
            if not head or not first.supported:continue
            caption,value,closing,run=head
            if caption.isascii()!=roman:continue
            above=previous_summary(doc,p,stream,i,summary)
            if not above:continue
            for extra in stream[i + len(run) : i + 5]:
                continued = (closing and not value.endswith(closing)) or value.endswith((",", ";"))
                if not continued:
                    break
                if (
                    not extra.supported
                    or extra.margin
                    or extra.y - run[-1].y > 2.2 * first.pt
                    or abs(extra.pt - run[-1].pt) > 0.10 * run[-1].pt
                ):
                    break
                value += " " + extra.text
                run.append(extra)
            if closing:
                if not value.endswith(closing):
                    continue
                value = value[:-1]
            elif i + len(run) < len(stream):
                after = stream[i + len(run)]
                if not (after.margin or after.rows[0].head or after.y - run[-1].y > 2.15 * first.pt):
                    continue
            if (
                JUNK.search(value)
                or UNREADABLE.search(value)
                or re.search(r"[\[\]【】]", value) or value.count("(")!=value.count(")")
                or value.endswith((",", ";"))
                or len(value) > 360
            ):
                continue
            values = [compact(v) for v in re.split(r"\s*[,;]\s*(?![^()]*\))", value)]
            if not 3 <= len(values) <= 15 or not all(2 <= len(letters(v)) <= 74 for v in values):
                continue
            if len(set(letters(v) for v in values)) != len(values):
                continue
            if roman and any(re.search("[가-힣]", v) for v in values):
                continue
            if not roman and not any(re.search("[가-힣]", v) for v in values):
                continue
            full = letters(caption + value)
            sources={v["uid"]for b in run for row in b.rows for v in row.proof.values()}
            votes = {
                ch: u["uid"] for u in p.blocks.values() if u["uid"]in sources
                for ch, t in u["votes"] if full == voting_text(t)
            }
            members=local_votes(p,[r for b in run for r in b.rows],full,voting_text)
            if len(votes.keys()|members.keys()) < 2:
                continue
            ev = dict(
                page=p.number,
                rows=[r.evidence() for b in run for r in b.rows],
                stop=above.evidence(),
                votes=votes,
                members=members,
                boundary="term_caption",
                caption=caption,
            )
            yield values, ev


def resolve_existing(doc,base,field,old,values,ev):
    a=list(map(letters,old));b=list(map(letters,values))
    if a==b or not all(a):return
    x,y="".join(a),"".join(b)
    if len(a)==len(b)and a[0]==b[0]and SequenceMatcher(None,x,y,autojunk=False).ratio()>=0.88:
        return "printed_terms"
    if field=="keywords":
        other=base.get("keywords_en")or[]
        if all(isinstance(t,str)for t in other) and x==letters("".join(other))and not re.search("[가-힣]",x):
            ev["retained_in"]="keywords_en"
            return "duplicated_language"
        heading=letters((base.get("title")or{}).get("value"))
        if len(old)==1 and len(x)>=8 and heading.startswith("키워드"+x):
            owner=[r for r in page_view(doc,1).lines if r.head>=2 and len(r.proof)>=2
                   and r.key.startswith("키워드")and (r.key in heading or heading in r.key)]
            if len(owner)==1:
                ev["owner"]=owner[0].evidence()
                return "term_inside_heading"
    if len(a)>=2 and a==b[:len(a)]:return "continued_list"
    if x.startswith(y) and a[:2]==b[:2] and len(x)-len(y)>=8:
        extra=x[len(y):]
        page=page_view(doc,ev["page"])
        body=letters((base.get("abstract_en"if field.endswith("_en")else "abstract")or{}).get("value"))
        for i,r in enumerate(page.lines):
            if not (extra.startswith(r.key) or r.key.startswith(extra)):continue
            rows=[]
            for row in page.lines[i:i+3]:
                if (len(row.proof)<2 or any(row.id==z["id"]for z in ev["rows"])
                    or rows and row.y-rows[-1].y>2.6*r.pt):break
                rows.append(row)
                printed="".join(v.key for v in rows)
                if printed.startswith(extra) and (all(z.margin>=2 for z in rows) or printed in body):
                    ev["owner"]=[z.evidence()for z in rows]
                    return "other_region"

def changes(doc, base):
    out = {}
    for key in ("keywords", "keywords_en"):
        old = base.get(key) or []
        if not isinstance(old, list) or any(not isinstance(s, str) for s in old):
            continue
        found = list(term_candidates(doc, base, key))
        if len(found) != 1:
            continue
        values, evidence = found[0]
        reason=resolve_existing(doc,base,key,old,values,evidence)if old else"missing_term_block"
        if not reason:continue
        out[key] = dict(
            before=old,
            after=values,
            evidence=evidence,
            switch="term_block",
            reason=reason,
        )
    return out
