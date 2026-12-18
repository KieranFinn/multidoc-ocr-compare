"""Resolve contributors using independent occurrences in this paper."""

import re
from copy import deepcopy

from .credits import location, persons
from .identity import relation
from .regions import Frame, letters, page_view, short_name

def signed_ending(doc,base):
    """Short unsigned opening followed by a dated, right-aligned signature.
    Only surrender a misassigned name if it is exactly the printed heading."""
    people=base.get("authors")or[]
    if len(people)!=1 or not 1<=doc["count"]<=8:return
    if any(people[0].get(k)for k in ("role","affiliation","roman","markers")):return
    if any((base.get(f)or{}).get("value")for f in ("abstract","abstract_en")):return
    opening=page_view(doc,1);last=page_view(doc,doc["count"])
    if opening.rotation or last.rotation:return
    front=[r for r in opening.lines if r.margin<2]
    end=[r for r in last.lines if r.margin<2]
    if len(front)<4 or len(end)<3:return
    caption=front[0];date,signature=end[-2:]
    if (caption.key!=letters(people[0]["name"])or caption.head<2 or
        not re.fullmatch("[가-힣]{2,8}",caption.key) or caption.y>0.3*opening.height
        or abs(caption.mid-opening.width/2)>0.14*opening.width
        or caption.pt<1.2*front[1].pt or len(front[1].key)<16):return
    old=letters((base.get("title")or{}).get("value"))
    if old!=caption.key and not (old.startswith(front[1].key) and
         sum(len(r.key)for r in front[1:18]if r.key in old and r.proof)>=0.66*len(old)):return
    if not (min(len(r.proof)for r in (date,signature))>=2 and
        re.fullmatch(r"(?:19|20)\d\d년\d{1,2}월(?:\d{1,2}일)?",date.key) and
        abs(signature.end-date.end)<signature.pt and signature.end>0.68*last.width and
        0.72<(signature.y-date.y)/date.pt<2.35):return
    credit=re.fullmatch(r"(.{1,25}(?:회장|위원장|편집장|발행인|대표))\s+"
                        r"([가-힣](?:\s*[가-힣]){1,3}?)(?:\s+(?:올림|드림))?",signature.raw)
    if not credit:return
    name=letters(credit[2])
    if name==caption.key or name not in signature.key:return
    reading=Frame(opening,(caption,),None,front[1],(),(),caption.value,"signed_ending")
    ev=dict(page=1,rows=[caption.evidence(),front[1].evidence(),date.evidence(),signature.evidence()],
            special_type="signed_editorial",source="heading_and_dated_signature",exempt_fields=[],
            position=credit[1],name=name,boundary="signed_ending")
    item=dict(name=name,roman=None,role=None,affiliation=None,markers=[],page=last.number,
              box=last.coordinate([signature]),uid=None,source="dated_signature",
              confidence=dict(level="high" if len(signature.proof)>=3 else "mid",source="dated_signature"),
              evidence=dict(signature=signature.id,date=date.id,position=credit[1]))
    return reading,item,ev


def head_name(doc, meta):
    who = meta.get("authors") or []
    if len(who) != 1 or who[0].get("role") or not who[0].get("roman"):
        return
    raw = who[0]["name"].strip()
    bits = raw.split()
    if len(bits) != 2 or not all(re.fullmatch("[가-힣]{2,5}", x) for x in bits):
        return
    name, suffix = bits
    if relation(name, who[0]["roman"]) < 4:
        return
    title = letters((meta.get("title") or {}).get("value"))
    if len(title) < 7:
        return
    readings = []
    for n in sorted(map(int, doc["pages"])):
        p = page_view(doc, n)
        for r in p.lines:
            if r.y > 0.15 * p.height:
                break
            if "/" not in r.value:
                continue
            left, right = r.value.split("/", 1)
            if letters(left) == name and re.sub(r"[0-9]+$", "", letters(right)) == title:
                readings.append(r)
    if len({r.page for r in readings}) < 2 or not any(len(r.proof) >= 1 for r in readings):
        return
    opening = page_view(doc, 1)
    found = [
        x
        for x in opening.lines
        if x.y < opening.height * 0.55
        and not x.bad
        and len(x.proof) >= 2
        and re.fullmatch(
            r"\s*" + re.escape(name) + r"\s+" + re.escape(suffix) + r"[\s*†‡\d)＊]*", x.raw
        )
    ]
    if len(found) != 1:
        return
    after = deepcopy(who)
    after[0]["name"] = name
    after[0].setdefault("evidence", {})["printed_suffix"] = dict(
        value=suffix, row=found[0].id, headers=[r.id for r in readings]
    )
    ev = dict(
        page=1, rows=[r.evidence() for r in found + readings], suffix=suffix, header_title=title
    )
    return dict(
        before=who, after=after, switch="contributor_role", reason="running_credit", evidence=ev
    )


def translated(doc, m, frames):
    people = m.get("authors") or []
    writers = [i for i, a in enumerate(people) if a.get("role") != "translator"]
    translators = [i for i, a in enumerate(people) if a.get("role") == "translator"]
    if len(writers) != 1 or len(translators) != 1 or any(a.get("roman") for a in people):
        return
    i = writers[0]
    writer = letters(people[i]["name"])
    translator = letters(people[translators[0]]["name"])
    p = page_view(doc, 1)
    if not writer or not translator or translator == writer:
        return
    main = [
        r
        for r in p.lines
        if r.y < 0.6 * p.height
        and r.key.startswith(writer)
        and len(r.proof) >= 2
        and not r.bad
        and len(r.key) < len(writer) + 12
    ]
    notes = [
        r
        for r in p.lines
        if r.key in {"번역" + translator, "역자" + translator, "옮긴이" + translator}
        and len(r.proof) >= 2
        and not r.bad
    ]
    if len(main) != 1 or len(notes) != 1 or not 0.6 < (notes[0].y - main[0].y) / main[0].pt < 2.6:
        return
    title = letters((m.get("title_en") or {}).get("value"))
    options = [
        fr for fr in frames if fr.lang == "lat" and letters(fr.value) == title and fr.page.number > 2
    ]
    if len(options) != 1:
        return
    fr = options[0]
    roster = persons(fr)
    if len(roster) != 1:
        return
    name, row = roster[0]
    if not (
        short_name(name) and len(row.proof) >= 2 and fr.credit[0] == row and row.pt < fr.rows[0].pt
    ):
        return
    # The printed author on the second caption must also be the only credit
    # before the abstract starts. Never fill a separate translator's romanization.
    following = fr.page.near([row])
    if not following or len(following.key) < 28 or following.lang != "lat":
        return
    after = deepcopy(people)
    after[i]["roman"] = name
    after[i].setdefault("evidence", {})["translated_heading"] = dict(
        native=main[0].id, translator=notes[0].id, roman=location(row)
    )
    return dict(
        before=people,
        after=after,
        switch="contributor_role",
        reason="translator_separate",
        evidence=dict(
            page=row.page,
            rows=[r.evidence() for r in main + notes],
            heading=fr.ids,
            byline=[location(row)],
            mapping=[i],
            names=[name],
            translator=translators[0],
        ),
    )
