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

## 5. 扩展字段的 layout 区域适配

完整输出不再调用原始 `abstract_doc / issue_doc / refs_doc / frefs_doc / cspan_doc` 整段入口。每类字段先独立确定候选区域，再把候选文本交给底层内容语法解析；原 `metadata.json` 不作为这些字段的答案复制。

| 字段 | layout 模块 | 候选区与边界 | 内容语法 |
|---|---|---|---|
| abstract / abstract_en | `abstracts.py` | 首页或尾页摘要头、混合块内头、同栏正文、关键词/新节/文献区截停 | `_collect_abstract` 与渠道读法 |
| journal / journal_en / year / volume / issue / pages | `masthead.py` | 首页刊头、跨页页眉页脚、DOI 区、连续印刷页码序列 | `issue.extract`、DOI 和页码推断 |
| references | `references.py` | 文献节头与条目密度确定页区间，首栏起点、跨页 head/tail 覆盖检查 | `_blocks_to_entries`、条目字段抽取与校验 |
| footnote_refs | `references.py` | 非文献页的页底脚注块、混合块脚注成员、编号与跨页续注 | `_fnote_collect`、条目字段抽取与去重 |
| citation_spans | `citations.py` | 排除文献区、页眉页脚和脚注后的正文块 | 引文句识别、参考文献回链 |

扩展结果的 `metadata_audit.json` 是临时工作区 sidecar 的副本（`extended.py` 仅在工作区已有该 sidecar 时复制），实际落盘按分支区分：

- `references.py:extract_footnotes/extract_references` 落 `footnote_refs`/`references` 逐条审计（`num/uid/page/basis/ch_agree/review_comment`）、`footnote_dups`、`layout_footnote_region`（`entry_count/per_page/candidate_blocks/region_excluded_ref_pages/dup_alarm`）、`layout_reference_region`（`entry_count/region_pages/candidate_blocks/candidate_entries/non_reference_filtered`）；`non_reference_filtered` 是语法有效性过滤数，不是去重数。
- `citations.py:extract_citations` 有书目时落 `cspan`（`entry_count/duplicates_removed/num_mode/kind_dist/conf_dist/body_blocks/excluded_ref_pages`），`duplicates_removed` 是按“页＋句子＋引文文本”去重数；无 `references` 时提前返回，只写 `citation_spans=[]`，不产生 `cspan` 键。
- 摘要只写 `metadata.json` 的 `abstract`/`abstract_en` 字段：至少含 `value` 与 `confidence{level,source}`；显式头/尾页路径另有 `page/box/from_tail/uid_head/body_uids`，英文回退韩文时另有 `fallback_from`。`metadata_audit.json` 没有展开后的 `abstract`/`abstract_en` 候选键，`uid_head/body_uids/fallback_from` 只存在于字段 `confidence`。
- 刊源 `masthead.py:extract_masthead` 返回含 `journal_candidates`/`issue_candidates`/`volume_candidates`/`pages_candidates`/`tongkwan`/`layout_candidate_count`/`layout_page_series` 等的 audit，但 `extended.py:complete_metadata` 只取返回的字段结果、不把该 audit 写入 sidecar；展开产物没有这些刊源候选键，候选票数与页序列不在落盘字段，字段侧只保留最终值及 `confidence{level,source}`。
- `save_audit` 每次写盘补 `generated` 时间戳；原 `out/<doc>/metadata_audit.json` 中的 `abstract`/`abstract_en`/`issue` 段来自原整段入口，不能当作 layoutx 展开候选审计。

候选区未命中与内容语法未产出是两类不同问题：用 `candidate_blocks/candidate_entries/region_pages` 等区分“区域空”与“条目空”，覆盖率比较时不得混为一个“字段为空”。

精确率闸门：参考文献只按条目数选择渠道读法，随后合并而非替换其他读法；规范化去重后排除投稿信息、摘要、关键词和管理信息。页眉不参与脚注，页脚/页码候选还须经刊名形态和跨页重复检查。引文按“页＋句子＋引文文本”去重，同一句中的不同引文仍分别保留；审计中的 `duplicates_removed` 与 `non_reference_filtered` 分别记录去重和污染过滤数量。

## 6. 置信度与弃权

- 每个字段输出 `value + confidence + evidence`；作者补捞项额外带 `_parser`、`_confidence`、`evidence.channel_votes`。
- `abstain=true` 当且仅当最终没有任何作者且画像未覆盖/证据不足；`abstain_reason=no_author_evidence`。
- 弃权率由 `compare.py` 输出的 diff 中 `abstain` 字段统计；弃权样本的错误率以同一样本的字段级 `new_worse` 作为可测代理（无全量人工真值，不外推人工准确率）。
- 上层可选人工队列 / LLM 兜底，默认路径不调用；`compare.py --manual <file>` 显式载入人工裁定，`'-'` 表示不载入。

## 7. 复现与回滚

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

## 8. 实测结果

双库全量重跑结果、剩余 8 项退化与弃权测量见 `GENERALIZATION_REPORT.md`。
摘要（v13）：已知 30 篇漏抽回归集里 19 篇原文证据可核的样本，作者正确覆盖率两库均为 **100%**；11 篇旧值为噪音的样本标不确定、不计分。双库诊断 `new_worse` 为 0，但不作为验收依据。详见 `GENERALIZATION_REPORT.md`。
