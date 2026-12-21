"""Independent readings of broken glyphs, closing bylines and signed affiliation panels."""
from copy import deepcopy
import re

from printed.print_choice import Offer, key, field_text, letters
from printed.complete_text import _scalar, _updated, _overlap
from printed.complete_runs import _letter, _locate
from printed.complete_signatures import _ROMAN, _english_lines, _HEADING, _named, _KUNIT


VERSION = "complete_endings_v1"
RULES = ("year_range_and_line_end", "collapsed_hangul_pair", 
         "aligned_mixed_byline", "signed_unit_with_continued_post")


def _printed_quote(meta,art,f,a,area):
    # A closing quotation glyph interpreted as a math subscript can mask a separate
    # right-margin omission. Validate the complete range, both lines and the other gap.
    if a.count("「")!=1 or "」" in a:
        return
    matches=list(re.finditer(r"\((\d{4})-\s*(\d\s*\d\s*\d\s*\d)\s*\)\s*_\s*"
                             r"\{\s*\\[a-zA-Z]+\s*\}\s*(?=[a-z])",a))
    if len(matches)!=1 or matches[0].start()<=a.index("「"):
        return
    m=matches[0]
    end="".join(m[2].split())
    if not 0<=int(end)-int(m[1])<=30:
        return
    p=area["page"]
    rows=art.lines(p)
    spots=[i for i,t in enumerate(rows[1:],1)
           if t.text.startswith(end+")」 ") and rows[i-1].text.endswith("("+m[1]+"-")]
    if len(spots)!=1:
        return
    i=spots[0]
    u,v=rows[i-1:i+1]
    if ("「" not in u.text or abs(u.size-v.size)>.4 or u.font!=v.font
            or not .6*u.size<v.baseline-u.baseline<2.3*u.size):
        return
    printed="("+m[1]+"-"+end+")」"
    seen={r["ch"] for unit in art.units(p)for r in unit.get("readings") or []
          if r.get("ch") and printed in "".join((r.get("text")or"").split())}
    if len(seen)<2:
        return
    cleaned=a[:m.start()]+printed+" "+a[m.end():]
    edits=list(_letter(meta,art,f,cleaned,area))
    if len(edits)!=1 or edits[0].rule!="right_margin_letter":
        return
    extra=edits[0]
    result=extra.changes[f]["value"]
    if key(result)!=key(area["value"]) or result.count("」")!=1:
        return
    yield Offer(RULES[0],_updated(meta,f,RULES[0],result),
                [(p,[u,v])]+extra.bands,[(p,u.text),(p,v.text)]+extra.anchors,
                "年段闭引号误识为公式，同时漏读行末字母",
                dict(quote=printed,damaged=m[0],channels=sorted(seen),other=extra.proof))


def _syllable(meta,art,f,a,area):
    b=area["value"]
    if len(a)<160 or len(key(b))!=len(key(a))+1:
        return
    x,ax=_scalar(a)
    y,ay=_scalar(b)
    i=_overlap(x,y)
    if (i<18 or i+20>len(x) or x[i+1:]!=y[i+2:] or ax[i+1]!=ax[i]+1
            or ay[i+1]!=ay[i]+1 or not re.fullmatch("[가-힣]{3}",x[i]+y[i:i+2])
            or x[i] in y[i:i+2]):
        return
    n=area["page"]
    spot=_locate(art,area.get("pages")or[n],y,i,2)
    if not spot:
        return
    p,j,line,k=spot
    right=k+len(key(line.text))
    left=i-k
    if left<10 or right-i<5 or not art.occurrence(p,line.text):
        return
    focus=y[i:min(i+14,right)]
    if len(art.occurrence(p,focus))<2 or key(line.text).count(focus)!=1:
        return
    value=a[:ax[i]]+b[ay[i]:ay[i+1]+1]+a[ax[i]+1:]
    if key(value)!=y:
        return
    yield Offer(RULES[1],_updated(meta,f,RULES[1],value),[(p,[line])],
                [(p,focus),(p,line.text)],"同一摘要行内两个音节被 OCR 压成一个字",
                dict(offset=ax[i],before=x[i],printed=y[i:i+2],context=focus,line=j))


def _letters(meta,art):
    for f in ("abstract","abstract_en"):
        a=field_text(meta,f)
        if not isinstance(meta.get(f),dict) or len(a)<160:
            continue
        for lang in ("abstract","abstract_en"):
            for area in art.regions.get(lang,[]):
                if (not area.get("value") or not (area.get("heading") or area.get("endpoint"))
                        or (meta[f].get("page")or 1)!=area.get("page")):
                    continue
                yield from _printed_quote(meta,art,f,a,area)
                yield from _syllable(meta,art,f,a,area)


def _parallel(meta,art):
    people=meta.get("authors") or []
    if (art.count<4 or not 2<=len(people)<=8 or any(v.get("native_source") for v in people)
            or not all(_ROMAN.fullmatch(t.get("name","")) and
                       (not t.get("roman") or key(t["name"])==key(t["roman"])) for t in people)):
        return
    first=art.lines(1)
    idx=_english_lines(people,first)
    if not idx:
        return
    for p in range(art.count,max(2,art.count-2),-1):
        rows=art.lines(p)
        for i,x in enumerate(rows[:10]):
            if i<1 or i+2>=len(rows) or rows[i-1].size<1.18*x.size:
                continue
            if not re.search("[가-힣]{2,}",rows[i-1].text) or len(key(rows[i-1].text))<5:
                continue
            if (not any(key(t.text) in _HEADING|{"요약"} for t in rows[:i-1])
                    or i+len(people)>=len(rows) or len(idx)!=len(people)
                    or len(rows[i+len(people)].text)<25):
                continue
            group=rows[i:i+len(people)]
            names=[]
            arms=[]
            same=0
            for a,t,j in zip(people,group,idx):
                part=re.fullmatch(r"([^()*]+?)(\*{0,3})\s*\(([^()]+),\s*([^(),]+)\)",t.text)
                if (not part or abs(t.size-x.size)>.75 or abs(x.box[0]-t.box[0])>x.size*.4
                        or part[2]!="*"*first[j].text.count("*")
                        or len(art.occurrence(p,t.text))<2):
                    break
                name=part[1].strip()
                if re.fullmatch("[가-힣]{2,5}",name) and _KUNIT.search(part[3]):
                    names.append(name)
                    arms.append((p,name))
                elif (_ROMAN.fullmatch(name) and sorted(name.lower().split())==
                      sorted(a["name"].lower().replace(","," ").split())
                      and key(part[3])==key(a.get("affiliation")or"")):
                    names.append(a["name"])
                    arms.append((p,t.text))
                    same+=1
                else:
                    break
            if 0<same<len(people) and len(names)==len(people):
                out=deepcopy(people)
                for j,v in enumerate(names):
                    if v!=people[j]["name"]:
                        out[j]=_named([people[j]],[v],p,RULES[2])[0]
                yield Offer(RULES[2],{"authors":out},[(1,[first[j] for j in idx]),(p,rows[i-1:i+len(people)])],
                            [(1,r["name"])for r in people]+arms,
                            "双语摘要署名纵列混排，保留仅印拉丁字母的署名及所有原文别名",
                            dict(parallel=names,primary=idx,other_page=p))
                return


def _signed_unit(meta,art):
    a=meta.get("authors") or []
    units=meta.get("affiliations") or []
    if (len(a)!=1 or len(units)!=1 or not isinstance(units[0],str) or art.count<3
            or not re.fullmatch("[가-힣]{2,5}",a[0].get("name",""))
            or not units[0].endswith("대학교") or a[0].get("affiliation")!=units[0]):
        return
    p=art.count
    rows=art.lines(p)
    for i,h in enumerate(rows[:-2]):
        if key(h.text) not in ("저자의소속과직위","저자소속및직위","저자의소속및직위"):
            continue
        v,c=rows[i+1:i+3]
        m=re.fullmatch(re.escape(a[0]["name"])+r"\s*[:：]\s*("+re.escape(units[0])+
                       r"\s+[가-힣]{2,16}(?:연구소|센터|학과|학부))\s+(?:학술|전임|객원)?연구",v.text)
        if (not m or not re.fullmatch(r"교수\s*,\s*(?:단독저자|주저자|단독)",c.text)
                or not 0<c.box[0]-v.box[0]<v.size*8 or abs(c.size-v.size)>.5
                or not .8*v.size<c.baseline-v.baseline<2*v.size
                or len(art.occurrence(p,v.text))<2):
            continue
        authors=deepcopy(a)
        authors[0]["affiliation"]=m[1]
        yield Offer(RULES[3],dict(authors=authors,affiliations=[m[1]]),[(p,[h,v,c])],
                    [(p,v.text),(p,c.text)],"篇末独著者所属和职务明确列出下属机构，职务跨行",
                    dict(parent=units[0],unit=m[1],end=c.text))
        return


def proposals(meta,art):
    if meta.get("abstain") or not art.count:
        return
    yield from _letters(meta,art)
    yield from _parallel(meta,art)
    yield from _signed_unit(meta,art)

