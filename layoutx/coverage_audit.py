# -*- coding: utf-8 -*-
"""作者字段正确覆盖率审计（真值集驱动，不看 new_worse）。"""
import argparse
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))


def norm_name(s):
    return re.sub(r"\s+", "", re.sub(r"\([^)]*\)", "", str(s or ""))).lower()


def audit(truth_path, new_root, verbose=False, dataset=None):
    rows = [json.loads(x) for x in open(truth_path, encoding="utf-8") if x.strip()]
    if dataset:
        rows = [r for r in rows if r.get("dataset") == dataset]
    rows = [r for r in rows if r.get("status", "valid") == "valid"]
    ok, miss, partial = [], [], []
    for row in rows:
        meta_path = os.path.join(new_root, str(row["doc"]), "metadata.json")
        if not os.path.exists(meta_path):
            miss.append((row["doc"], "no_output"))
            continue
        meta = json.load(open(meta_path, encoding="utf-8"))
        got = {norm_name(a.get("name")) for a in (meta.get("authors") or []) if a.get("name")}
        want = {norm_name(n) for n in row["names"]}
        if want <= got:
            ok.append(row["doc"])
        elif got & want:
            partial.append((row["doc"], sorted(want - got)))
        else:
            miss.append((row["doc"], sorted(want)))
    out = {"truth": len(rows), "correct": len(ok), "partial": len(partial), "miss": len(miss),
           "coverage": round(len(ok) / max(1, len(rows)), 4)}
    if verbose:
        out.update({"correct_docs": ok, "partial": partial, "miss": miss})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", default=os.path.join(HERE, "truth", "authors_regression_v1.jsonl"))
    ap.add_argument("new_root")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--dataset", choices=("1124", "kci11"))
    args = ap.parse_args()
    print(json.dumps(audit(args.truth, args.new_root, args.verbose, args.dataset),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
