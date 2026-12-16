"""Exact issue and folio signals. Never use the PDF length as a page range."""

import re

if __package__:
    from .printed_sections import key, signals
else:
    from printed_sections import key, signals

VERSION = "printed_imprint_v1"
RULES = ("special_issue_year", "dated_issue_leaf", "masthead_doi", "erratum_imprint", "correction_folio")
_SPECIAL = re.compile(r"^(\d{1,4})\s+((20\d\d)년\s+[가-힣 ·]{2,40}특별호)$")
_LEAF = re.compile(r"^제\s*(\d{1,3})\s*호\s*[·⋅]\s*(20\d\d)년\s*(1[0-2]|[1-9])월$")
_MASTHEAD = re.compile(r"^(20\d\d),\s*Vol\.\s*(\d+),\s*No\.\s*(\d+),\s*pp\.\s*(\d+)-(\d+)\.?$")
_NOTICE = re.compile(
    r"^([가-힣 ]+?)\s+(\d+)권\s+(\d+)호\s*\((20\d\d)\.\s*\d{1,2}\)\s+"
    r"https?://doi\.org/10\.\d+/[-\w]+\.(\d{4})\.(\d+)\.(\d+)\.\d+$"
)
_CORRECTION = re.compile(r"^([A-Za-z .&-]+)\s+((20\d\d);(\d+):(\d+))$")


def attest(units, page, target):
    proof = {}
    for ch, entries in signals(units(page)[:8]).items():
        if key(target) in "".join(key(t) for _, t in entries):
            proof[ch] = [uid for uid, t in entries if key(target) in key(t) or key(target)[:8] in key(t)]
    if len(proof) >= 2:
        return proof


def special_year(pages, units):
    entries = []
    for n, text in sorted(pages.items()):
        heads = [s.strip() for s in text.splitlines() if s.strip()][:2]
        for s in heads:
            if m := _SPECIAL.fullmatch(s):
                entries.append((n, m[2], int(m[1]) - n, int(m[3])))
    if len(entries) < 2 or len({a[1:] for a in entries}) != 1 or len({a[0] for a in entries}) < 2:
        return
    controls = []
    for n, label, offset, year in entries:
        if proof := attest(units, n, label):
            controls.append({"page": n, "label": label, "folio": n + offset, "channels": proof})
    if len(controls) >= 2:
        return year, {
            "pages": [a["page"] for a in controls],
            "bands": controls,
            "special_type": "special_issue",
            "source": "repeated_dated_header",
            "exempt_fields": [],
        }


def reconcile(meta, pages, units, offer, disabled):
    def val(k):
        return (meta.get(k) or {}).get("value")

    front = pages.get(1, "")
    seq = [s.strip() for s in front.splitlines() if s.strip()]
    if not units or not seq:
        return
    if "special_issue_year" not in disabled and not val("year") and (hit := special_year(pages, units)):
        offer("special_issue_year", "year", hit[0], hit[1]["pages"][0], hit[1])
    if "dated_issue_leaf" not in disabled and len(seq) <= 10 and key(seq[0]) == "서평":
        stamps = [(s, _LEAF.fullmatch(s)) for s in seq if _LEAF.fullmatch(s)]
        if (
            len(stamps) == 1
            and "journal" in key(front)
            and len(key(val("journal"))) > 3
            and key(val("journal")) in key(front)
        ):
            stamp, m = stamps[0]
            support = attest(units, 1, stamp)
            if support and str(val("issue") or m[1]) == m[1] and str(val("year") or m[2]) == m[2]:
                for k, v in [("year", m[2]), ("issue", m[1])]:
                    if not val(k):
                        offer(
                            "dated_issue_leaf",
                            k,
                            int(v),
                            1,
                            {
                                "stamp": stamp,
                                "channels": support,
                                "special_type": "book_review",
                                "source": seq[0],
                                "exempt_fields": [],
                            },
                        )
    if "masthead_doi" not in disabled and not val("year"):
        for i, s in enumerate(seq[:10]):
            m = _MASTHEAD.fullmatch(s)
            if not m or (str(val("volume")), str(val("issue")), val("pages")) != (
                m[2],
                m[3],
                m[4] + "-" + m[5],
            ):
                continue
            doi = next(
                (
                    t
                    for t in seq[i + 1 : i + 3]
                    if re.fullmatch(
                        r"https?://doi\.org/10\.\d+/\w+\." + re.escape(".".join(m.groups()[:3])) + r"\.\d+", t
                    )
                ),
                None,
            )
            if doi and (channels := attest(units, 1, s)):
                offer("masthead_doi", "year", int(m[1]), 1, {"stamp": s, "doi": doi, "channels": channels})
                break
    if len(pages) != 1 or len(seq) < 4:
        return
    if (
        "erratum_imprint" not in disabled
        and "정오표" in seq[1:4]
        and any(s.startswith("Erratum") for s in seq[1:6])
    ):
        m = _NOTICE.fullmatch(seq[0])
        if (
            m
            and m.group(4, 2, 3) == m.group(5, 6, 7)
            and key(m[1]) == key(val("journal"))
            and re.fullmatch(r"-\s*\d+\s*-", seq[1])
            and (proof := attest(units, 1, seq[0]))
        ):
            for f, v in [("year", m[4]), ("volume", m[2]), ("issue", m[3])]:
                if str(val(f)) != v:
                    offer(
                        "erratum_imprint",
                        f,
                        int(v),
                        1,
                        {
                            "stamp": seq[0],
                            "channels": proof,
                            "special_type": "erratum",
                            "source": "정오표 / Erratum",
                            "exempt_fields": [],
                            "excluded": "citation to original article below the correction title",
                        },
                    )
    if "correction_folio" not in disabled and not val("pages") and seq[0] == "CORRECTION":
        m = _CORRECTION.fullmatch(seq[2])
        if (
            not m
            or key(m[1]) != key(val("journal"))
            or str(val("year")) != m[3]
            or str(val("volume")) != m[4]
            or not val("issue")
        ):
            return
        suffix = ".".join([m[3], m[4], str(val("issue")), m[5]])
        if re.fullmatch(r"https?://(?:dx\.)?doi\.org/10\.\d+/\w+\." + re.escape(suffix), seq[3]) and (
            proof := attest(units, 1, seq[2])
        ):
            offer(
                "correction_folio",
                "pages",
                m[5] + "-" + m[5],
                1,
                {
                    "stamp": seq[2],
                    "doi": seq[3],
                    "channels": proof,
                    "special_type": "correction",
                    "source": seq[0],
                    "exempt_fields": [],
                },
            )
