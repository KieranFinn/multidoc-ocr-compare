"""Generate reversible cold-run deltas. This module cannot read storage or publication state."""


from .appointments import missing as appointment
from .affiliation_roles import separate,rival_readings,workplaces
from .allocation import assign
from .bridge import fields, merge, preview
from .changes import apply_checked, seal
from .continuity import complete_tail
from .credits import attach_roster
from .gaps import restore
from . import heading_stack,back_caption,extent,signatures,labelled
from .glyphs import align
from .ink_credits import reconcile as ink_credits
from .passages import closed as closed_text, locate_units
from .judge import heading_reading, justify
from .native import recover
from .observation import identity
from .ownership import resolve as owned
from .parallel import from_paragraph, partner, unmix,merged_front
from .paragraphs import changes as summary_edits
from .profiles import bind,profile_units
from .placements import edits as native_placements
from .regions import heading_key,index_document, letters, read_frames
from .roles import head_name, translated, signed_ending
from .roster import unassign, close_pair
from .seams import recover as junction
from .terms import changes as term_edits
from .units import associate

VERSION = "local-print/85"
SWITCHES = (
    "title_frame",
    "parallel_titles",
    "imprint",
    "title_ownership",
    "title_stack",
    "title_credit",
    "abstract_title",
    "counterpart_credit",
    "bilingual_credit",
    "ink_credits",
    "parallel_roster",
    "printed_profiles",
    "byline_partition",
    "closed_roster",
    "native_placements",
    "paragraph",
    "paragraph_gap",
    "paragraph_edges",
    "paragraph_letters",
    extent.SYLLABLES,
    "credit_units",
    "workplace_partition",
    "paired_order",
    "title_seams",
    "appointment",
    "term_block",
    "body_continuation",
    "contributor_role",
    "signed_ending",
    signatures.FEATURE,
    signatures._EXPAND,
    *labelled.FEATURES,
)


def text(m, f):
    return (m.get(f) or {}).get("value") or ""


def reading_identity(doc):
    return identity({i: p["ocr"] for i, p in doc["pages"].items()})


def scalar(value, frame):
    linked = sorted({v["uid"] for x in frame.rows for v in x.proof.values()})
    channels = frame.channels
    return dict(
        value=value,
        page=frame.page.number,
        box=frame.page.coordinate(frame.rows),
        uid=linked[0] if len(linked) == 1 else None,
        confidence=dict(
            source=VERSION,
            level="high" if len(channels) >= 3 else "mid" if len(channels) == 2 else "low",
        ),
        evidence=dict(source=VERSION, rows=frame.ids, channels=channels, units=linked),
    )


def headings(doc,base,offers,on):
    edits = {}
    reasons = {}
    for f, code in (("title", "ko"), ("title_en", "lat")):
        val = text(base, f)
        matches = [x for x in offers if x.lang == code and (f != "title" or x.page.number <= 2)]
        if not on("title_frame"):
            reasons[f] = "disabled"
            continue
        route = partner(doc,offers,base) if f=="title" and on("parallel_titles") else None
        trim = [(q, action) for q in matches if (action:=unmix(q,val) or from_paragraph(doc,q,base))] if matches and on("imprint") else []
        extra = owned(doc,base,f,matches) if on("title_ownership") else None
        if not extra and f=="title"and on("title_ownership"):
            extra=merged_front(offers,base)
        additional={}
        method="title_frame"
        if route:
            x,additional=route
            reason="language_pair"
            method="parallel_titles"
        elif len(trim)==1:
            x,(reason,additional)=trim[0]
            method="imprint"
        elif extra:
            x,reason,additional=extra
            method="title_ownership"
        elif len({x.value for x in matches}) == 1:
            x=matches[0]
            reason=justify(x,val)
        else:
            reasons[f] = "conflict" if matches else "no_frame"
            continue
        if heading_key(x.value) == heading_key(val):
            reasons[f] = "aligned"
            continue
        if not reason:
            reasons[f] = "unproved_change"
            continue
        printed, note = heading_reading(x)
        value = scalar(printed, x)
        proof = x.evidence()
        proof.update(additional)
        if note:
            value["evidence"]["note_anchor"] = note["note"]["id"]
            proof["note_attachment"] = note
        edits[f] = dict(
            before=base.get(f),
            after=value,
            reason=reason,
            evidence=proof,
            switch=method,
        )
    if "title" not in edits and on("title_seams"):
        seam = junction(doc, base)
        if seam:
            edits["title"] = seam
            reasons.pop("title", None)
    if "title" not in edits and on("signed_ending"):
        signed=signed_ending(doc,base)
        if signed:
            caption,person,ev=signed
            edits["authors"]=dict(before=base["authors"],after=[person],switch="signed_ending",
                                  reason="dated_signature",evidence=ev)
            if letters(text(base,"title"))!=letters(caption.value):
                edits["title"]=dict(before=base["title"],after=scalar(caption.value,caption),
                                  switch="signed_ending",reason="signed_heading",evidence=ev)
                reasons.pop("title",None)
    return edits,reasons


def summaries(doc,base,edits,reasons,on):
    if on("paragraph"):
        resolved = preview(base, edits)
        recovered = summary_edits(doc, resolved)
        if not on("title_frame"):
            recovered.pop("title_en", None)
        if set(edits).intersection(recovered):
            raise ValueError("conflicting body anchor")
        for f in recovered:
            reasons.pop(f, None)
        edits.update(recovered)
    if on("body_continuation") and "abstract_en" not in edits:
        continuation = complete_tail(doc, preview(base, edits))
        if continuation:
            edits["abstract_en"] = continuation
    if on("paragraph_edges") or on("paragraph_letters"):
        runs=locate_units(doc)
        if on("paragraph_letters"):
            edits.update(align(base,runs,edits,doc))
        if on("paragraph_edges"):
            choices=closed_text(doc,preview(base,edits),runs)
            edits=merge(base,edits,choices)
    if on("term_block"):
        edits.update(term_edits(doc, preview(base, edits)))
    return edits


def bilingual(doc,base,offers,reasons,on):
    """Each recognizer needs independent evidence for the whole byline.
    Take the first closed result. A later method never replaces it.
    """
    if not on("bilingual_credit"):
        reasons["authors"]="disabled"
        return
    result=bind(doc,base) if on("printed_profiles") else None
    if not result:
        pair=on("parallel_roster")
        partition=on("byline_partition")
        if pair or partition:
            proposed=assign(doc,base,offers)
            if proposed and on(proposed["switch"]):result=proposed
    if not result and on("paired_order"):
        result=recover(doc,base,offers)
    if result:
        reasons["authors"]=result["reason"]
        return result
    result,reasons["authors"]=attach_roster(base,offers,doc)
    if not result and on("closed_roster"):
        result=close_pair(doc,base,offers)
    if not result and on("contributor_role"):
        result=translated(doc,base,offers)
    if not result and any(v.get("ink")for v in doc["pages"].values()) and on("ink_credits"):
        result,reasons["ink_credits"]=ink_credits(doc,base)
    if result:reasons["authors"]=result["reason"]
    return result


def contributors(doc,base,offers,edits,reasons,on):
    if on("byline_partition"):
        edits=merge(base,edits,unassign(doc,preview(base,edits),offers))
    if on("native_placements"):
        edits=merge(base,edits,native_placements(doc,preview(base,edits),offers))
    names=bilingual(doc,preview(base,edits),offers,reasons,on)
    if names:
        more=profile_units(preview(base,edits),names)if names["switch"]=="printed_profiles"else {}
        edits=merge(base,edits,{"authors":names,**more})
    return edits


def finish(doc,raw,edits,reasons,on,offers):
    if on("paragraph_gap"):
        repairs = restore(doc, preview(raw, edits))
        edits = merge(raw, edits, repairs)
    if on(extent.SYLLABLES):
        # Resolve caption-bounded syllables after text flow has consumed math
        # and layout markup. Keep punctuation and all other characters intact.
        body=preview(raw,edits).get("abstract")or{}
        text=body.get("value")
        if text and body.get("page") and (result:=extent.syllables(doc,body["page"],text)):
            value,proof=result
            revised=dict(body,value=value,boundary_evidence=extent.SYLLABLES)
            decision=dict(before=body,after=revised,switch=extent.SYLLABLES,reason=proof["reason"],evidence=proof)
            edits=merge(raw,edits,{"abstract":decision})
    if on("contributor_role"):
        shorter = head_name(doc, preview(raw, edits))
        if shorter:
            edits = merge(raw, edits, {"authors": shorter})
            reasons["authors"] = "running_credit"
    if on("workplace_partition"):
        edits=merge(raw,edits,rival_readings(doc,preview(raw,edits)))
        separate_units=separate(doc,preview(raw,edits))
        if separate_units:edits=merge(raw,edits,{"affiliations":separate_units})
    if on("credit_units"):
        orgs, reasons["affiliations"] = associate(doc, preview(raw, edits))
        edits = merge(raw, edits, orgs)
    if on("appointment"):
        extra = appointment(doc, preview(raw, edits),offers)
        if extra:
            edits = merge(raw, edits, extra)
            reasons["affiliations"] = extra["affiliations"]["reason"]
    return edits


def decide(doc, base, disabled=(), incumbent=None):
    doc = index_document(doc)
    raw = fields(base)
    first = {}
    if incumbent is not None and not raw.get("abstain"):
        if incumbent["source"] != doc["source"]:
            raise ValueError("wrong article")
        first = merge(raw, {}, incumbent["edits"])
    base = preview(raw, first)
    disabled = set(disabled)
    if disabled.difference(SWITCHES):
        raise ValueError("unknown switch")
    if raw.get("abstain"):
        disabled.update(SWITCHES)
    offers = read_frames(doc) if not {"title_frame", "bilingual_credit"} <= disabled else []
    attempted=set()
    def on(name):
        if name in disabled:return False
        if name not in SWITCHES:raise ValueError("unknown feature")
        attempted.add(name)
        return True
    edits,reasons=headings(doc,base,offers,on)
    edits=summaries(doc,base,edits,reasons,on)
    if on("title_frame")and on("title_stack"):
        extra=heading_stack.changes(doc,preview(base,edits))
        edits=merge(base,edits,extra)
        for f,v in extra.items():reasons[f]=v["reason"]
    if on("title_credit"):
        credit=heading_stack.from_contents(doc,preview(base,edits))
        if credit:edits=merge(base,edits,{"authors":credit})
    if on("title_frame")and on("abstract_title"):
        back=back_caption.changes(doc,preview(base,edits),on("bilingual_credit")and on("counterpart_credit"))
        edits=merge(base,edits,back)
        for f,v in back.items():reasons[f]=v["reason"]
    edits=contributors(doc,base,offers,edits,reasons,on)
    if "authors" in edits and on("title_frame") and on("title_stack") and "title" not in edits:
        # A split bilingual list may supply the first complete boundary.
        extra=heading_stack.changes(doc,preview(base,edits))
        edits=merge(base,edits,extra)
        for f,v in extra.items():reasons[f]=v["reason"]
    edits=merge(raw,first,edits)
    if on("bilingual_credit") and on(signatures.FEATURE):
        signed=signatures.choose(doc,preview(raw,edits),expand=on(signatures._EXPAND))
        if not on("title_frame") and "title_en" in signed:signed={}
        edits=merge(raw,edits,signed)
        for f,v in signed.items():reasons[f]=v["reason"]
    # Validate work locations before linking them to contributors. Later
    # linkers see one canonical set, even for identical rows with different jobs.
    if on("workplace_partition"):
        units=workplaces(doc,preview(raw,edits))
        edits=merge(raw,edits,units)
        for k,v in units.items():reasons[k]=v["reason"]
    if on(labelled.PLACE):
        places=labelled.prepare(doc,preview(raw,edits))
        edits=merge(raw,edits,places)
        for k,v in places.items():reasons[k]=v["reason"]
    edits=finish(doc,raw,edits,reasons,on,offers)
    inspected=preview(raw,edits)
    scoped={}
    if on(labelled.KEY)and on("term_block"):
        scoped.update(labelled.term_fields(doc,inspected))
    if on("title_frame")and on(labelled.TITLE):
        title=labelled.title_block(doc,inspected)
        if title:scoped["title"]=title
    if on("title_frame")and on(labelled.CREDIT):
        scoped.update(labelled.bold_heading(doc,inspected))
    edits=merge(raw,edits,scoped)
    for k,v in scoped.items():reasons[k]=v["reason"]
    verified=preview(raw,edits)
    margins={}
    if on("title_frame") and on(labelled.TITLE):
        for key in ("title","title_en"):
            item=labelled.printed_marks(doc,verified,key)
            if item:margins[key]=item
    edits=merge(raw,edits,margins)
    for k,v in margins.items():reasons[k]=v["reason"]
    # A printed role can correct an inherited reading back to the original.
    # Preserve its evidence without claiming a write to the field.
    reconciled = {f: e for f, e in edits.items() if e["before"] == e["after"]}
    if any(not e.get("previous") for e in reconciled.values()):
        raise ValueError("empty edit without intervening reading")
    edits = {f: e for f, e in edits.items() if f not in reconciled}
    record = dict(
        version=VERSION,
        source=doc["source"],
        edits=edits,
        reconciled=reconciled,
        status=reasons,
        input=identity(raw),
        output=identity(preview(raw, edits)),
        readings=reading_identity(doc),
        disabled=sorted(disabled),
        inherited=identity(incumbent) if incumbent is not None else None,
        offers=[
            dict(value=x.value, lang=x.lang, page=x.page.number, rows=x.ids, end=x.boundary)
            for x in offers
        ],
    )
    return seal(record,SWITCHES,attempted)


def apply(base,change,reverse=False,*,source,readings):
    return apply_checked(base,change,reverse,source,readings,VERSION,SWITCHES)
