# 版面画像说明书（layout profile）

> 规则版本：`profile-v1` / `signature-v3`。本文件描述画像维度、每种署名写法的解析策略、证据要求与实测分布。
> 画像只描述文档自身，不做字段抽取；策略分派发生在通用抽取无结果时，保证 1124 主路径零退化。

## 1. 设计原则

1. **相对量**：所有几何特征以页宽 `w`、页高 `h` 或标题框高度 `th` 为分母；没有绝对像素阈值。
2. **画像驱动**：连续特征（比例、块数、渠道支持率）+ 离散标签（title_zone / byline_shape / signature_styles / columns / channel_agreement / issn / abstract_pos / keyword_pos）。
3. **证据优先**：每个 parser 必须给出 `evidence`（原文行、框坐标、跨渠道票数）；票数不足直接弃权，不硬出结果。
4. **可回滚**：规则注册表 `profile.PROFILE_RULES` / `signature.RULES` 标注适用画像、证据来源、引入原因；抽取入口支持 `--disable-signature-rules` 单独关闭某条规则做 A/B。

## 2. 画像维度

| 维度 | 类型 | 计算 | 证据 | 用途 | 规则 |
|---|---|---|---|---|---|
| title_y_top / bottom / h / w / x_center | 连续 | 标题框坐标 ÷ 页高/页宽 | unified 标题框 | 替代写死的 y 阈值 | P01 |
| byline_count / byline_gap / width_median | 连续 | 标题下方 `1.5*th` 内块数与间距 | unified 框坐标 | 判断署名区是否存在 | P02 |
| byline_shape | 离散 | none/single/multi/grid（窄块数） | 同上 | 分派单人/多人解析器 | P02 |
| signature_styles | 离散集合 | pipe/star/roman/dot/org/pure/unknown | 行文本形态 | 选择具体 parser | P03 |
| channel_count / title_agreement | 连续+离散 | 标题词在各渠道的重合率 | merged page_0 | 置信度与弃权 | P04 |
| columns / body_width_median | 离散+连续 | 正文块宽度 < .55w 的块数 | unified 正文块 | 解释双栏版面署名位置 | P05 |
| issn / abstract_pos / keyword_pos | 离散 | 文本头与 ISSN 标记 | 全页文本 | 区分两数据集体例 | P06 |

## 3. 双数据集画像分布（实测）

同一份 `profile-v1` 分别扫 1124（953 篇）与 KCI11_17（826 篇）：

| 标签 | 1124 | KCI11_17 | 差异说明 |
|---|---:|---:|---|
| title_zone=upper | 103 | 537 | KCI11_17 题名明显更靠下，旧的 `.45*h` 上限不适配 |
| columns=2col | 373 | 499 | 双栏更多 |
| issn | 76 | 238 | ISSN 题名内联更常见 |
| signature_styles=roman_name | 6 | 60 | 拉丁署名行是主要退化来源 |
| signature_styles=pipe_sep | 0 | 28 | 竖线 `人名 | 机构 职称` 只出现在 KCI11_17 |
| signature_styles=star_sup | 364 | 512 | 星标/上标更常见 |
| channel_agreement=low | 234 | 175 | 弃权判定需要按篇而非按库固定 |

分布证明画像能区分两库；阈值不针对任一库单独调参。

## 4. 署名写法与解析策略

| 写法（画像标签） | parser | 典型原文形态 | 证据 | 引入原因 |
|---|---|---|---|---|
| 竖线分隔（pipe_sep） | `pipe_sep` | `人名 | 机构 职称` | 竖线两侧文本 + 框坐标 + 机构词 | 主路径的 byline_structure 不认竖线 |
| 拉丁姓+星标/中点（roman_name+star_sup） | `roman_star` | `Surname, Given*⋅Surname2, Given2**` | 逗号形态 + 星标 + 中点 | 韩文名切分器无法处理罗马名 |
| 无逗号拉丁名（roman_name） | `roman_plain` | `Surname Given*` | 两词专名 + 跨渠道票数 ≥2 | -spacing 星标 OCR 变体 |
| 韩文名+括号机构（org_inline） | `org_paren` | `人名(大学 职称)`、多个并列 | 括号内含机构词 + 票数 | 机构在括号内而非独立行 |
| 韩文名+星标/上标（star_sup） | `star_korean` | `人名 $ ^{*}$`、`人名**` | 星标结构证据 | LaTeX 上标被主路径漏掉 |
| 韩文名中点并列（dot_joined） | `dot_korean` | `人名·人名**` | 中点 + 两侧韩文名 | 防止整行被当一个姓名 |
| 角色前缀+分写名（spaced_role） | `spaced_role` | `주 저자 백 재 봉` | 角色词 + 单字韩文序列 | 空格切词后无法拼回姓名 |
| 多名分写+尾星标（star_sup） | `spaced_star_multi` | `하 정 묵   이 계 훈   문 광 수†` | 2+ 空格分组 + 组内单字韩文 | 三人名按空格组切分，不粘成一人 |
| 逐字分写+尾星标（star_sup） | `spaced_syllables_star` | `이 현 주 정 민 섭 신 지 선†` | 等长音节组 + 尾星标 | 无分隔的多名分写按等长组切分 |
| 括号异体名+星标 | `paren_roman_star` | `곽령(郭玲)  ^{••}  · 장석(張碩)  ^{•••}` | 中点切分 + 异体名括号 + 上标 | 括号内不是机构而是中文/罗马异体名 |
| 姓名+空格+机构缩写 | `name_space_org` | `이용호 국회방송` / `나정원 서울평양뉴스` | 短行 + 机构后缀词 | 机构用缩写/行业名，不含完整大学名称 |
| 纯韩文名（pure_hangul） | `pure_korean` | 2–5 韩文音节 | 高渠道一致率 | 低置信补捞，证据不足时弃权 |

## 5. 置信度与弃权

- 每个字段输出 `value + confidence + evidence`；作者补捞项额外带 `_parser`、`_confidence`、`evidence.channel_votes`。
- `abstain=true` 当且仅当最终没有任何作者且画像未覆盖/证据不足；`abstain_reason=no_author_evidence`。
- 弃权率由 `compare.py` 输出的 diff 中 `abstain` 字段统计；弃权样本的错误率以同一样本的字段级 `new_worse` 作为可测代理（无全量人工真值，不外推人工准确率）。
- 上层可选人工队列 / LLM 兜底，默认路径不调用；`compare.py --manual <file>` 显式载入人工裁定，`'-'` 表示不载入。

## 6. 复现与回滚

```bash
# 画像分布
python layoutx/profile.py --root <out目录> --out <profiles.jsonl> --summary <profile_summary.json>

# 双库全量（互不覆盖）
python layoutx/fingerprint.py --root <out目录> --out <fingerprints.jsonl> --clusters <clusters.json>
python layoutx/extract.py --root <out目录> --out <new目录> --fingerprints <fingerprints.jsonl> --clusters <clusters.json>
python layoutx/compare.py --root <out目录> --new <new目录> --manual - --diff <diff.jsonl> --summary <summary.json>

# A/B 关闭单条规则
python layoutx/extract.py ... --disable-signature-rules pipe_sep roman_star
```

回滚条件：任一数据集 doc 级或字段级 `new_worse` 增加，立即用 `--disable-signature-rules` 关闭对应 parser 并重跑；不接受"总体变好"。

## 7. 实测结果

双库全量重跑结果、剩余 8 项退化与弃权测量见 `GENERALIZATION_REPORT.md`。
摘要（v13）：已知 30 篇漏抽回归集里 19 篇原文证据可核的样本，作者正确覆盖率两库均为 **100%**；11 篇旧值为噪音的样本标不确定、不计分。双库诊断 `new_worse` 为 0，但不作为验收依据。详见 `GENERALIZATION_REPORT.md`。
