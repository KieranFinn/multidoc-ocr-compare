"""Field changes, reversible without invoking either reader again."""
from copy import deepcopy

from .bridge import PUBLIC,fields,preview
from .observation import identity


def check_value(key,value):
    if key not in PUBLIC:raise ValueError("outside field scope")
    if key in ("title","title_en","abstract","abstract_en"):
        if not isinstance(value,dict) or not isinstance(value.get("value"),str) or not value["value"].strip():
            raise ValueError("empty or invalid text")
    elif not isinstance(value,list) or not value:
        raise ValueError("empty or invalid list")


def lineage(change,disabled,allowed):
    """Check the net operation and every intermediate source separately.
    The public before-value is always the original, including on a three-step edit.
    """
    edits=change["edits"]
    reconciled=change["reconciled"]
    if set(edits).intersection(reconciled):raise ValueError("change also listed as no-op")
    used={}
    for field,item in (edits|reconciled).items():
        previous=item.get("previous",[])
        current=item["before"]
        if (item["after"]==current)!=(field in reconciled):raise ValueError("invalid net change")
        for index,step in enumerate(previous+[item]):
            if index<len(previous) and ("previous" in step or step["before"]!=current):
                raise ValueError("broken chain")
            after=step["after"]
            check_value(field,after)
            if current==after or not step["evidence"]or not step["reason"]:
                raise ValueError("unverified transition")
            method=step["switch"]
            if step["reason"]=="existing_recovery":
                if index!=0 or not change["inherited"]or not step["evidence"].get("rules"):
                    raise ValueError("unexpected inherited reading")
            else:
                if method not in allowed or method in disabled:
                    raise ValueError("unsupported or disabled reading")
                used.setdefault(method,[]).append(field)
            current=after
    return {name:sorted(set(keys))for name,keys in used.items()}


def seal(record,allowed,attempted):
    used=lineage(record,set(record["disabled"]),allowed)
    record["features"]={
        name:dict(status="accepted",fields=used[name]) if name in used else
        dict(status="disabled" if name in record["disabled"] else
             "no_change" if name in attempted else "not_reached")
        for name in allowed
    }
    return dict(record,signature=identity(record))


def apply_checked(base,change,reverse,source,readings,version,allowed):
    payload = {k: v for k, v in change.items() if k != "signature"}
    if identity(payload) != change.get("signature"):
        raise ValueError("damaged decision")
    if change.get("version") != version:
        raise ValueError("wrong engine version")
    if source != change["source"] or readings != change["readings"]:
        raise ValueError("wrong source")
    off=set(change["disabled"])
    if off.difference(allowed):raise ValueError("unknown disabled feature")
    used=lineage(change,off,allowed)
    declared={name:v["fields"]for name,v in change["features"].items()if v["status"]=="accepted"}
    if declared!=used or set(change["features"])!=set(allowed):raise ValueError("inconsistent features")
    meta=fields(base)
    if identity(meta) not in (change["input"],change["output"]):
        raise ValueError("changed context")
    # Validate the entire operation before making a copy, including unchanged
    # reconciliations. Detect stale input on either direction of the round trip.
    first=dict(meta)
    for key,e in (change["edits"]|change["reconciled"]).items():
        if key not in meta:raise ValueError("not a complete input")
        first[key]=e["before"]
    target=preview(first,change["edits"])
    if identity(first)!=change["input"] or identity(target)!=change["output"]:
        raise ValueError("unverified endpoints")
    chosen=first if reverse else target
    return deepcopy({**base,**chosen})
