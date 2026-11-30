# -*- coding: utf-8 -*-
"""弃权率与弃权样本错误率（以字段级 new_worse 作可测代理）。"""
import argparse
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def summarize(path):
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    groups = {False: [], True: []}
    for r in rows:
        groups[bool(r.get("abstain"))].append(r)
    out = {"diff": os.path.basename(path), "total": len(rows), "abstain": len(groups[True]),
           "abstain_rate": round(len(groups[True]) / max(1, len(rows)), 4)}
    for flag, name in ((True, "abstained"), (False, "answered")):
        subset = groups[flag]
        field_worse = sum(1 for r in subset for v in r.get("fields", {}).values()
                          if v.get("assessment") == "new_worse")
        doc_worse = sum(1 for r in subset if r.get("category") == "新版更差")
        out[name] = {"docs": len(subset), "field_new_worse": field_worse,
                     "field_error_proxy": round(field_worse / max(1, len(subset) * 6), 4),
                     "doc_new_worse": doc_worse}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("diffs", nargs="+")
    args = ap.parse_args()
    print(json.dumps([summarize(p) for p in args.diffs], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
