# 版面抽取泛化重构：v2 覆盖率导向验证报告

> 版本：v13（2026-11-30）。本报告**撤回**此前 v10“双库零退化/剩余空作者均为原文无值”的结论。
> 验收口径按用户确认：**不考核成本，只考核作者字段正确覆盖率**；`new_worse`、弃权率、文档分类只是诊断数据，不是真值。

## 1. 撤回与更正

- v10 报告声称“剩余 23 篇空作者均为旧版为空或原文确无署名”，错误。它们旧版作者字段全部非空。
- v10 的“零退化”由 `compare.py` 的证据判据和分类规则掩盖：旧版有可核作者、新版为空的样本被记为 `different_unresolved` 或弃权，又被其它字段改善推成“新版更优”。
- 已知 30 篇漏抽已纳入 `layoutx/truth/authors_regression_v1.jsonl`，并逐条附原文渠道证据。
- 其中 19 篇旧值为人名且原文可核，标为 `valid`；11 篇旧值是机构名/普通词/章节噪音，标为 `uncertain`，**不计分**（v2 规则：无法确定不强行计分）。

## 2. 作者字段正确覆盖率（唯一验收指标）

定义：真值集中 `status=valid` 的样本里，新版作者集合包含全部真值人名的比例。

```bash
python layoutx/coverage_audit.py out_layout_v13 --dataset 1124
python layoutx/coverage_audit.py out_layout_kci11_v13 --dataset kci11
```

| 数据集 | 计分样本 | 正确 | 部分正确 | 漏抽 | 覆盖率 |
|---|---:|---:|---:|---:|---:|
| 1124 | 7 | 7 | 0 | 0 | **100%** |
| KCI11_17 | 12 | 12 | 0 | 0 | **100%** |

具体恢复的形态包括：竖线署名（`人名 | 机构 职称`）、括号异体名+星标（`곽령(郭玲) ^{••}`）、纯韩文机构缩写（`이용호 국회방송`）、逐字分写多作者（`이 현 주 정 민 섭 신 지 선†`）、多行/后续页署名，以及旧版垃圾候选被 rescue 取代。

## 3. 双库诊断数据（不作为验收）

| 数据集 | 更优/一致/双异/更差 | 字段级 new_worse |
|---|---|---|
| 1124（953 篇） | 730 / 221 / 2 / 0 | 0 |
| KCI11_17（826 篇） | 723 / 64 / 39 / 0 | 0 |

这些数字来自修正后的 `compare.py`：旧版有原文支持的作者、新版为空时，作者字段一律判退化，整篇不再因其它字段改善被推成“新版更优”。它们只是回归诊断，不能替代第 2 节的覆盖率真值。

## 4. 工程与架构

- 通用层：确定性候选发现 + 相对几何阈值；输出候选、证据、规则版本。
- 专用层：`layoutx/signature.py` 的 12 个独立 parser，按文本形态/画像分派，支持 `--disable-signature-rules` 单条 A/B 关闭；规则版本 `signature-v3`。
- 弃权层：字段级 `abstain` 与原因；复核可追溯原文框坐标和渠道文本。
- 模板路由修复保留：`template_for_fingerprint()` 按 `fingerprint_key` 选择模板，不按数据集内聚类排名；C01–C08 的 `fingerprint_key` 已生效。
- 仍存在的死配置：`zones`、`channel_policy`、`min_confidence` 只写入 metadata、不参与决策。按 v2 待接入或删除。
- 单篇处理确定性、可重放；缓存键包含数据根，避免两库串数据。

## 5. 限制与未解决项

- 1124 和 KCI11_17 已被多轮调参，**不是独立留出集**；本报告不外推到未测数据。
- 目前没有新期刊/新年份的前瞻验证集；这是明确缺口。
- 真值集只有 30 篇（19 计分），按 v2 还需分层抽取更多样本，并补人工核定真值。
- `uncertain` 的 11 篇旧值（如 `권두언`、`그러나`）需要人工确认是否真为作者；当前不计分也不强抽。
- `zones/channel_policy/min_confidence` 尚未消费；模板版本号和未匹配原因已有记录，但配置字段仍需清理。
- 不报告成本、吞吐或亿级外推结论。

## 6. 复现与回滚

```bash
python layoutx/extract.py --root <out> --out <new> --fingerprints <fp> --clusters <clusters>
python layoutx/compare.py --root <out> --new <new> --diff <diff> --summary <summary>
python layoutx/coverage_audit.py <new> --dataset 1124|kci11
py -3.15 -m unittest discover -s layoutx -p test_layoutx.py
```

回滚：任一新规则的覆盖率下降或产生旧有作者丢失，用 `--disable-signature-rules <rule_id>` 关闭该 parser 并重跑覆盖率审计。
