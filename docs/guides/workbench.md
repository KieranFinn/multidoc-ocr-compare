# 多语种文献解析工作台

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

## PySide6 桌面操作

- 首次启动默认深色。左栏最下方点击「深色」或「浅色」，侧栏和主工作区同步切换，窄窗口用日月图标切换。偏好保存在本机 .gui_prefs.json，切换主题不会重启任务。
- 用 Ctrl+F 搜索文档 ID，按状态、语言筛选。点表头复选框全选当前结果。选中行后按 F2 编辑备注，按回车打开查看器，按 Ctrl+C 复制文档 ID。F5 重新扫描当前工作区。
- 「一键重跑」默认续跑七个阶段，跳过 NER，关闭 AI 复核。点「7 段」调整阶段和复核选项，再提交选中文档。按住 Shift 点击「一键重跑」会强制执行所选阶段。下拉菜单的预设会直接提交。
- 右上角「一键重试缺失渠道」作用于整个工作区，不受当前筛选和选中项影响。「缺渠道」统计和筛选包含有 PDF 且缺少至少一路 OCR 产物的文档，也包括未跑或上次失败的文档。确认窗口会列出各渠道篇数。确认后只重取缺失的渠道，已有渠道继续复用，不执行 NER。
- 「停止排队」取消尚未开始的文档，已启动的文档继续运行。任务状态或历史列悬停可看最近记录和待续跑阶段，质检列悬停可看缺项。实体视图可将当前工作区的全部文档导出为 Excel。
- 同一时间只开一个桌面工作台。升级时等当前队列完成再关闭旧窗口、重新启动，避免重启中断正在执行的任务。

## 韩文字段复核

「AI 复核」复用已有 OCR，执行跨页拼接、元数据提取、二分类和疑点复核，最后重建查看器。「NER 抽取」单独提取实体并重建查看器。需要两者时，在自定义阶段中同时选择实体抽取、layoutx 元数据和 AI 复核。系统先从正文抽取实体，再独立提取韩文字段并做二分类。最多将 3 个疑点和相应页面的整页 OCR 合为一次复核请求，沿用 NER 的模型配置。实体结果不参与判分。实体抽取失败时，系统报告故障并继续字段复核。发布后，`metadata.json` 的 `entities` 保存可用实体，`metadata_audit.json` 的 `fieldgate` 记录字段结果和证据。

关闭 AI 复核时，元数据只使用本地判分，重跑可能覆盖此前在线纠正的读数。单选实体抽取只更新实体。网页上传按自动 NER 配置决定是否复核。详见[运行方式、证据与恢复](../reference/fieldgate.md)。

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
- `gui.py` 连接任务队列和桌面窗口，`workbench_ui.py` 和 `desktop/` 保存布局、主题、表格和对话框。
- `web/static/` 保存浏览器工作台资源。
- `odps/` 保存对比工具、HTML 模板和导出准备材料。
- `tests/` 保存回归测试和离线 OCR 夹具。本地与 CI 均可运行 `python -m unittest discover -s tests`。
- 验证历史对照和本地 OCR 产物时，单独运行 `python -m unittest -v tests.artifact_checks`。`KCI_LAYOUTX_V13_ROOT` 指向含 `out_layout_v13` 和 `out_layout_kci11_v13` 的归档根目录。若 KCI11_17 不在本机默认位置，用 `KCI_KCI11_ROOT` 指定。也可以分别运行 `tests.artifact_checks.HistoricalV13Checks` 或 `tests.artifact_checks.LocalOcrChecks`。
- [架构](../reference/architecture.md)、[版面规则](../reference/layoutx/LAYOUT_PROFILE.md)、[许可证](../../LICENSE)。
