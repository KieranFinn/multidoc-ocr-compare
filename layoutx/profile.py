# -*- coding: utf-8 -*-
"""版面画像（layout profile）：只做文档自描述，不做字段抽取。

设计约束：
- 全部几何量以页面宽/高或标题框为分母，没有绝对像素阈值；
- 连续特征 + 离散标签同时输出，供策略分派与弃权判定使用；
- 只读 <root>/<doc>/unified/page_*.json 与 <root>/<doc>/merged/page_0.json，
  不依赖 LLM、网络或任何跨篇状态；单篇复杂度 O(页面数)。

阈值在本文件顶部集中登记（PROFILE_RULES），每条含适用画像/证据/引入原因。
"""
import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.dirname(HERE)
if __package__:
    from .fingerprint import configure as configure_fingerprint, title_candidate, clean, margin
else:
    sys.path.insert(0, HERE)
    from fingerprint import configure as configure_fingerprint, title_candidate, clean, margin

ROOT = os.path.join(PIPE, "out")


def configure(root=None):
    """同步本模块与 fingerprint 的数据根；只在入口/单篇入口设一次。"""
    global ROOT
    if root:
        ROOT = os.path.abspath(root)
    configure_fingerprint(ROOT)
    return ROOT

RULES_VERSION = "profile-v1"

# 规则登记表：id -> (适用画像, 证据来源, 引入原因)
PROFILE_RULES = {
    "P01": ("所有版面", "unified 标题框 / 页宽页高",
            "题名位置与尺寸用相对量描述，替代单一数据集调出的绝对 y 阈值"),
    "P02": ("所有署名版面", "unified 标题框下方块的 box 与文本形态",
            "署名块数量/形状决定后续用单人还是多人解析器"),
    "P03": ("所有署名版面", "unified main_text 中的标点、星标、拉丁名、机构词",
            "把署名写法分为六类，避免一套阈值通吃"),
    "P04": ("所有版面", "merged page_0 各渠道块",
            "跨渠道一致率用于弃权判定：证据不重合时不应硬出结果"),
    "P05": ("所有版面", "unified 正文块宽度相对页宽",
            "分栏影响署名区与题名区的相对位置"),
    "P06": ("所有版面", "unified / merged 文本中的 ISSN、摘要头、关键词头",
            "ISSN 与摘要/关键词位置是 1124 与 KCI11_17 的已知差异"),
}

MID = "[·•⋅․・∙]"
STYLE_PATTERNS = [
    ("pipe_sep", re.compile(r"[|｜┃]")),
    ("star_sup", re.compile(r"[*†‡¹²³⁴⁵⁶⁷⁸⁹]|<sup>|<\s*sup\s*>|\$\s*\^")),
    ("roman_name", re.compile(r"(?:^|[\s,，])([A-Z][A-Za-z'.-]{1,30})\s*,\s*([A-Z][A-Za-z' .-]{1,50})")),
    ("dot_joined", re.compile(MID)),
    ("org_inline", re.compile(r"대학교|대학원|대학|연구소|연구원|학과|학부|센터|협회"
                              r"|University|College|Institute|Department")),
    ("pure_hangul", re.compile(r"^(?:(?:[가-힣]{1,5}\s*){1,6})$")),
]
ORG_RE = STYLE_PATTERNS[-2][1]
STYLE_NAMES = [name for name, _ in STYLE_PATTERNS]


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def pages(root, doc):
    folder = os.path.join(root, doc, "unified")
    if not os.path.isdir(folder):
        return []
    names = [n for n in os.listdir(folder) if re.fullmatch(r"page_\d+\.json", n)]
    return [load(os.path.join(folder, n)) for n in sorted(names, key=lambda n: int(n[5:-5]))]


def norm(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    s = re.sub(r"\$\s*\^\s*\{[^}]*\}\s*\$", "*", s)
    return re.sub(r"\s+", "", s).lower()


def tokens(s):
    return {t for t in re.findall(r"[가-힣]{2,}|[A-Za-z]{3,}", norm(s)) if len(t) >= 2}


def classify_style(line):
    """P03：按文本形态给一条署名行打写法标签；可多标签，未知写入 unknown。"""
    s = clean(line or "")
    styles = [name for name, pat in STYLE_PATTERNS if pat.search(s)]
    if not styles:
        return ["unknown"]
    # 机构与纯韩文同时出现时，机构写法更具体，保留两者供分派器判断。
    return styles


def title_features(p0, title, h, w):
    if not title:
        return {"title_y_top": None, "title_y_bottom": None, "title_h": None,
                "title_w": None, "title_x_center": None, "title_type": None}
    x1, y1, x2, y2 = title["box"]
    return {"title_y_top": y1 / h, "title_y_bottom": y2 / h, "title_h": (y2 - y1) / h,
            "title_w": (x2 - x1) / w, "title_x_center": ((x1 + x2) / 2) / w,
            "title_type": title.get("type")}


def byline_features(p0, title, h, w):
    if not title:
        return {"byline_count": 0, "byline_shape": "none", "byline_gap": None,
                "byline_width_median": None, "byline_styles": [], "byline_lines": []}
    tb = title["box"][3]
    th = max(1.0, title["box"][3] - title["box"][1])
    cand = []
    for u in p0.get("unified") or []:
        if margin(u) or u.get("type") not in ("Text", "Section-header", "Footnote"):
            continue
        text = clean(u.get("main_text"))
        x1, y1, x2, y2 = u["box"]
        if not text or y1 < tb - 0.05 * th or y1 > h:
            continue
        if len(text) > 200 or "@" in text or re.match(r"^(?:Abstract|요약|초록|주제어|키워드)\b", text, re.I):
            continue
        cand.append((u, text, y1))
    cand.sort(key=lambda z: z[2])
    # 只保留标题下方紧邻的一段（相对标题高度 <= 1.5），不把正文首段算作署名。
    zone = [z for z in cand if 0 <= z[2] - tb <= 1.5 * th]
    if not zone:
        return {"byline_count": 0, "byline_shape": "none", "byline_gap": None,
                "byline_width_median": None, "byline_styles": [], "byline_lines": []}
    widths = [(u["box"][2] - u["box"][0]) / w for u, _, _ in zone]
    styles = sorted({s for _, text, _ in zone for s in classify_style(text)})
    narrow = sum(x < .5 for x in widths)
    if len(zone) >= 3 and narrow >= 2:
        shape = "grid"
    elif len(zone) == 1:
        shape = "single"
    else:
        shape = "multi"
    return {"byline_count": len(zone), "byline_shape": shape,
            "byline_gap": (zone[0][2] - tb) / th,
            "byline_width_median": sorted(widths)[len(widths) // 2],
            "byline_styles": styles,
            "byline_lines": [{"text": text[:120], "box": u["box"], "type": u.get("type")}
                             for u, text, _ in zone[:6]]}


def channel_features(root, doc, title_text):
    path = os.path.join(root, doc, "merged", "page_0.json")
    if not os.path.exists(path):
        return {"channel_count": 0, "title_agreement": 0.0, "channel_agreement": "low",
                "channels": []}
    raw = load(path)
    channels = raw.get("channels") or {}
    want = tokens(title_text)
    votes = []
    for ch, blocks in channels.items():
        text = " ".join(b.get("text") or "" for b in blocks)
        got = tokens(text)
        votes.append(len(want & got) / max(1, len(want)))
    avg = sum(votes) / max(1, len(votes))
    label = "high" if avg >= .7 else "mid" if avg >= .35 else "low"
    return {"channel_count": len(channels), "title_agreement": round(avg, 3),
            "channel_agreement": label, "channels": sorted(channels)}


def layout_features(p0):
    h, w = float(p0.get("h") or 1), float(p0.get("w") or 1)
    body = [u for u in p0.get("unified") or []
            if not margin(u) and (u.get("box") or [0, 0, 0, 0])[1] > .5 * h]
    widths = [(u["box"][2] - u["box"][0]) / w for u in body if len(u.get("box") or []) == 4]
    narrow = sum(x < .55 for x in widths)
    cols = 2 if len(widths) >= 2 and narrow >= 2 else 1
    return {"columns": cols, "body_width_median": sorted(widths)[len(widths) // 2] if widths else None}


def text_position_features(pages_):
    heads = {"abstract": re.compile(r"^\s*(?:<[^>]+>\s*)*(?:요약|국문\s*요약|초록|abstract|summary)\b", re.I),
             "keywords": re.compile(r"^\s*(?:<[^>]+>\s*)*(?:주제어|키워드|핵심어|keywords?)\s*[:：]", re.I)}
    out = {}
    for key, pat in heads.items():
        pos = []
        for pi, p in enumerate(pages_):
            h = float(p.get("h") or 1)
            for u in p.get("unified") or []:
                if pat.search(clean(u.get("main_text"))):
                    pos.append({"page": pi + 1, "y": (u["box"][1] / h)})
        out[key + "_first"] = pos[0] if pos else None
        out[key + "_count"] = len(pos)
    text = " ".join(clean(u.get("main_text")) for p in pages_ for u in p.get("unified") or [])
    out["issn"] = bool(re.search(r"\bISSN\b", text, re.I))
    return out


def compute_profile(root, doc):
    """P01-P06：返回一个 doc 的画像；几何特征全部为相对量。"""
    configure(root)
    ps = pages(root, doc)
    if not ps:
        return {"doc": doc, "error": "no unified pages"}
    p0 = ps[0]
    h, w = float(p0.get("h") or 1), float(p0.get("w") or 1)
    title = title_candidate(p0)
    feats = title_features(p0, title, h, w)
    feats.update(byline_features(p0, title, h, w))
    feats.update(layout_features(p0))
    feats.update(text_position_features(ps))
    chan = channel_features(root, doc, (title or {}).get("main_text") or "")
    feats.update({k: v for k, v in chan.items() if k != "channels"})
    ty = feats["title_y_top"]
    labels = {
        "title_zone": "top" if ty is not None and ty < .2 else "upper" if ty is not None and ty < .4 else "mid",
        "byline_shape": feats["byline_shape"],
        "signature_styles": feats["byline_styles"] or ["none"],
        "columns": "%dcol" % feats["columns"],
        "channel_agreement": feats["channel_agreement"],
        "issn": "issn" if feats["issn"] else "noissn",
        "abstract_pos": "first" if feats["abstract_first"] else "none",
        "keyword_pos": "first" if feats["keywords_first"] else "none",
    }
    return {"doc": doc, "features": feats, "labels": labels,
            "evidence": {"title": (title or {}).get("main_text", "")[:160],
                         "bylines": feats["byline_lines"]}}


def profile_summary(records):
    stats = {"total": len(records), "errors": 0}
    counters = collections.Counter()
    for r in records:
        if r.get("error"):
            stats["errors"] += 1
            continue
        for key, value in r["labels"].items():
            for v in (value if isinstance(value, list) else [value]):
                counters[(key, v)] += 1
    stats["labels"] = {key: dict(sorted((v, n) for (k, v), n in counters.items() if k == key))
                       for key in sorted({k for k, _ in counters})}
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--out", default=os.path.join(HERE, "profiles.jsonl"))
    ap.add_argument("--summary", default=os.path.join(HERE, "profile_summary.json"))
    args = ap.parse_args()
    configure(args.root)
    docs = sorted(n for n in os.listdir(ROOT) if not n.startswith("_")
                  and os.path.isfile(os.path.join(ROOT, n, "unified", "page_0.json")))
    records = []
    for i, doc in enumerate(docs, 1):
        try:
            records.append(compute_profile(ROOT, doc))
        except Exception as e:  # 画像失败要显式记账，不静默跳过
            records.append({"doc": doc, "error": "%s: %s" % (type(e).__name__, e)})
        if i % 100 == 0:
            print("profiled", i, file=sys.stderr)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    summary = profile_summary(records)
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
