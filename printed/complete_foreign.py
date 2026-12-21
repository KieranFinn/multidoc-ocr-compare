"""Read the front English abstract again when a legacy fallback owns the wrong block."""
import re
from printed.print_choice import Offer, field_text, letters, key
from layoutx import printed_abstract_flow as flow
from layoutx.printed_geometry import prose_lines

VERSION="complete_foreign_v1"
RULES=("abstract_above_contact","abstract_before_intro_on_next_leaf",
       "english_inset_over_body","opening_summary_over_late_prose","english_turn_above_contact")
_TERM=re.compile(r"(?i)^\W*key\s*words?\b")
_CONTACT=re.compile(r"(?i)\b(?:e[- ]?mail|tel|fax)\b|교신저자|corresponding author")


def _offer(rule,content,bands,anchors,defect,proof):
    box=[min(row.box[0]for _,rows in bands for row in rows),
         min(row.box[1]for _,rows in bands for row in rows),
         max(row.box[2]for _,rows in bands for row in rows),
         max(row.box[3]for _,rows in bands for row in rows)]
    replacement=dict(value=content,page=1,box=None,uid=None,
        confidence=dict(source=rule,level="low"),
        evidence=dict(source=VERSION,rule=rule,page=1,pdf_box=[round(x,2)for x in box],
                      coordinate_space="pdf_crop_pt"))
    return Offer(rule,{"abstract_en":replacement},bands,anchors,defect,proof)


def _next_page(article):
    if article.count<2:return
    printed=prose_lines(article.pdf[1])[:9]
    # Some journals split the label in two narrow cells at the left.
    label=any(_TERM.search(row.text)for row in printed[:4]) or (
        any(re.fullmatch("Key",r.text.strip(),re.I)for r in printed[:3])and
        any(re.match(r"(?i)^words\b",r.text)for r in printed[:5]))
    if not label:return
    return [r.record()for r in printed]


def _source(article,n,s):
    if not n or not 1<=n<=article.count or not s:return
    anchor=letters(s)[:23]
    if len(anchor)<13:return
    t=letters(article.pdf[n-1].get_text())
    if t.count(anchor)!=1 or not article.occurrence(n,anchor):return
    return anchor


def _tagged(article,previous,location,origin,frame):
    section=frame[0][0];body=frame[1]
    if section.page!=1 or len(frame[0])!=1 or len(section.rows)<6:return
    if not body.strip().endswith((".","!","?")) or len(letters(body))<195:return
    if re.search("[가-힣]",body) or letters(body)==letters(previous):return
    heading=letters(section.heading)=="abstract"
    closed=bool(_TERM.match(section.endpoint))
    tail=None
    if origin=="layoutx_tail_english_without_header" and location and location>1 and closed:
        # A second genuine abstract must never be overwritten by the first.
        if (not _source(article,location,previous)or
            re.search(r"(?mi)^\W*(?:abstract|summary|key\s*words?)\b",article.pdf[location-1].get_text())):
            return
        if heading:
            if not re.search(r"(?i)\b(?:fig(?:ure)?\.?|table|eq\.?)\s*\d",previous):return
            rule=RULES[2];why="无头尾页回退误收图表讨论，首页摘要标签与关键词闭合"
        else:
            before=section.before[-3:]
            if (location<article.count-3 or len(before)<2 or not any(
                   p.size>1.09*section.size for p in before) or not any(
                   p.size>=1.24*section.size for p in article.lines(1)
                   if p.baseline<section.rows[0].baseline)):return
            rule=RULES[3];why="无头英文尾页误选教学或正文段，首页署名下有整段导读及关键词"
    elif origin=="layoutx_header" and location==1 and heading and not closed:
        tail=_next_page(article)
        if not tail:return
        if len(previous)<150 and "@"in previous and _CONTACT.search(previous):
            if not _source(article,location,previous):return
            rule=RULES[0];why="旧英文栏仅含通讯单位，首页摘要下接次页关键词"
        elif (key(previous).startswith(key(body)+"iintroduction") and
                any(re.match(r"(?i)^I[.]\s*Introduction\b",r["text"])for r in tail)):
            rule=RULES[1];why="英文摘要绕过次页关键词并接入引言"
        else:return
    else:return
    reread=flow._evidence(((rule,why),frame[0],body),article.units)
    if not reread:return
    content,proof=reread
    if key(content)==key(previous)or any(len(key(r.text))<2 for r in section.rows[:-1]):return
    # The bounding rectangle is proposed by a different reader. Confirm a
    # physical line near either end in OCR, without reusing a sibling field.
    anchors=[]
    for seq in [section.rows[:2],list(reversed(section.rows[-3:]))]:
        choice=None
        for row in seq:
            t=letters(row.text)
            if len(t)<13:continue
            for left in (t[:22],t[-22:]):
                if len(article.occurrence(1,left))>=2 and left in letters(body):
                    choice=(1,left);break
            if choice:break
        if not choice:return
        anchors.append(choice)
    proof.update(previous_page=location,previous_origin=origin,next_leaf=tail)
    return _offer(rule,content,[(1,section.rows)],anchors,why,proof)


def _spilled(article,previous):
    if not re.search(r"(?i)\bReceived\s*:",previous) or not _CONTACT.search(previous):return
    p=article.pdf[0];w=p.rect.width
    lines=prose_lines(p)
    heads=[r for r in lines if r.box[2]<.5*w and re.fullmatch("Abstract",r.text,re.I)]
    keys=[r for r in lines if r.box[0]>.49*w and _TERM.match(r.text)]
    if len(heads)!=1 or len(keys)!=1:return
    start,stop=heads[0],keys[0]
    left=[r for r in lines if r.box[2]<.51*w and r.baseline>start.baseline]
    right=[r for r in lines if r.box[0]>.49*w and
           start.baseline-2.2*start.size<r.baseline<stop.baseline]
    if len(left)<5 or not 2<=len(right)<=15:return
    cut=next((i for i,r in enumerate(left)if re.match(r"(?i)^Received\s*:",r.text)),None)
    if not cut or cut<5:return
    foot=left[cut];left=left[:cut]
    if (not left[0].baseline<start.baseline+3*start.size or
        not left[-1].baseline>right[-1].baseline or not stop.baseline>right[-1].baseline or
        left[-1].text.endswith((".","!","?")) or not right[-1].text.endswith((".","!","?"))):
        return
    text=left+right
    size=left[0].size
    if start.size<=1.1*size or not size:return
    for seq in (left,right):
        if any(not .65*size<q.baseline-r.baseline<2.0*size for r,q in zip(seq,seq[1:])):return
        if any(r.font!=left[0].font or abs(r.size-size)>.3 or abs(r.box[0]-seq[0].box[0])>size
               or re.search("[가-힣]",r.text) for r in seq):return
    # No token in the two-column summary may be synthesized. Preserve the
    # original punctuation and spaces only if the complete prefix is printed.
    head=re.split(r"(?i)\bReceived\s*:",previous,maxsplit=1)[0].strip()
    if len(head)<320 or key(head)!=key("".join(r.text for r in text)):return
    anchors=[(1,r.text)for r in text]
    if any(len(article.occurrence(1,t))<2 for n,t in anchors):return
    return _offer(RULES[4],head,[(1,text)],anchors,
                  "下半页双栏摘要越过右栏关键词，混入收稿日期、通讯及正文",
                  dict(heading=start.record(),endpoint=stop.record(),footnote=foot.record(),
                       turn=len(left),previous_page=1))


def proposals(meta,article):
    if meta.get("abstain"):return
    box=meta.get("abstract_en")
    if not isinstance(box,dict) or not (previous:=field_text(meta,"abstract_en")):return
    source=(box.get("confidence")or{}).get("source")
    location=box.get("page")
    if source not in ("layoutx_header","layoutx_tail_english_without_header"):return
    if source=="layoutx_header" and location==1 and (item:=_spilled(article,previous)):
        yield item
        return
    options=article.regions.get("abstract_en",[])
    if len(options)!=1 or options[0]["page"]!=1:return
    if (source=="layoutx_header" and not _CONTACT.search(previous) and
            not re.search(r"(?i)\bI[.]\s*Introduction\b",previous)):return
    if letters(options[0]["value"])==letters(previous):return
    candidates=[v for v in flow._read(article.pdf)if flow._language(v[1])=="latin"]
    if (len(candidates)!=1 or candidates[0][1]!=options[0]["value"]):return
    if item:=_tagged(article,previous,location,source,candidates[0]):yield item

