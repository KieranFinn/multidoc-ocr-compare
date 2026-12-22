# KCI 解析工作台

[English](workbench.en.md)

项目提供 OCR 抽取、文档质检和 ODPS 字段对比。

## 工作台

```powershell
python -m pip install -r requirements.txt
python gui.py
python stages.py --ws main list
python stages.py --ws main 13563525 m3,layoutx_live,viewer
```

桌面端也可以通过 [启动GUI.bat](../../启动GUI.bat) 打开。主库的浏览器工作台从桌面菜单启动，也可以运行 `python stages.py serve`。外部工作区使用桌面版 `python stages.py --ws <工作区路径> ui`。详见 [工作台操作约定](../reference/RULES.md) 和 [渠道配置](../reference/channels.md)。

`out/` 是主项目的产物目录。文档目录保存 OCR 缓存、版面输入和正式元数据，`out/_layoutx/` 保存 layoutx 镜像，`out/_ner/` 保存实体产物。首次发布前的元数据随文档保存在 `_legacy_metadata/` 下。

## 韩文字段复核

在桌面端选「只选后链(实体→元数据)」，或同时勾选「实体抽取」和「layoutx 元数据」。系统先从正文抽取实体，再独立提取韩文字段并做二分类。最多将 3 个疑点和相应页面的整页 OCR 合为一次复核请求，沿用 NER 的模型配置。实体结果不参与判分。实体抽取失败时，系统报告故障并继续字段复核。发布后，`metadata.json` 的 `entities` 保存可用实体，`metadata_audit.json` 的 `fieldgate` 记录字段结果和证据。

快速重跑或单选元数据只使用本地判分，重跑可能覆盖此前在线纠正的读数。单选实体抽取只更新实体。网页上传按自动 NER 配置决定是否复核。详见[运行方式、证据与恢复](../reference/fieldgate.md)。

## ODPS 对比

```powershell
python -m pip install -r odps/requirements.txt
python -m odps.build_report --workbook "KCI三工作区_ODPS原库条目.xlsx" --output "KCI_layoutx_vs_ODPS差异报告.html"
python -m odps.odps_cmp "odps-export.csv" --ws KCI11_17 --sample 30
```

HTML 报告对比本地抽取镜像和 ODPS 工作簿，支持工作区、字段、差异状态和语种筛选。历史文件 ID 映射可用 `--main-map` 指定，工作区路径可用 `--workspace NAME=PATH` 覆盖。CSV 工具读取正式元数据。字段差异需要结合原文复核。

## 全库健康巡检

```powershell
python corpus_health.py --out out --html corpus_health_report.html --csv corpus_health_summary.csv --json corpus_health.json
```

巡检只读扫描 `out/<doc>/`，复用 `qc.qc_of` 的必抽项判定，并补充替换字符（U+FFFD）、查看器缺失和页图/合并页数量不一致等工程告警。输出 JSON、CSV 和可筛选的 HTML；`--fail-on-bad` 可让存在质检不通过文档时以非零退出码结束，适合接入定时检查。报告属于生成产物，默认路径已加入 `.gitignore`。

## 目录

- `layoutx/`、`metapy/` 保存抽取、共享解析规则和查看器后端。
- `web/static/` 保存浏览器工作台资源。
- `odps/` 保存对比工具、HTML 模板和导出准备材料。
- `tests/` 保存回归测试和离线 OCR 夹具。本地与 CI 均可运行 `python -m unittest discover -s tests`。
- 验证历史对照和本地 OCR 产物时，单独运行 `python -m unittest -v tests.artifact_checks`。`KCI_LAYOUTX_V13_ROOT` 指向含 `out_layout_v13` 和 `out_layout_kci11_v13` 的归档根目录。若 KCI11_17 不在本机默认位置，用 `KCI_KCI11_ROOT` 指定。也可以分别运行 `tests.artifact_checks.HistoricalV13Checks` 或 `tests.artifact_checks.LocalOcrChecks`。
- [架构](../reference/architecture.md)、[版面规则](../reference/layoutx/LAYOUT_PROFILE.md)、[许可证](../../LICENSE)。
