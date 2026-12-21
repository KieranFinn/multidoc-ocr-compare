"""Re-read a signed department across lines, or finish a partially recorded parallel list."""
import re

from printed import complete_plates
from printed.print_choice import Offer, normalize, key
from layoutx.printed_geometry import ocr_sources

VERSION="complete_institution_rows_v1"
RULES=("single_signed_department","finish_second_numbered_list","detached_terminal_institution_index")

_SIGNED=re.compile(
    r"(\d{1,2})\)\s*(?:(?:Associate|Assistant|Visiting|Full) )?Professor,\s*"
    r"((?:Dept\.|Department|School|College) of [A-Z][A-Za-z &'’/-]+,\s*"
    r"([A-Z][A-Za-z'. -]+ University)),\s*e-?mail\s*:\s*"
    r"([\w.+-]+@[\w.-]+\.[A-Za-z]+)")
_NATIVE=re.compile(r"(\d{1,2})\)\s*([가-힣]{2,12}대학교 [가-힣·]{2,20}(?:학과|학부)) "
                   r"(?:조|부|겸임|방문)?교수\.? e-?mail\s*:\s*([\w.+-]+@[\w.-]+\.[A-Za-z]+)")


def _department(meta,art,people,previous):
    # A single byline, the same university already present, and an independently signed
    # native credit with the same contact. Neither a faculty post nor an e-mail is an org.
    if (len(people)!=1 or len(previous)!=1 or not previous[0].endswith(" University")
            or art.count<3 or not people[0].get("roman")):
        return
    start=art.lines(1)
    end=art.lines(art.count)
    if len(start)<6 or len(end)<4:
        return
    for j in range(max(0,len(start)-10),len(start)-1):
        upper,lower=start[j:j+2]
        if (not re.match(r"^\d+\)",upper.text) or upper.font!=lower.font
                or abs(upper.size-lower.size)>.2
                or not .85*upper.size<=lower.baseline-upper.baseline<=2.3*upper.size
                or not -.3*upper.size<=lower.box[0]-upper.box[0]<=4*upper.size
                or upper.baseline<.62*art.pdf[0].rect.height):
            continue
        m=_SIGNED.fullmatch(normalize(upper.text+" "+lower.text))
        if (not m or m[3]!=normalize(previous[0]) or " University" in upper.text
                or len(art.occurrence(1,m[2]))<2):
            continue
        name=people[0]["roman"]
        rows=[start[i]for i in range(1,min(j-1,20))
              if normalize(start[i].text)==normalize(name)+m[1]+")"
              and key(start[i+1].text)=="abstract" and start[i].size>upper.size]
        last=[(r,t)for r in end[-9:] if (t:=_NATIVE.fullmatch(normalize(r.text)))
              and t[1]==m[1] and m[4]==t[3] and len(art.occurrence(art.count,t[2]))>=2]
        if len(rows)!=1 or len(last)!=1:
            continue
        actual,parallel=last[0]
        yield Offer(RULES[0],dict(affiliations=[m[2]]),
                    [(1,rows+[upper,lower]),(art.count,[actual])],
                    [(1,name),(1,m[2]),(art.count,parallel[2])],
                    "编号职务与邮箱之间的院系跨两行，原值只有学校，末页本语同号同一联系地址",
                    dict(marker=m[1],same_contact=True,native=parallel[2],university=m[3]))
        return


def _panel(items,count):
    parts=re.split(r"\s*[,·∙⋅]\s*(?=\d)",normalize(items))
    if len(parts)!=count or not all(a.startswith(str(i)) for i,a in enumerate(parts,1)):
        return
    parts=[a[1:].strip() for a in parts]
    if (any(not re.fullmatch(r"[A-Z][a-zA-Z .'’&-]{4,78}",p) or
            not re.search(r"\b(?:University|School|Institute|College)\b",p) or
            re.search(r"\b(?:Abstract|Professor|Author|Student|Teacher)\b",p)for p in parts)
            or len(set(map(key,parts)))!=count):
        return
    return parts


def simple_append(original,revised):
    if not original or len(original)>=len(revised) or revised[:len(original)]!=original:
        return False
    return all(isinstance(t,str)and key(t) for t in revised)and len({key(t)for t in revised})==len(revised)


def _signature(line,people,art):
    full="".join(key(p["roman"])+str(k) for k,p in enumerate(people,1))
    if key(line.text)==full:
        return dict(rule=RULES[1],indexes=full)
    if key(line.text)!=full[:-1] or len(people)>9:
        return
    # A superscript at the outer edge can fall just outside the merged baseline.
    # Require a visible raised span matching the first numeral, not an inferred ordinal.
    marks=[span for block in art.pdf[0].get_text("dict",flags=0)["blocks"]
           for row in block.get("lines",[]) for span in row["spans"]
           if re.fullmatch("[1-9]",span["text"]) and .46<=span["size"]/line.size<=.83
           and .25<=(line.baseline-span["origin"][1])/line.size<=.8
           and line.box[0]<span["bbox"][0]<=line.box[2]+.25*line.size]
    marks.sort(key=lambda x:x["bbox"][0])
    if ([m["text"]for m in marks]!=[str(i)for i in range(1,len(people)+1)]
            or abs(marks[-1]["bbox"][0]-line.box[2])>.2*line.size
            or any(abs(v["origin"][1]-marks[0]["origin"][1])>.12*line.size or
                   v["font"]!=marks[0]["font"]for v in marks)):
        return
    found={ch:uid for ch,readings in ocr_sources(art.units(1)).items()for uid,text in readings
           if full in key(re.sub(r"(?i)</?sup>|\s*\\(?:mathrm|textsuperscript)","",text))}
    if len(found)<2:
        return
    return dict(rule=RULES[2],indexes=full,numbers=[dict(mark=m["text"],box=m["bbox"],
                baseline=m["origin"][1],size=m["size"])for m in marks],ocr=found)


def _parallel(meta,art,people,previous):
    n=len(people)
    if (not 2<=n<=6 or not n<len(previous)<2*n or
            not all(normalize("".join(p.get("markers")or []))==str(i) and p.get("roman")
                    for i,p in enumerate(people,1))):
        return
    lines=art.lines(1)
    for first in complete_plates._native(meta,art,lines,previous):
        a=first.changes["affiliations"]
        if (first.rule!="numbered_native_credits" or not n<len(a)<2*n
                or first.proof["sequence"]!=[str(k)for k in range(1,n+1)]
                or any(not re.search(r"[가-힣]",x)for x in a[:n])):
            continue
        trace=[]
        for i,line in enumerate(lines[1:34],1):
            if i+1>=len(lines) or key(lines[i+1].text)!="abstract":
                continue
            words=_panel(line.text,n)
            if not words:
                continue
            signature=lines[i-1]
            if (signature.baseline<=first.bands[0][1][-1].baseline
                    or not .7*line.size<=line.baseline-signature.baseline<=2.6*line.size
                    or not .85*line.size<=signature.size<=1.45*line.size
                    or not (signed:=_signature(signature,people,art))
                    or len(art.occurrence(1,line.text))<2):
                continue
            present=a[n:]
            if [key(s)for s in present]!=[key(s)for s in words[:len(present)]]:
                continue
            trace.append((line,words,signature,lines[i+1],signed))
        if len(trace)!=1:
            continue
        line,words,signature,label,signed=trace[0]
        revised=a+words[len(a)-n:]
        if not simple_append(a,revised):
            continue
        yield Offer(signed["rule"],dict(affiliations=revised),
                    first.bands+[(1,[signature,line,label])],first.anchors+[(1,x)for x in words]+[(1,signature.text)],
                    ("双语编号单位表均夹在署名与摘要之间，英文列缺后项，逐人核对序号后续接同一行" if signed["rule"]==RULES[1]
                     else "末位署名上标落在行框外，以同行小字号上标、独立识别和双语编号表补回英文单位末项"),
                    dict(prerequisite=dict(field="affiliations",rule=first.rule,value=a),
                         full=words,numbered=first.proof["sequence"],verification=signed))


def proposals(meta,art):
    people=meta.get("authors")
    old=meta.get("affiliations")
    if (not people or not old or not art.count or meta.get("abstain")
            or not all(isinstance(v,str)and v for v in old) or any(p.get("affiliation") for p in people)):
        return
    yield from _department(meta,art,people,old)
    yield from _parallel(meta,art,people,old)

