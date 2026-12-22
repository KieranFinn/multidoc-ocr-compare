"""Strict transport for model replies. No network, callbacks or files."""

from __future__ import annotations

import json

from .apply import require


def _unique(pairs):
    d = {}
    for k, v in pairs:
        require(k not in d, "repeated member")
        d[k] = v
    return d


def _invalid(v):
    raise ValueError("only integers are valid in response locations")


def decode(data, max_bytes):
    """Accept an unambiguous UTF-8 object; local evidence still drives validation."""
    require(type(data) in (str, bytes) and 0 < len(data) <= max_bytes, "invalid payload")
    if type(data) is str:
        require(len(data.encode("utf-8")) <= max_bytes, "oversize")
    else:
        data = data.decode("utf-8")
    reply = json.loads(data, object_pairs_hook=_unique, parse_constant=_invalid, parse_float=_invalid)
    # Also reject unpaired surrogate code points escaped in the JSON.
    json.dumps(reply, ensure_ascii=False, allow_nan=False).encode("utf-8")
    require(type(reply) is dict and type(reply.get("answers")) is dict, "missing answers")
    rel = reply.get("relations", [])
    require(
        type(rel) is list
        and len(rel) <= 100
        and all(type(t) is dict and set(t) == {"author", "aff_indices", "evidence"} for t in rel),
        "relation shape",
    )
    require(not rel or "AFFILIATION" in reply["answers"], "orphan relation")
    ref = reply["answers"].get("REFERENCE")
    if type(ref) is dict and "edits" in ref:
        require(
            type(ref["edits"]) is list
            and all(
                type(e) is dict
                and type(e.get("op")) is str
                and e["op"] in ("set", "split", "drop", "insert", "excise")
                for e in ref["edits"]
            ),
            "unsupported edit",
        )
    return reply
