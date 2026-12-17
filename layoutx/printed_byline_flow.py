"""Read ordered front-page names, raised indexes and the unit block below them."""

from copy import deepcopy
from pathlib import Path
import re

if __package__:
    from .printed_geometry import clean, key, ocr_sources, read_printed
    from .printed_rosters import make_person
else:
    from printed_geometry import clean, key, ocr_sources, read_printed
    from printed_rosters import make_person


VERSION = "printed_byline_flow_v1"
RULES = (
    "roster_indexed_block", "roster_shared_unit", "roster_email_boundary",
    "roster_footnote_set", "roster_unit_rows",
)
_UNIT = re.compile(
    r"(?i)\b(?:departments?|dep(?:t)?\.|school|program|divisions?|college|faculty|hospital|foundation|"
    r"health|laboratory|institute|medical|medicine|ministry|university|universidad|universidade|"
    r"academy|center|cent(?:er|re)|co\.|electronics|clinica|clínica|univ\.)"
)
_CONTACT = re.compile(r"(?i)^(?:\*?\s*corresponding\s+author|e[- ]?mail)\b")
_BARRIER = re.compile(
    r"(?i)\b(?:abstract|key[- ]?words?|received|published|accepted|revised|issn|correspondence|"
    r"orcid|purpose|conclusion|objective|methods|results|introduction|copyright)\b|[가-힣@©\ufffd\ue000-\uf8ff]|https?://"
)
_NAME = re.compile(r"[A-Za-zÀ-žØ-ö'’.-]+(?:[ ,]+[A-Za-zÀ-žØ-ö'’.-]+){1,8}")
_SUSPICIOUS = re.compile(
    r"(?i)\b(?:of|with|and|its|in|the|their|an|for|from|study|introduction|on|are|is|fig|"
    r"access|update[s]?|article|author|check|report|division|analysis|review|case|editorial)\b"
)
_MARK = re.compile(r"[\d,a-d*†‡]+")
_CURATED = {"odps_manual", "web_record", "publisher_registry"}


def _letter(v):
    return "".join(c for c in key(v) if c.isalpha())


def _personal(s):
    return bool(
        _NAME.fullmatch(s) and s[0].isupper() and sum(c.isupper() for c in s) >= 2
        and not (_UNIT.search(s) or _SUSPICIOUS.search(re.sub(r"^In (?=[A-Z])", "", s)) or _BARRIER.search(s))
    )


def _sources(lines):
    records = []
    for ch, group in ocr_sources(lines).items():
        for uid, text in group:
            raw = re.sub(r"(?i)</?(?:sup|sub|i|span)>|\\(?:mathrm|text|textsuperscript)\b|\b(?:id|orcid)\b", "", text)
            records.append((ch, uid, _letter(raw)))
    return records


def _support(terms, sources, *, full=False):
    witnesses = []
    for value in terms:
        letters = _letter(value)
        if not letters:
            return
        anchors = [letters] if full or len(letters) < 24 else [letters[:12], letters[-12:]]
        pair = []
        for a in anchors:
            ids = {ch: uid for ch, uid, text in reversed(sources) if a in text}
            if not ids:
                return
            pair.append(dict(anchor=a, sources=ids))
        witnesses.append(pair)
    return witnesses


def _attached(r, rows):
    return [v for v in rows if .24*r.size <= r.baseline-v.baseline <= .6*r.size
            and v.size < .79*r.size and -.1*r.size <= v.box[0]-r.box[2] <= 1.5*r.size and _MARK.fullmatch(v.text)]


def _render(rows, all_rows):
    parts = []
    superscripts = []
    for r in rows:
        line = []
        for s in r.spans:
            if (s.size < .8*r.size and s.baseline <= r.baseline - .15*r.size and
                    _MARK.fullmatch(s.text.strip())):
                line.append("{" + s.text.strip() + "}")
            else:
                line.append(s.text)
        endings = _attached(r, all_rows)
        if len(endings) > 1:
            return "", []
        if endings:
            text = endings[0].text
            line.append("{" + text.rstrip(",") + "}" + ("," if text.endswith(",") else ""))
            superscripts.append(endings[0].record())
        parts.append(clean("".join(line)))
    return " ".join(parts), superscripts


def _parse(s):
    group = re.search(r",\s+and\s+the\s+([A-Z][A-Za-z ]+Society\s+\([A-Za-z]{3,14}\))$", s)
    if group:
        s = s[:group.start()]
    s = re.sub(r"}\s*(?=and\s)", "} ", s)
    s = re.sub(r"}\s+(?=[A-Z])", "}, ", s)
    words = re.split(r"\s*(?:,\s*(?:and\s+)?|\s+and\s+|&\s*)(?=[A-ZÀ-Ž])", s)
    names, marks = [], []
    for word in words:
        match = re.fullmatch(r"([^{}]+?)\s*(?:\{([1-9a-d,*†‡]+)\})?", word.strip())
        if not match or not _personal(match[1]) or "," in match[1]:
            return
        names.append(match[1])
        marks.append(re.findall(r"\d+|[a-d*†‡]", match[2] or ""))
    if not names or len(set(map(key, names))) != len(names):
        return
    if group:
        names.append(group[1])
        marks.append([])
    return names, marks


def _units(rows, indexes):
    groups = []
    marks = []
    for row in rows:
        for text in re.split(r";\s*(?=\d[A-Za-z ])", row.text):
            leader = re.match(r"^(\*|[1-9a-d](?:,\s*[1-9a-d])*)\s*(?=[A-ZÀ-Ž])", text)
            if leader:
                marks.append(re.findall("[*1-9a-d]", leader[1]))
                groups.append([text[leader.end():]])
            elif not groups:
                marks.append([])
                groups.append([text])
            else:
                groups[-1].append(text)
    if not groups:
        return
    used = {m for row in indexes for m in row}
    if any(not set(refs) <= used for refs in marks):
        return
    if any(marks):
        if len({m for refs in marks for m in refs}) != sum(map(len, marks)):
            return
        if len(groups) > 1 and all(refs and refs[0].isdigit() for refs in marks):
            if [m[0] for m in marks] != list(map(str, range(1, len(marks)+1))):
                return
            if {m for m in used if m.isdigit()} != {m for v in marks for m in v if m.isdigit()}:
                return
    values = [" ".join(words) for words in groups]
    if len(set(map(key, values))) != len(groups):
        return
    if len(values) == 1 and re.match("(?i)^departments of ", values[0]) and not marks[0]:
        # An internal raised number is a footnote, not part of the name.
        for s in [s for row in rows for s in row.spans
                  if s.size < .8*row.size and s.text.strip() in used and s.text.strip().isdigit()]:
            values[0] = re.sub(r"\b"+s.text.strip()+r"(?=[A-Z])", "", values[0])
    if not any(_UNIT.search(t) for t in values):
        return
    if any((not _UNIT.search(t) and not (len(values) >= 2 and all(marks) and t.count(",") >= 2))
           or t.endswith((",", ";")) or _BARRIER.search(t) or
           t.count("(") != t.count(")") or len(t) > 400 for t in values):
        return
    return values, marks


def _column(rows, base, width):
    # A left correspondence margin must not split a multiline byline.
    return [r for r in rows if r.baseline >= base.baseline and
            (r.box[2] > base.box[0] - width*.025 or abs(r.center - width/2) < .05*width)
            and not (base.box[0] > .22*width and r.box[2] < .3*width and r.box[0] < .14*width)
            and re.search("[A-Za-zÀ-ž가-힣]", r.text)]


def _affiliated(column, rows):
    label = column[0]
    i = 1
    while i < len(column):
        nxt = column[i]
        if (abs(nxt.size-label.size) > .22 or nxt.baseline-column[i-1].baseline > 1.85*label.size
                or _UNIT.search(nxt.text) or _CONTACT.search(nxt.text) or _BARRIER.search(nxt.text)):
            break
        i += 1
    if (i == len(column) or column[i].baseline-column[i-1].baseline > 3*label.size
            or not _UNIT.search(column[i].text) or column[i].size > label.size + .1):
        return
    byline = column[:i]
    line, raised = _render(byline, rows)
    parsed = _parse(line)
    if not parsed:
        return
    names, indexes = parsed
    j = i+1
    while j < len(column):
        r = column[j]
        if (abs(r.size-column[i].size) > .22 or r.baseline - column[j-1].baseline > 1.85*r.size
                or _CONTACT.search(r.text) or _BARRIER.search(r.text)):
            break
        j += 1
    orgrows = column[i:j]
    if j >= len(column) or j-i > 18:
        return
    end = column[j]
    if _CONTACT.search(end.text):
        kind = "roster_email_boundary"
    elif (column[i].size < .94*label.size and
          (end.baseline-column[j-1].baseline > 2*label.size or key(end.text) == "abstract")):
        kind = "roster_indexed_block" if any(indexes) else "roster_shared_unit"
    else:
        return
    linked = _units(orgrows, indexes)
    if not linked:
        return
    orgs, marks = linked
    # A standalone number without a corresponding institution is not
    # enough to establish an authorship link.
    if len(orgs) > 1 and not any(marks):
        return
    return kind, names, indexes, orgs, marks, dict(
        raw=line, byline=[r.record() for r in byline], detached=raised,
        addresses=[r.record() for r in orgrows], endpoint=(
            {"label": "contact", "baseline": end.baseline} if _CONTACT.search(end.text) else end.record()
        ),
    )


def _signed_notes(column, rows, height):
    head = column[0]
    i = 1
    while (i < len(column) and abs(column[i].size - head.size) < .25 and
           column[i].baseline - column[i-1].baseline < 1.75 * head.size):
        i += 1
    line, raised = _render(column[:i], rows)
    if (not re.search(r"\{[1-9]\}$", line) or not re.search(r"&|\band\b", line)
            or i >= len(column) or column[i].size > .93*head.size):
        return
    # Individual bios disambiguate the comma in "Surname, Given names".
    notes = []
    for r in rows:
        if r.baseline < .58*height or r.size > .8*head.size:
            continue
        name = re.match(r"^(?:\d+\s*)?(.+?)\s+(?:is\b|\([Cc]orresponding [Aa]uthor\))", r.text)
        if name and _personal(name[1]):
            notes.append((name[1], r))
    if len(notes) < 2:
        return
    remainder = line[:-3].strip()
    names = []
    for name, _ in notes:
        remainder = re.sub(r"^\s*,?\s*(?:&\s*|and\s+)?(?:Dr\.\s+)?", "", remainder)
        stop = next((j+1 for j in range(min(len(remainder), len(name)+6))
                     if key(remainder[:j+1]) == key(name)), None)
        if (not stop or not _personal(remainder[:stop]) or
                not re.match(r"^(?:\s*(?:,|&|and\s+)|$)", remainder[stop:])):
            return
        names.append(remainder[:stop])
        remainder = remainder[stop:]
    if remainder or len(set(map(key, names))) != len(names):
        return
    return "roster_footnote_set", names, [[] for _ in names], [], [], dict(
        raw=line, byline=[r.record() for r in column[:i]], detached=raised,
        notes=[dict(r.record(), text=r.text.split("(")[0].split("@")[0]) for _, r in notes],
        endpoint=column[i].record(),
    )


def _find(rows, width, height, old=()):
    for pos, r in enumerate(rows):
        if r.baseline > .47*height:
            break
        if (not pos or not re.match("[A-ZÀ-Ž]", r.text) or _BARRIER.search(r.text)
                or not .011 < r.size/width < .04 or r.baseline < .115*height):
            continue
        column = _column(rows[pos:], r, width)
        if len(column) < 2 or column[0] is not r:
            continue
        before = [v for v in rows[:pos] if v.box[2] > r.box[0] - .26*width and
                  v.baseline < r.baseline-.7*r.size and len(key(v.text)) > 2]
        if (not before or before[-1].size < 1.07*r.size
                or r.baseline-before[-1].baseline > (9.5 if before[-1].size > 1.85*r.size else 5.6)*r.size
                or not re.search("[a-zA-Z]", before[-1].text)):
            continue
        if any(re.search("[가-힣]{3}", v.text) and v.size >= .93*r.size for v in rows[:pos]):
            continue
        found = _affiliated(column, rows) if before[-1].size >= 1.12*r.size else None
        found = found or _signed_notes(column, rows, height)
        if found:
            rule, names, indexes, orgs, marks, proof = found
            proof.update(previous=before[-1].record(), page=1, coordinate_space="pdf_crop_pt",
                         names=names, indexes=indexes, organizations=orgs, organization_marks=marks)
            if rule == "roster_email_boundary":
                proof["outside_block"] = [v.record() for v in column[1:]
                                          if v.baseline > proof["endpoint"]["baseline"] and
                                          v.size < r.size and not _BARRIER.search(v.text) and
                                          key(v.text) in {key(p.get("name")) for p in old}]
            yield found


def _compare_names(old, names, orgs, proof):
    if ([key(a.get("name")) for a in old] == list(map(key, names))
            and not any(re.search(r"[$^{}<>]", a.get("name") or "") for a in old)):
        return "intact"
    if len(names) < 2 or any(re.search("[가-힣一-龥]", a.get("name") or "") for a in old):
        return
    provided = {_letter(v) for v in names}
    for person in old:
        prior = re.sub(r"\s+(?:ID|iD)\s*$", "", person.get("name") or "")
        if (_letter(prior) in provided or not _personal(prior) or
                _letter(prior) in _letter("".join(orgs)) or _letter(prior) in _letter(proof["previous"]["text"])):
            continue
        if any(key(prior) == key(row["text"]) for row in proof.get("outside_block", [])):
            continue
        if not any(_letter(prior) in v for v in provided):
            return
    if any(a.get("role") and _letter(a.get("name")) not in provided for a in old):
        return
    return "damaged"


def _expand(prior, orgs):
    old = [key(t) for t in prior if isinstance(t, str)]
    new = [key(t) for t in orgs]
    if not old or not new or old == new or not all(old) or len(new) == 1 and "".join(old) == new[0]:
        return False
    if all(any(t in v for v in old) for t in new):
        return False
    # A different postal address is not by itself evidence of a missing
    # organization. Require a subunit, disconnected hierarchy or new index.
    matched = [i for i, t in enumerate(new) if any(o in t or t in o for o in old)]
    if not matched:
        return False
    return len(matched) < len(new) or any(
        any(len(key(p)) >= 5 and _UNIT.search(p) and not any(key(p) in v for v in old)
            for p in orgs[i].split(",")) or
        sum(o in new[i] for o in old) >= 2 for i in matched
    )


def _people(old, names, indexes, orgs, marks, proof, rule):
    out = []
    for name, refs in zip(names, indexes):
        previous = next((p for p in old if key(p.get("name")) == key(name)), None)
        linked = [o for m, o in zip(marks, orgs) if set(m).intersection(refs)]
        if not linked and marks and not marks[0]:
            linked = [orgs[0]]
        person = make_person(name, None, proof["raw"], rule, markers=refs,
                             org=linked[0] if len(linked) == 1 else None)
        person.update(source=VERSION, confidence={"source": VERSION+"_"+rule, "level": "low"})
        if previous:
            person["role"] = deepcopy(previous.get("role"))
            if key(previous.get("roman")) == key(name):
                person["roman"] = previous["roman"]
            if previous.get("affiliation") and not orgs:
                person["affiliation"] = previous["affiliation"]
        if linked:
            person["evidence"]["printed_affiliations"] = {"page": 1, "values": linked, "marks": refs}
        out.append(person)
    return out


def reconcile(meta, pages, units, offer, disabled, read, pdf, owned=()):
    result = {"version": VERSION}
    old = meta.get("authors") or []
    prior = meta.get("affiliations") or []
    if (meta.get("abstain") or not old or any(not isinstance(x, dict) or x.get("source") in _CURATED for x in old)
            or any(re.search(r"[가-힣一-龥]", p.get("name") or "") for p in old)
            or "authors" in owned or "affiliations" in owned or not all(isinstance(x, str) for x in prior)):
        return dict(result, state="owned_or_native")
    if not pdf or not Path(pdf).is_file():
        return dict(result, state="no_pdf")
    try:
        import fitz

        with fitz.open(pdf) as doc:
            page = doc[0]
            candidates = list(_find(read_printed(page), page.rect.width, page.rect.height, old))
    except (ImportError, OSError, ValueError, RuntimeError) as error:
        return dict(result, state="unavailable", error=type(error).__name__)
    if len(candidates) != 1:
        return dict(result, state="no_unique_block", count=len(candidates))
    rule, names, idx, orgs, marks, proof = candidates[0]
    status = _compare_names(old, names, orgs, proof)
    if not status:
        return dict(result, state="possible_missing_author")
    if status == "intact":
        if not _expand(prior, orgs) or any(a.get("affiliation") and key(a["affiliation"]) not in
                                          set(map(key, orgs)) for a in old):
            return dict(result, state="no_cut")
        rule = "roster_unit_rows"
    if rule in disabled:
        return dict(result, state="disabled")
    sources = _sources(units(1))
    names_proof = _support(names, sources, full=True)
    units_proof = _support(orgs, sources)
    if not names_proof or orgs and not units_proof:
        return dict(result, state="unsupported_reading")
    proof.update(name_channels=names_proof, organization_channels=units_proof)
    if status == "damaged":
        new = _people(old, names, idx, orgs, marks, proof, rule)
        offer(rule, "authors", new, 1, proof)
    if orgs and prior != orgs:
        offer(rule, "affiliations", orgs, 1, proof)
    return dict(result, state=rule)
