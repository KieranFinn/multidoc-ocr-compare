# 当前架构

本页只描述当前主干；历史实现见 `history/`。

## 运行链

```text
PDF
  → render       页图
  → acquire      三渠道原始产物
  → adapt        统一 cat / box / text / img（merge 内部步骤）
  → merge        merged/
  → unify        unified/
  → m3           必要的跨页拼接
  → layoutx_live 正式元数据、审计与工作区镜像
  → ner          可选实体产物，同步到 metadata.json entities
  → viewer       viewer_compare.html
```

`layoutx_live` 是唯一正式元数据发布阶段。`_legacy_metadata/` 中旧值与新值的比较属于审计，不是第二条抽取链。未勾选阶段不得随依赖自动执行。

字段抽取采用 `hybrid-v1` 混合分派：先计算当前文档的 fingerprint/profile，命中已准入的专用规则后由其产生候选；未命中、规则被禁用或候选未过证据门槛时回退通用抽取。专用规则只处理声明的字段，记录尝试和选中结果；通用结果不得反向覆盖专用候选，冲突按证据裁决或按字段弃权。

## 入口与路径

- 桌面入口：`python gui.py`。
- 命令行入口：`python stages.py`；工作区用 `--ws` 指定。
- 主库产物：`out/<doc>/`；layoutx 镜像：`out/_layoutx/`；实体产物：`out/_ner/`。
- 外部工作区由 `--ws` 解析，不复用主库路径。
- `metadata.json` 保存正式字段和全部 NER `entities`，是唯一最终交付 JSON；`metadata_audit.json` 保存审计，首次发布前保留 `_legacy_metadata/`。实体沿用“最近有效结果”策略：未跑 NER 或网络失败时可保留既有实体，不强制与本轮页产物同代次。
- 渲染/取数时每篇只计算一次 PDF SHA-256，页图和 OCR 缓存共用；merged、unified 及 m3 写回通过同盘暂存与 manifest 提交，半成品不得进入下游。
- `viewer_compare.html` 是唯一展示产物，提供原文、三渠道和实体对照；其余文件均为其证据或重跑依赖。
- ODPS 报告由 `odps/build_report.py` 和 `odps/report.html` 生成；内嵌数据压缩，文档编号可链接到对应查看器。

## 验证入口

```bash
python -m unittest discover -s tests
python -m unittest -v tests.artifact_checks
```

`artifact_checks` 使用本机历史产物，应与纯单元测试分开报告。异常收敛实验同时使用独立代码副本和独立候选输出目录，不直接修改正式代码工作树，也不覆盖正式数据；代码同步与指定文档发布必须显式发生。

## 详细参考

- [工作台操作](../reference/RULES.md)
- [完整架构与产物树](../reference/architecture.md)
- [渠道配置](../reference/channels.md)
- [坐标标定](../reference/calibration.md)
- [版面画像](../reference/layoutx/LAYOUT_PROFILE.md)
- [黄金集验收目标](../reference/golden-acceptance.md)
