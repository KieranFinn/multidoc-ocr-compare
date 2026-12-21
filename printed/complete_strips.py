"""The address separator is a marker change, not every middot on a run."""
from copy import deepcopy
import re

from printed.print_choice import Offer, field_text, key, letters, ordered
from printed.complete_orgs import _units, good
from layoutx.printed_geometry import ocr_sources

VERSION="complete_strips_v1"
RULES=("marked_employer_strip","marked_alias_strip","section_instead_of_employer")
DOT=r"[·∙․⋅]"
POST=(r"겸임교수|조교수|부교수|명예교수|교수|부연구위원|연구위원|전문위원|박사과정|석사과정|"
      r"박사|이사|차장|과장|(?<=연구소)장")
UNIT=r"학부|학과|전공|대학원|주식회사|연구소|센터|연구실|사업단|학원|교육원|대학교|개선처"
LATIN=re.compile(r"([A-Z][a-zA-Z-]{1,24},\s*[A-Z][A-Za-z-]*(?:\s+[A-Z][a-zA-Z-]*){0,2})(\*+)")


def _printed_spacing(art,unit):
    # Only supply spaces from a reading with identical letters and punctuation.
    variants={}
    parts=re.split(r"\s+",unit)
    s="".join(parts)
    for name,readings in ocr_sources(art.units(1)).items():
        for uid,text in readings:
            pattern=r"[ \t]*".join(re.escape(c) if not re.fullmatch(DOT,c) else DOT for c in s)
            if m:=re.search(pattern,text):
                spaced=re.sub(DOT,"·"," ".join(m[0].split()))
                if key(spaced)==key(s) and len(spaced.split())<=12:
                    variants.setdefault(spaced,[]).append(name)
    if variants:
        return max(variants,key=lambda x:(len(variants[x])," "in x))
    return re.sub(DOT,"·",unit)


def _panel(art,rows,i,labels,people):
    end=i+1
    text=""
    while end<min(i+5,len(rows)):
        t=rows[end]
        if not t.text.startswith("*") or not re.search("[가-힣]",t.text):
            break
        if t.size>rows[i].size+.3 or t.baseline-rows[end-1].baseline>3*rows[i].size:
            return
        text+=t.text
        end+=1
    if len(text)>340 or not text.startswith("*"):
        return
    chunks=re.split(r"\s*"+DOT+r"\s*(?=\*)",text)
    order=list(dict.fromkeys(labels))
    if len(chunks)!=len(order) or len(order)<2:
        return
    units={}
    for j,(mark,piece) in enumerate(zip(order,chunks),1):
        m=re.fullmatch(r"(\*+)\s*(.+?(?:"+UNIT+r"))\s*(?:"+POST+r")",piece)
        if not m or m[1]!=mark or len(mark)!=j or not good(m[2]) or not re.fullmatch(
                r"[a-zA-Z가-힣 ·∙․⋅-]{3,77}",m[2]):
            return
        unit=_printed_spacing(art,m[2])
        if len(art.occurrence(1,unit))<2:
            return
        units[mark]=unit
    # A second name strip must follow, with exactly the same assignment of markers.
    for j in range(end,min(len(rows),end+9)):
        parts=[LATIN.fullmatch(v.strip())for v in re.split(DOT,rows[j].text)]
        if (len(parts)!=len(people) or not all(parts) or [m[2]for m in parts]!=labels
                or not any(t.size>rows[i].size*1.06 for t in rows[end:j])):
            continue
        roman=[m[1] for m in parts]
        if any(p.get("roman") and key(p["roman"])!=key(s) for p,s in zip(people,roman)):
            continue
        if any(not art.occurrence(1,s)for s in roman):
            continue
        return units,roman,rows[i:end]+[rows[j]]


def _strips(meta,art,rows,prior,people):
    if not 2<=len(people)<=7 or not all(re.fullmatch("[가-힣]{2,5}",p["name"])for p in people):
        return
    for i,v in enumerate(rows[:14]):
        if not v.text.endswith("*") or v.baseline>art.pdf[0].rect.height*.48:
            continue
        parsed=[re.fullmatch(r"([가-힣]{2,5})(\*+)",s.strip()) for s in re.split(DOT,v.text)]
        if not all(parsed)or [m[1]for m in parsed]!=[p["name"]for p in people]:
            continue
        labels=[m[2]for m in parsed]
        group=_panel(art,rows,i,labels,people)
        if not group:
            continue
        units,roman,rows_used=group
        values=ordered(units.values())
        replacement={};fixed=deepcopy(people)
        for p,mark in zip(fixed,labels):
            old=p.get("affiliation")
            if old and key(old)!=key(units[mark]):
                if not key(old).startswith(key(units[mark])) or not re.search(r"(?:소장|위원|교수|이사)$",old):
                    return
                p["affiliation"]=units[mark]
        if fixed!=people:
            replacement["authors"]=fixed
        if any(not any(key(p) in key(s) or key(s) in key(p) for s in values)
               and not re.search(r"(?i)(\*\*|[:]\s*vol|university|(?:소장|위원|이사)$)",p) for p in prior):
            return
        if {key(x) for x in prior}!={key(x)for x in values}:
            replacement["affiliations"]=values
        evidence=dict(markers=labels,units=units,printed_names=roman)
        anchors=[(1,s)for s in values+roman]
        if replacement:
            yield Offer(RULES[0],replacement,[(1,rows_used)],anchors,
                        "星号分组被错误合并或拆断，院系内部含同形分隔点",evidence)
        # Only attach signatory transliterations to wholly missing slots. No guessing or
        # replacement of existing Latin names. Never associate by a similarity score.
        if not any(p.get("roman")for p in people) and replacement and "authors" not in replacement:
            newer=deepcopy(people)
            for p,s in zip(newer,roman):
                p["roman"]=s
            yield Offer(RULES[1],dict(authors=newer),[(1,rows_used)],anchors,
                        "相同星号分组下原刊另印完整英文姓名",evidence)
        return


def _single(meta,art,rows,prior,people):
    if (len(people)!=1 or len(prior)!=1 or not re.search(r":\s*vol",prior[0],re.I)
            or not re.fullmatch("[가-힣]{2,4}",people[0].get("name",""))):
        return
    for i,t in enumerate(rows[:12]):
        if i<1 or i+3>=len(rows) or key(t.text)!=key(people[0]["name"]):
            continue
        label=rows[i+1]
        m=re.fullmatch(r"([A-Za-z-]{3,27}\s+[가-힣]+(?:처|실|본부|국))\s*(?:과장|차장|실장|본부장)",label.text)
        if not m or not (label.size<=t.size<rows[i-1].size or rows[i-2].size>t.size>=label.size):
            continue
        for j in range(i+3,min(len(rows),i+9)):
            if not re.fullmatch(r"[A-Z][a-zA-Z-]+, [A-Z][-A-Za-z ]+",rows[j].text):
                continue
            if j+1>=len(rows) or key(m[1].split()[0]) not in key(rows[j+1].text):
                continue
            if not any(t.size>label.size and len(letters(t.text))>=8 for t in rows[i+2:j]):
                continue
            unit=_printed_spacing(art,m[1])
            loc=rows[j+1].text
            yield Offer(RULES[2],dict(affiliations=[unit]),[(1,[t,label,rows[j],rows[j+1]])],
                        [(1,unit),(1,loc)],"刊头卷标被用作单位，本语与英文署名下同印机构",
                        dict(position=label.text,parallel=loc))
            return


def proposals(meta,art):
    people=meta.get("authors") or []
    prior=_units(meta)
    if not people or not prior or not art.count or meta.get("abstain"):
        return
    rows=art.lines(1)
    yield from _strips(meta,art,rows,prior,people)
    yield from _single(meta,art,rows,prior,people)
