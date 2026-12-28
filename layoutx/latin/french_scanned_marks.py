"""Cross-check a damaged marker against both signatures and address glyphs.

Use cropped grayscale ink only for constrained ambiguity. Counts and shapes
must agree with the text witnesses, otherwise leave the field open.
"""

import re

from .french_author_links import letters


def glyphs(a, line, start, width, margin=3, threshold=146, scale=5):
    import fitz

    with fitz.open(a.source_pdf) as f:
        page = f[line.page - 1]
        pix = page.get_pixmap(
            matrix=fitz.Matrix(scale, scale),
            clip=fitz.Rect(start, line.y - margin, start + width, line.bottom + 1),
            colorspace=fitz.csGRAY,
            alpha=False,
        )
    dots = {(i % pix.width, i // pix.width) for i, x in enumerate(pix.samples) if x < threshold}
    groups = []
    while dots:
        component = [dots.pop()]
        for x, y in component:
            for i in range(x - 1, x + 2):
                for j in range(y - 1, y + 2):
                    if (i, j) in dots:
                        dots.remove((i, j))
                        component.append((i, j))
        if len(component) < scale**2 * 0.7:
            continue
        left = min(k for k, l in component)
        top = min(l for k, l in component)
        w = max(k for k, l in component) + 1 - left
        h = max(l for k, l in component) + 1 - top
        groups.append(
            (
                round(left / scale, 1),
                round(top / scale - margin, 1),
                round(w / scale, 1),
                round(h / scale, 1),
                round(len(component) / (w * h), 2),
            )
        )
    return sorted(groups)


def _stars(forms):
    return [
        g
        for g in forms
        if 2.2 <= g[2] <= 3.8
        and 2.5 <= g[3] <= 3.8
        and 0.7 <= g[2] / g[3] <= 1.2
        and 0.43 < g[4] < 0.75
        and g[1] >= -0.5
    ]


def _bracketed_pair(forms):
    for j in range(len(forms) - 3):
        a, b, c, d = forms[j : j + 4]
        if (
            6 <= a[3] <= 8
            and 6 <= d[3] <= 8
            and len(_stars([b, c])) == 2
            and abs(a[1] - d[1]) < 1
            and abs(b[1] - c[1]) < 0.6
            and 2.8 < c[0] - b[0] < 5.2
        ):
            return True
    return False


def _mark(r, u, code, rows, forms):
    proof = r.proof(rows, "original_marker")
    proof.update(previous=u.get("markers") or [], markers=[code], name=u["name"], glyphs=forms)
    u["markers"] = [code]
    u["evidence"]["verified_marker"] = proof
    r.actions.append(proof)


def _stars_in_brackets(r, page):
    if not any(t.text == "**" for t in page[:30]):
        return
    for j, line in enumerate(page[:30]):
        if line.text != "**" or not j or j + 2 >= len(page) or page[j - 1].text != "(":
            continue
        target = [s for s in r.units if letters(page[j + 2].text).startswith(letters(s))]
        candidates = [(r.person(t.text), t) for t in page[:j] if r.person(t.text)]
        candidates = [
            (u, t) for u, t in candidates if not u.get("affiliation") and u.get("markers") == ["***"]
        ]
        if len(target) != 1 or len(candidates) != 1:
            continue
        u, author = candidates[0]
        sign = glyphs(r.a, author, author.end - 1, 21)
        label = glyphs(r.a, line, line.x - 1, 21)
        if _bracketed_pair(sign) and _bracketed_pair(label):
            rows = [author, *page[j - 1 : j + 3]]
            _mark(r, u, "**", rows, [sign, label])
            r.link(u, target[0], rows, "verified_double_star")


def _address_stars(r, page):
    if len(r.units) != 1 or not any(u.get("markers") == ["**"] for u in r.people):
        return
    for j, t in enumerate(page[:-1]):
        if not (t.y > r.a.h * 0.65 and re.match(r"^,\.+ ", t.text)):
            continue
        other = page[j + 1]
        if not re.match(r"^,\.+ ", other.text) or abs(t.x - other.x) > 1.5 or not 6 < other.y - t.y < 18:
            continue
        one = re.match(r"^,\.+ ((?:UPR|UMR|UA) \d+ du [A-Z]+),", t.text)
        two = re.match(r"^,\.+ ((?:Servei|Service|Institut|Centre) [^,]{10,105}),", other.text)
        if not one or not two or not one[1].endswith(r.units[0]):
            continue
        signed = [l for l in page[:12] if re.search(r"[\w-]\*{1,2}$", l.text)]
        if len(signed) != len(r.people) or len(signed) < 2:
            continue
        found = []
        for u in r.people:
            matches = [l for l in signed if letters(l.text).endswith(letters(u["name"].split()[-1]))]
            if len(matches) != 1:
                break
            label = "**" if matches[0].text.endswith("**") else "*"
            if (label == "**" and (u.get("markers") != ["**"] or u.get("affiliation"))) or (
                label == "*" and u.get("affiliation") != r.units[0]
            ):
                break
            found.append((u, matches[0], label))
        if len(found) != len(r.people) or len(set(l.text for _, l, _ in found)) != len(found):
            continue
        scans = [_stars(glyphs(r.a, z, z.x - 1, 10)) for z in (t, other)]
        if list(map(len, scans)) != [1, 2] or abs(scans[0][0][0] - scans[1][0][0]) > 0.8:
            continue
        if not 3 < scans[1][1][0] - scans[1][0][0] < 5:
            continue
        r.replace_unit(r.units[0], one[1], [t], "verified_address_star")
        for u, signature, label in found:
            _mark(r, u, label, [signature, t, other], scans)
            if label == "**":
                r.link(u, two[1], [signature, other], "verified_double_star")
        return


def _index_widths(forms):
    # Digit between two comparable upright parentheses.
    for j in range(len(forms) - 2):
        a, b, c = forms[j : j + 3]
        if (
            a[3] > 5
            and 0.26 < a[2] / a[3] < 0.44
            and 0.26 < c[2] / c[3] < 0.44
            and abs(a[3] - c[3]) < 0.7
            and abs(a[1] - c[1]) < 0.7
            and abs(a[1] - b[1]) < 0.7
            and 0.73 < b[3] / a[3] < 0.96
            and 0.46 < b[2] / b[3] < 0.68
        ):
            yield b[2] / b[3]


def _numbered(r, page):
    if len(r.units) != 2 or len(r.people) != 3:
        return
    for j, line in enumerate(page[:16]):
        if j + 2 >= len(page) or not re.search(r"\(2\) (?:and|et) .+\(1\)$", line.text):
            continue
        a, b, c = r.people
        lead, tail = re.split(r"\(2\) (?:and|et) ", line.text)
        if (
            letters(lead) != letters(a["name"] + b["name"])
            or letters(tail[:-3]) != letters(c["name"])
            or b.get("affiliation")
            or c.get("affiliation")
            or c.get("markers") != ["1"]
        ):
            continue
        first, second = page[j + 1 : j + 3]
        match = re.match(r"^\S{1,4} (.+?University, [^,]+, [\w -]+) \d{5},", first.text)
        if not match or not a.get("affiliation") or not match[1].endswith(a["affiliation"]):
            continue
        two = next((s for s in r.units if second.text.endswith(s)), None)
        if not two:
            continue
        names = [g for g in glyphs(r.a, line, line.x - 1, line.end - line.x + 2) if g[1] < 0]
        marks = list(_index_widths(names))
        labels = [list(_index_widths(glyphs(r.a, t, t.x - 1, 11))) for t in (first, second)]
        if len(marks) != 3 or list(map(len, labels)) != [1, 1]:
            continue
        if not (
            abs(marks[0] - marks[2]) < 0.04
            and marks[0] + 0.06 < marks[1]
            and labels[0][0] + 0.06 < labels[1][0]
            and abs(labels[0][0] - marks[0]) < 0.07
            and abs(labels[1][0] - marks[1]) < 0.07
        ):
            continue
        for u, label in zip(r.people, ("1", "2", "1")):
            _mark(r, u, label, [line, first, second], [marks, labels])
        r.replace_unit(a["affiliation"], match[1], [line, first], "numbered_signature")
        r.link(b, two, [line, second], "numbered_signature")
        r.link(c, match[1], [line, first], "numbered_signature")
        return


def check(r):
    if not getattr(r.a, "source_pdf", None):
        return
    for validate in (_stars_in_brackets, _address_stars, _numbered):
        try:
            validate(r, r.pages[r.start])
        except (OSError, ValueError, RuntimeError, ImportError):
            continue
