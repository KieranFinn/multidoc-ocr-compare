"""Compare *printed* names. Hangul hints can disambiguate an edge, never supply characters."""

import re

from layoutx.roman_names import _tail_surname_variants

from .observation import letters

# Initial and final sounds of Hangul syllables. This is a weak compatibility check
# on existing strings, not a transliterator. Ambiguity and missing edges are retained.
_ONSET = (
    "kg",
    "kg",
    "n",
    "dt",
    "td",
    "rl",
    "m",
    "bp",
    "pb",
    "sc",
    "s",
    "aeiouyw",
    "jc",
    "jc",
    "cj",
    "kg",
    "td",
    "pb",
    "h",
)
_ENDINGS = (
    "aeiouyw",
    "kg",
    "k",
    "k",
    "n",
    "n",
    "n",
    "td",
    "lr",
    "k",
    "m",
    "p",
    "l",
    "l",
    "l",
    "l",
    "m",
    "pb",
    "p",
    "st",
    "s",
    "ng",
    "jt",
    "ct",
    "k",
    "t",
    "p",
    "h",
)


def starts(syllable, t):
    return bool(t and t[0] in _ONSET[(ord(syllable) - 0xAC00) // 588])


def ends(syllable, t):
    final = _ENDINGS[(ord(syllable) - 0xAC00) % 28]
    if final == "ng":
        return t.endswith("ng")
    return bool(t and t[-1] in final)


def inner_boundary(ko, t):
    """Only use an internal syllable boundary that is actually supported in print."""
    if len(ko) != 3:
        return False
    return any(
        starts(ko[1], t[:i]) and ends(ko[1], t[:i]) and starts(ko[2], t[i:]) and ends(ko[2], t[i:])
        for i in range(2, len(t) - 1)
    )


def relation(ko, latin):
    if not re.fullmatch("[가-힣]{2,5}", ko):
        return 0
    tokens = [letters(x) for x in re.split(r"[\s,，]+", latin) if letters(x)]
    if len(tokens)==1 and re.fullmatch(r"[A-Za-z]{6,20}",latin):
        # The printed spelling may have no spaces at all. Test possible
        # boundaries internally. Do not add any characters to the output.
        word=tokens[0]
        choices=set()
        for family in _tail_surname_variants(ko) or ():
            if word.startswith(family):choices.add((family,word[len(family):]))
            if word.endswith(family):choices.add((family,word[:-len(family)]))
        scores=[relation(ko,f+" "+v)for f,v in choices if 2<=len(f) and len(v)>=3
                and starts(ko[1],v) and ends(ko[-1],v)]
        return scores[0] if len(scores)==1 else 0
    if len(tokens) < 2:
        return 0
    family = _tail_surname_variants(ko) or set()
    score = 0
    for surname, given in ((tokens[0], "".join(tokens[1:])), (tokens[-1], "".join(tokens[:-1]))):
        if len(surname) < 2 or len(given) < 2:
            continue
        first = starts(ko[1], given)
        last = ends(ko[-1], given)
        if surname in family:
            score = max(score, 3 + int(first) + int(last) + int(inner_boundary(ko, given)))
        elif len(surname) <= 6 and starts(ko[0], surname) and ends(ko[0], surname) and first and last:
            score = max(score, 2)
        elif (
            len(ko) == 3
            and ko[1] == ko[2]
            and 4 <= len(given) <= 12
            and len(given) % 2 == 0
            and given[: len(given) // 2] == given[len(given) // 2 :]
            and starts(ko[0], surname)
            and ends(ko[0], surname)
            and first
        ):
            score = max(score, 2)
    return score


def match(names, credit):
    """An edge must be the sole best choice in both directions. No order fallback."""
    if not names or len(credit) != len(names):
        return None
    matrix = [[relation(k, x[0]) for x in credit] for k in names]
    result = []
    for i, row in enumerate(matrix):
        score = max(row)
        if score < 2 or row.count(score) != 1:
            return None
        j = row.index(score)
        if any(r[j] >= score for k, r in enumerate(matrix) if i != k):
            return None
        result.append(j)
    if len(set(result)) != len(result):
        return None
    return result, matrix
