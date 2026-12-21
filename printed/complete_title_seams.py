"""Reconstruct a printed heading's seams without changing a single word."""
import re
from copy import deepcopy

from layoutx import printed_title_bands as tb
from printed.print_choice import Offer, field_text, key, letters, normalize

VERSION="complete_title_seams_v1"
RULES=("closed_title_separators","repeated_subtitle_colon")
_SEAM=re.compile(r"[:：]\s+[:：](?=\s)")


def _byline(rows,meta):
    names=meta.get("authors")or []
    if not names:return
    whole=letters("".join(x.get("name")or ""for x in names))
    if len(whole)<2:return
    small=[t for t in rows if not re.fullmatch(r"\d+[)]",t.text.strip())]
    return bool(small and letters(small[0].text)==whole)


def _boundaries(s,pieces):
    s=normalize(s)
    if key(s)!=key("".join(pieces)):return False
    at=0
    for left in pieces[:-1]:
        at+=len(key(left))
        if not any(len(key(s[:m.start()]))==at for m in re.finditer(" ",s)):return False
    return True


def _read(meta,art,f,old,group):
    rows=group.rows
    if len(rows)<3 or not 1.06*rows[-1].size<=rows[-2].size<=1.48*rows[-1].size:return
    parts=[tb._row_text(r) for r in rows]
    texts=[p[0] for p in parts]
    if not all(len(key(s))>=5 for s in texts) or key(old)!=key("".join(texts)):return
    if any(abs(x.center-rows[0].center)>1.3*x.size for x in rows):return
    uid=meta[f].get("uid")
    if not uid:return
    support=tb.ocr_sources(art.units(1))
    after=group.after
    if _SEAM.search(old):
        # The second block must start with the punctuation and be followed by
        # the separately signed heading in the other language.
        unique=_SEAM.sub(":",old)
        if (f!="title" or texts[-1][:2]!=": " or "".join(texts).count(":")!=1
            or unique!=" ".join(texts[:-1])+texts[-1] or not parts[-2][1]
            or not all(re.search("[가-힣]",v)for v in texts)):return
        alt=field_text(meta,"title_en")
        if (not alt or len(key(alt))<18 or re.search("[가-힣]",alt)
            or not any(key("".join(r.text for r in after[:n]))==key(alt) and _byline(after[n:],meta)
                       for n in range(1,len(after)))):return
        sub=(((meta[f].get("evidence")or{}).get("subtitle")or{}).get("uid"))
        if not sub or sub==uid:return
        readings=[ch for ch,items in support.items()
              if any(i==uid and key(v)==key("".join(texts[:-1]))and not re.search("[:：]",v)for i,v in items)
              and any(i==sub and v.strip().startswith(texts[-1])for i,v in items)]
        rule=RULES[1];reason="原刊副题行自带冒号，拼接器在主标题末尾的上标注号之后又加入一个。保留原刊单冒号"
        result=unique
    else:
        result=" ".join(texts)
        if (old!="".join(texts) or not all(p[-1].isalnum()and p[0].isalnum()
            for p in texts[1:]) or not texts[0][-1].isalnum() or not parts[-1][1]
            or any(abs(t.size-rows[0].size)>.4 for t in rows[:-1])
            or not _byline(after,meta)):return
        readings=[ch for ch,items in support.items() if any(i==uid and
                 _boundaries(v,texts) for i,v in items)]
        rule=RULES[0];reason="字号下降的副题与主标题连写，两处以上换行缺少原有分隔。各断点另有多路空白或换行复证"
    if len(set(readings))<2 or key(result)!=key(old):return
    if not all(len(art.occurrence(1,v))>=2 for v in texts):return
    entry=deepcopy(meta[f])
    entry["value"]=result
    evidence=dict(previous=old,segments=texts,notes=[p[1]for p in parts],channels=readings,
                  lower=[t.record()for t in after],result=result)
    return Offer(rule,{f:entry},[(1,rows)],[(1,t)for t in texts],reason,evidence)


def proposals(meta,art):
    if meta.get("abstain"):return
    for f in ("title","title_en"):
        v=meta.get(f)
        if (not isinstance(v,dict) or v.get("page")!=1 or not v.get("uid")
            or v.get("manual") or v.get("source_review") or
            (v.get("confidence")or{}).get("source")!="layoutx"):continue
        old=field_text(meta,f)
        if not old or len(key(old))<16:continue
        w,h=art.pdf[0].rect.width,art.pdf[0].rect.height
        options=[a for g in tb.groups(art.lines(1),1,w,h) if (a:=_read(meta,art,f,old,g))]
        if len(options)==1:yield options[0]

