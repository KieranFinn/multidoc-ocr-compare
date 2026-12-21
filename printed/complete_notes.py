"""Signed credits away from the first title. Keep source text in its printed language."""
from copy import deepcopy
import re

from printed.print_choice import Offer, ScannedCredit, field_text, key, letters, ordered
from printed.complete_orgs import _CJK,_INST,_KPOST,_units,_ko_line,good

VERSION="complete_notes_v1"
RULES=("article_credit_pair","scanned_credit_pair",
       "numbered_contributors","plain_watermark_note","assignment_and_employer",
       "department_and_second_post","role_linked_addresses","profile_after_subtitle",
       "english_second_page_credits","slash_appointments")


def _inside(meta,art,rows,prior):
    people=meta.get("authors") or []
    names=letters("".join(p["name"]for p in people))
    if len(people)!=2 or not 1==len(prior) or not prior[0].endswith("학회") or len(rows)>12:
        return
    if not any(key(prior[0])in key(u.get("main_text"))for u in art.units(1)):
        return
    for n in range(2,min(4,art.count)+1):
        us=art.units(n)
        if not any(letters(u.get("main_text"))==names for u in us[:6]):
            continue
        inside=art.lines(n)
        if inside:
            slots=[]
            for v in inside:
                m=re.fullmatch(r"(\*{1,2})\s*(.+?)(제[1일]?저자|교신저자)",v.text)
                if not m or v.baseline<art.pdf[n-1].rect.height*.6:
                    continue
                s=re.sub(r"(?:학석사연계과정|석사과정|박사과정|경사|(?:조|부)?교수)$","",m[2])
                if not good(s) or not _CJK.search(s):
                    return
                slots.append((m[1],m[3],s,v))
            if (len(slots)!=2 or slots[0][0]!="*" or slots[1][0]!="**"
                    or not slots[0][1].startswith("제") or slots[1][1]!="교신저자"):
                continue
            vals=ordered(t[2]for t in slots)
            yield Offer(RULES[0],{"affiliations":vals},[(n,[x[3]for x in slots])],
                        [(n,s)for s in vals],"imprint_instead_of_inside_author_notes",dict(markers=[x[:3]for x in slots]))
            return
        if not art.page_size:
            continue
        for u in us:
            if u.get("type")!="Footnote":
                continue
            match=re.fullmatch(r"\*\s*([^()\n]+)\(제1저자\)\s+\*\*\s*([^()\n]+)\(교신저자\)\**",u["main_text"])
            if not match:
                continue
            vals=ordered(re.sub(r"\s+(?:학석사연계과정|석사과정|박사과정|(?:조|부)?교수)$","",x)
                         for x in match.groups())
            if not all(good(s) and _CJK.search(s) for s in vals):
                continue
            page=art.pdf[n-1]
            box=tuple(round(x*scale/total,2)for x,scale,total in
                      zip(u["box"],[page.rect.width,page.rect.height]*2,list(art.page_size(n))*2))
            row=ScannedCredit(u["uid"],u["main_text"],box)
            yield Offer(RULES[1],{"affiliations":vals},[(n,[row])],[(n,s)for s in vals],
                        "scanned_affiliation_after_cover",dict(uid=u["uid"],byline=names,
                        image_size=art.page_size(n),ocr_box=u["box"]))
            return


def _pair(meta,art,rows,prior):
    if len(meta.get("authors",[]))!=2:
        return
    notes=[v for v in rows if re.fullmatch(r"\*{1,2}\s*[^*]+",v.text)]
    if len(notes)!=2:
        return
    s=[v.text.lstrip("* ")for v in notes]
    if any("www."in x for x in prior) and all(_CJK.search(x)and good(x)for x in s):
        if all(any(key(t)in key(p)for p in prior)for t in s):
            yield Offer(RULES[3],{"affiliations":ordered(s)},[(1,notes)],[(1,t)for t in s],
                        "watermark_in_institution",dict(printed=s))
        return
    if (re.match(r"제1?저자\s+",s[0]) and s[1].startswith("교신저자") and
            any("기록연구사"in x for x in s)):
        t=re.sub(r"^제1?저자\s+","",s[0])
        p=re.sub(r"^교신저자\s+","",s[1])
        vals=_ko_line(t)+_ko_line(p.replace("기록연구사","기록연구사,"))
        if (len(vals)==3 and all(_CJK.search(x) for x in vals)
                and all(any(key(v) in key(x)for x in vals) for v in prior)):
            yield Offer(RULES[2],{"affiliations":ordered(vals)},[(1,notes)],[(1,t)for t in vals],
                        "two_employers_in_contact_line",dict(roles=2))
        return
    if (any("교신저자"in p for p in prior)and s[0].endswith("(주저자)")and s[1].endswith("(교신저자)")):
        vals=[re.sub(r"\s+(?:교수요원|(?:조|부)?교수|(?:석사|박사)과정)\((?:주|교신)저자\)$","",t)for t in s]
        if all(_CJK.search(x)and good(x) and any(key(x)in key(p)for p in prior) for x in vals):
            yield Offer(RULES[6],{"affiliations":ordered(vals)},[(1,notes)],[(1,x)for x in vals],
                        "appointment_and_author_role_in_address",dict(roles=["주저자","교신저자"]))


def _joined(meta,art,rows,prior):
    if len(meta.get("authors",[]))!=1:
        return
    for i,r in enumerate(rows):
        s=r.text.lstrip("* ").strip()
        if not r.text.startswith("*") or r.baseline<art.pdf[0].rect.height*.5:
            continue
        if (i+1<len(rows) and re.search(r"(?:박사|석사)과정\s*수료,\s*",s)
                and abs(rows[i+1].size-r.size)<.6 and rows[i+1].baseline-r.baseline<2*r.size):
            note=s+rows[i+1].text
            m=re.fullmatch(r"(.+?)\s+(?:박사|석사)과정\s*수료,\s*(.+?)\s+(?:전문\s*)?(?:연구원|리서처|연구사)\.?",note)
            if (m and len(prior)==1 and key(prior[0])in key(m[1]) and
                    all(good(t) and _CJK.search(t)for t in m.groups())):
                yield Offer(RULES[4],{"affiliations":list(m.groups())},[(1,[r,rows[i+1]])],
                            [(1,t)for t in m.groups()],"next_appointment_across_line_break",dict(signed=note))
                return
        if (any(re.match(r"^I+\.\s+",p) for p in prior) and re.search(r"센터장,\s*법학박사,",s)):
            vals=_ko_line(s)
            if len(vals)==2 and all(any(key(t)in key(p)for p in prior)for t in vals):
                yield Offer(RULES[5],{"affiliations":vals},[(1,[r])],[(1,t)for t in vals],
                            "contents_instead_of_footer_credits",dict(signed=s))
                return
        if "/" in s and len(prior)==1 and key(prior[0])==key(s) and s.endswith("박사"):
            vals=[re.sub(r"\s+"+_KPOST.pattern+"$","",v.strip())for v in s.split("/")[:-1]]
            if (len(vals)>=2 and all(good(t) and _CJK.search(t)for t in vals)
                    and all(key(a)!=key(b)for a,b in zip(vals,s.split("/")))):
                yield Offer(RULES[9],{"affiliations":vals},[(1,[r])],[(1,t)for t in vals],
                            "multiple_units_between_appointments",dict(signed=s))


def _subheading(meta,art,rows,prior):
    people=meta.get("authors",[])
    if len(people)!=2 or not all(x.get("name")for x in people):
        return
    a,b=people
    title=key(field_text(meta,"title_en"))
    if not title.endswith(key(a['name']))or len(letters(a['name']))<8 or a.get("roman") or a.get("role"):
        return
    for i in range(2,min(len(rows)-3,15)):
        r=rows[i];org=rows[i+1]
        if (key(r.text)!=key(b["name"]) or not key(rows[i-1].text).endswith(key(a["name"]))
                or key(rows[i-1].text)not in title or rows[i-1].size<=r.size or r.size<=org.size
                or not _INST.search(org.text)or "@" not in rows[i+2].text or key(rows[i+3].text)!="abstract"):
            continue
        group=[(1,rows[i-1:i+4])]
        anchors=[(1,r.text),(1,rows[i-1].text)]
        real=[deepcopy(b)]
        # Read the signed parallel block in the same transaction as separating the
        # subtitle. Otherwise a second visit would encounter a different roster.
        from printed.complete_signatures import _HEADING, _named, _ROMAN
        if art.count>=4 and not b.get("roman") and _ROMAN.fullmatch(b["name"]):
            closing=art.lines(art.count)
            pairs=[]
            for j,x in enumerate(closing[1:10],1):
                if j+2>=len(closing):
                    break
                unit=closing[j+1]
                if (not re.fullmatch("[가-힣]{2,5}",x.text) or key(closing[j+2].text) not in _HEADING
                        or closing[j-1].size<1.18*x.size or not re.search("[가-힣]{2}",closing[j-1].text)
                        or not re.fullmatch("[가-힣 ]{3,23}(대학교|대학|학교|연구소)",unit.text)
                        or abs(x.box[2]-unit.box[2])>x.size*.5 or unit.size>=.95*x.size
                        or not .75*x.size<unit.baseline-x.baseline<2*x.size
                        or len(art.occurrence(art.count,x.text+unit.text))<2):
                    continue
                pairs.append((j,x,unit))
            if len(pairs)==1:
                j,x,unit=pairs[0]
                real=_named(real,[x.text],art.count,RULES[7])
                group.append((art.count,closing[j-1:j+3]))
                anchors.append((art.count,x.text+unit.text))
        yield Offer(RULES[7],{"authors":real},group,anchors,
                    "英文副题末尾误作署名，复核首页和文末署名区",
                    dict(previous_title=rows[i-1].text,native=real[0].get("native_source")))
        return


def _en_notes(meta,art,rows,prior):
    if art.count<2 or len(prior)!=1 or not _INST.search(prior[0]) or len(meta.get("authors",[]))<2:
        return
    if not any("**" in r.text for r in rows[:17]):
        return
    rr=art.lines(2)
    bands=[];vals=[];positions=[]
    for i,r in enumerate(rr):
        m=re.match(r"(?i)^\*+\s*(First|Second|Third|Corresponding) Author,\s*(?:Professor\s+)?(.+)",r.text)
        if not m or r.baseline<art.pdf[1].rect.height*.51:
            continue
        band=[r]
        if "@" not in r.text and i+1<len(rr) and abs(r.size-rr[i+1].size)<.4:
            band.append(rr[i+1])
        s=" ".join([m[2]]+[t.text for t in band[1:]])
        if "@" not in s:
            return
        unit=re.split(r"\.\s+[-\w.+]+@",s)[0]
        if not good(unit)or not (_INST.search(unit)or re.search(r"Project(?: Group)?$",unit)):
            return
        vals.append(unit);bands.extend(band);positions.append(m[1].lower())
    if (len(vals)!=len(meta["authors"])or positions[0]!="first"or positions[-1]!="corresponding"
            or not any(key(prior[0]) in key(v)for v in vals)):
        return
    yield Offer(RULES[8],{"affiliations":ordered(vals)},[(2,bands)],[(2,v)for v in vals],
                "credit_list_on_following_page",dict(positions=positions))


def proposals(meta,art):
    prior=_units(meta)
    if not art.count or meta.get("abstain") or not meta.get("authors"):
        return
    rows=art.lines(1)
    yield from _subheading(meta,art,rows,prior)
    if prior:
        for method in (_inside,_pair,_joined,_en_notes):
            yield from method(meta,art,rows,prior)

