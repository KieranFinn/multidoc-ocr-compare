"""Adapter for previously accepted physical readers. Never request the old record."""

from .observation import identity

PUBLIC = (
    "title",
    "title_en",
    "authors",
    "affiliations",
    "abstract",
    "abstract_en",
    "keywords",
    "keywords_en",
)
CONTEXT = PUBLIC + ("abstain", "abstain_reason", "layout")


def fields(meta):
    return {k: meta[k] for k in CONTEXT if k in meta}


def existing(meta, pdf, source, page, pages, disabled=()):
    from printed import physical_alternatives as pa
    from printed import print_choice as pc

    from . import providers as recovery

    base = fields(meta)

    def units(n):
        return page(n)["unified"]

    def size(n):
        return page(n)["w"], page(n)["h"]

    article = pc.Article(pdf, units, pa.extract(pdf, pages, units), size)
    _, chosen, audit = pc.decide(base, article, recovery.PROVIDERS, disabled=disabled)
    edits = {}
    for f in sorted(set(chosen) | set(base)):
        if base.get(f) == chosen.get(f):
            continue
        rules = [r for r in audit["decisions"] if f in r["fields"] and r["choice"] == "B"]
        if not (rules and chosen[f] and f in PUBLIC):
            raise ValueError("unattributed inherited change")
        edits[f] = dict(
            before=base.get(f),
            after=chosen[f],
            reason="existing_recovery",
            evidence=dict(rules=rules),
            switch=",".join(r["rule"] for r in rules),
        )
    return dict(source=source, edits=edits, offers=[], version=recovery.VERSION)


def merge(base, prev, following):
    """Keep the original value and every intermediate reading. Validate each transition."""
    combined = dict(prev)
    for f, edit in following.items():
        if f not in PUBLIC:
            raise ValueError("outside allowed field set")
        old = prev.get(f)
        before = old["after"] if old else base.get(f)
        if identity(edit["before"]) != identity(before) or not edit["after"]:
            raise ValueError("bad edit chain")
        layer = dict(edit)
        if old:
            previous = old.get("previous", [])
            last = {k: v for k, v in old.items() if k != "previous"}
            if previous:
                last["before"] = previous[-1]["after"]
            previous = previous + [last]
            # 'following' may be a chain in its own right, e.g. a local
            # spelling repair followed by a paragraph boundary correction.
            layer.update(previous=previous + edit.get("previous", []), before=old["before"])
        combined[f] = layer
    return combined


def preview(base, edits):
    return {**base, **{k: v["after"] for k, v in edits.items()}}
