"""Re-read a labelled list if an interior apostrophe swallowed its delimiters."""
import re

from printed.print_choice import Offer, normalize


VERSION = "complete_terms_v1"
RULES = ("possessive_in_keyword_list",)

LABEL = re.compile(r"^[■□●‐•\s]*key\s*words?\s*:\s*(.+)", re.I)
POSSESSIVE = re.compile(r"[a-zA-Z]['’](?:s\b| +[A-Za-z])")


def top_level(s):
    """Allow commas inside paired brackets. Reject ambiguous quotes or another separator."""
    closing = {"(": ")", "[": "]", "{": "}"}
    stack, parts = [], []
    start = 0
    if re.search(r"""[;|"“”‘]""", s):
        return
    for j, c in enumerate(s):
        if c in closing:
            stack.append(closing[c])
        elif c in closing.values():
            if not stack or stack.pop() != c:
                return
        elif c in "'’" and (not j or not POSSESSIVE.match(s, j-1)):
            return
        elif c == "," and not stack:
            parts.append(s[start:j].strip())
            start = j+1
    parts.append(s[start:].strip())
    if not stack and all(re.search("[a-zA-Z]{2}", x) for x in parts):
        return parts


def proposals(meta, art):
    terms = meta.get("keywords_en") or []
    if len(terms) < 2 or not any("," in s and POSSESSIVE.search(s) for s in terms):
        return
    original = ", ".join(normalize(s) for s in terms)
    parts = top_level(original)
    if not parts or len(parts) <= len(terms) or len(set(parts)) != len(parts):
        return
    for n in sorted({1, min(art.count, 2), max(1, art.count-1), art.count}):
        rows = art.lines(n)
        for i, row in enumerate(rows):
            tag = LABEL.match(normalize(row.text))
            if not tag:
                continue
            joined, block = tag[1], [row]
            for other in rows[i+1:i+5]:
                if not joined.endswith(",") or not original.startswith(joined):
                    break
                if (abs(row.size-other.size) > .6 or abs(row.box[0]-other.box[0]) > 8*row.size
                        or not .65*row.size < other.baseline-block[-1].baseline < 1.9*row.size):
                    break
                joined += " "+normalize(other.text)
                block.append(other)
            if joined == original and top_level(joined) == parts:
                yield Offer(RULES[0], {"keywords_en": parts}, [(n,block)], [(n,k) for k in parts],
                            "所有格撇号误作引号，后续同层词粘连",
                            dict(label=row.text, unchanged_text=original,
                                 boundaries="printed commas outside paired brackets"))
                return
