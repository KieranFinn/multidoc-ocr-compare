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
  → ner          可选，独立从正文抽取实体
  → layoutx_live 抽取元数据、韩文字段二分类与复核、发布、同步实体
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

## 代码结构

- 根目录只保留入口与共享基础模块（18 个 `.py`）：`stages.py` 调度阶段，`pipeline.py` 负责取数与归并，`gui.py` / `webapp.py` 为工作台，`corpus_health.py` 为全库巡检，其余为归档、查看器、归一化、并发与 IO 等公共能力。
- `printed/`：印刷流程规则模块（98 个），按前缀分为 `complete_*`（字段补全）、`reference_*`（参考文献规则）、`dual_*` / `physical_*` / `print_*`（离线择优与二次证据）。其中 `complete_*` 由 `localblocks/providers.py` 通过 `importlib` 和 `NAMES` 清单动态加载，不能仅凭静态 import 判断为未使用；新增或改名提供者时必须同步该清单。
- `localblocks/`：本地块级抽取流水线，包含 `engine.py`、`providers.py` 与块、段落、引文、书目等模块。
- 桌面、命令行和网页共用 `stages.py` 的执行顺序。`ner` 单独读取拼接后的正文，完成实体抽取后，`layoutx_live` 再从原刊与 OCR 抽取字段。`localblocks/fieldgate/` 对韩文字段判分，将选中的字段交给本次 NER 配置的同一大模型校核。实体列表不参与判分。两种请求使用独立的输入和提示，实体抽取失败时仍继续处理字段并报告失败。详见[二分类与字段复核](../reference/fieldgate.md)。
- `layoutx/`：版面画像、几何与印刷边界等 `layoutx_live` 候选能力；`metapy/`：元数据解析与期刊注册；`odps/`：报告生成；`web/`：前端静态资源；`tests/`：单元测试。
- `out/`、`archive/`、`uploads/`、`inbox/` 为运行数据目录，不随版本控制；历史记录与已退役实现仍保留在 `docs/history/`。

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
