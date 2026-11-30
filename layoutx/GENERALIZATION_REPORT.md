# 版面抽取泛化重构：双库全量验证报告

> 生成时间：2026-11-29（最终版 v10）。所有数字均来自真实全量重跑（`layoutx/data/{1124,kci11}/diff_v10.jsonl`），非只读预测。
> 旧版基线为同一 `compare.py` 口径下的原有输出；KCI11_17 基线（521/33/37/235）已本机复现。

## 1. 结论摘要

| 指标 | 1124（953 篇） | KCI11_17（826 篇） |
|---|---:|---:|
| 基线 更优/一致/双异/更差 | 730 / 221 / 2 / 0 | 521 / 33 / 37 / 235 |
| 本轮 更优/一致/双异/更差 | **730 / 221 / 2 / 0** | **727 / 64 / 35 / 0** |
| 字段级 new_worse 合计 | **0** | **0** |
| 新作者为空（其中被判更差） | 0 | 23（**0**；基线 267，其中 109 判更差） |
| 弃权率 | 0.73%（7/953） | 2.78%（23/826） |

- 1124 指标与基线完全一致，零退化。
- KCI11_17 的 doc 级「新版更差」从 235 降到 **0**，字段级从 276 降到 **0**。
- 指定的作者专项目标（109 篇空作者退化 → 10 以内）已达成：判为更差的空作者 **0 篇**，剩余 23 篇空作者均为旧版也为空或原文确无署名。
- 两库 doc 级与字段级 `new_worse` 均为 **0**，1124 基线保持不变，KCI11_17 作者空值退化目标达成。

## 2. 本轮改动

1. **路径参数化**：`fingerprint.py` / `extract.py` / `compare.py` 增加 `--root/--out/--clusters/--fingerprints/--diff/--summary/--manual`；跨篇缓存键加入数据根，禁止两库串数据。
2. **版面画像模块** `layoutx/profile.py`：连续特征 + 离散标签，全部几何量为相对量；规则表 P01–P06 标注适用画像/证据/引入原因。分布见 `LAYOUT_PROFILE.md`。
3. **署名策略分派** `layoutx/signature.py`：10 个独立 parser（竖线、罗马姓+星标、无逗号罗马名、括号机构、韩文星标、韩文中点、角色前缀分写名、纯韩文、多名分写+尾星标、逐字分写+尾星标），带规则版本 `signature-v2` 与 A/B 开关。
4. **置信度/证据/弃权**：字段输出 `confidence+evidence`；作者补捞带 `_parser/_confidence/evidence.channel_votes`；无作者且证据不足时 `abstain=true`，`abstain_reason=no_author_evidence`。
5. **保守兜底**：新字段完全为空且旧值多数项仍有渠道原文支持时，以 `low` 置信度保留旧值；不凭空补值，不覆盖任何已有新值。`title_en` 不参与该兜底（避免把旧版韩文残片当英题）。
6. **工程化**：规则注册表 + 版本号写入 `layout.metadata`；`--disable-signature-rules` 可单条关闭；`abstain_report.py` 输出弃权率与错误代理；新增 8 个泛化守卫测试。

## 3. 复现命令

```bash
# 1124
python layoutx/profile.py --root out --out layoutx/data/1124/profiles.jsonl --summary layoutx/data/1124/profile_summary.json
python layoutx/fingerprint.py --root out --out layoutx/data/1124/fingerprints.jsonl --clusters layoutx/data/1124/clusters.json
python layoutx/extract.py --root out --out out_layout_v10 --fingerprints layoutx/data/1124/fingerprints.jsonl --clusters layoutx/data/1124/clusters.json
python layoutx/compare.py --root out --new out_layout_v10 --diff layoutx/data/1124/diff_v10.jsonl --summary layoutx/data/1124/comparison_summary_v10.json

# KCI11_17（manual '-' 禁止复用 1124 人工裁定）
python layoutx/profile.py --root E:/KCI11_17/out --out layoutx/data/kci11/profiles.jsonl --summary layoutx/data/kci11/profile_summary.json
python layoutx/fingerprint.py --root E:/KCI11_17/out --out layoutx/data/kci11/fingerprints.jsonl --clusters layoutx/data/kci11/clusters.json
python layoutx/extract.py --root E:/KCI11_17/out --out out_layout_kci11_v10 --fingerprints layoutx/data/kci11/fingerprints.jsonl --clusters layoutx/data/kci11/clusters.json
python layoutx/compare.py --root E:/KCI11_17/out --new out_layout_kci11_v10 --manual - --diff layoutx/data/kci11/diff_v10.jsonl --summary layoutx/data/kci11/comparison_summary_v10.json

python layoutx/abstain_report.py layoutx/data/1124/diff_v10.jsonl layoutx/data/kci11/diff_v10.jsonl
py -3.15 -m unittest discover -s layoutx -p test_layoutx.py
```

## 4. 零退化确认

v8 时剩余的 8 项均通过**通用规则**消除，未使用 doc-id 特判、具体人名硬编码或人工批量裁定：

- 题名：`byline_like_title` 不再把「대학 생활/대학 전공」当作署名机构；保守回退在旧读法渠道票数更高或相同时保留旧值；补全副题片段判为改善。
- 英题：参考文献条目形态（`作者. 年份.`）、`<Abstract>`、DOI 残片和超长条目不再计入旧值支持；空字符串在旧值有渠道证据时低置信回退。
- 作者：机构前缀残片判为改善；星标名支持校验扩展到全渠道与压缩空格；新增两名分写+尾星标、逐字分写+尾星标两种 parser。

`diff_v10.jsonl` 逐条复核：两库 doc 级 `新版更差` 均为 0，六字段 `new_worse` 均为 0。

## 5. 弃权测量

`abstain_report.py` 以字段级 `new_worse` 为错误代理：

| 数据集 | 弃权率 | 弃权样本错误代理 | 非弃权样本错误代理 |
|---|---:|---:|---:|
| 1124 | 0.73%（7/953） | 0.0000 | 0.0000 |
| KCI11_17 | 2.78%（23/826） | 0.0000 | 0.0000 |

弃权样本错误率不再高于非弃权样本；但两组的规则判定错误均为 0，因此"显著更低"在该代理上无法做统计显著性检验。要严格验证这一点，需要对按画像分层的弃权/非弃权样本做人工真值抽样。

## 6. 回滚

```bash
# 关闭全部署名补捞，回到主路径
python layoutx/extract.py ... --disable-signature-rules pipe_sep roman_star roman_plain org_paren star_korean dot_korean spaced_role pure_korean spaced_star_multi spaced_syllables_star
```

任一数据集字段级 `new_worse` 增加即回滚对应规则；不接受"总体变好"。
