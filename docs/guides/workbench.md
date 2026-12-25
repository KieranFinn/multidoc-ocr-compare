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
- 侧栏「预排」汇总全部工作区提前提交的 OCR 任务。总共最多 24 个，每个渠道最多 8 个，同一渠道的全部令牌共用这 8 个名额。一篇文献同时发给两家算两个任务。上传中、已上传待确认和云端排队各占一个名额。本地待上传、解析中、转换中和下载中都不占。悬停渠道可看分路详情。本批进度只统计当前工作区。
- 在「渠道配置」里打开 MinerU 或 PaddleOCR，点击「添加 Token」可逐条添加令牌。按住眼睛图标查看本机值。点击行尾的「删除」移除该条，最后点「保存配置」。取消不会保存。原有 A、B 两条可直接用，删除中间一条不会改变其他编号。浏览器工作台也可以增删令牌，已保存的值留空表示保留，删除要用行尾按钮。
- 桌面工作台会将不同文献分配给不同令牌并行处理。保存后，本地等待上传的任务使用新配置，已经提交的任务继续用原令牌取回结果。侧栏的 ×N 表示可用的不同令牌数，悬停可查看每条令牌的上传、排队、解析和暂缓状态。重复值只启用一次。多个令牌可能共享服务商额度。
- Windows 上新增或修改的本机令牌由当前用户加密保存。第一条令牌对应 `MINERU_API_TOKEN` 或 `PADDLE_API_TOKEN`，后续依次加 `_2`、`_3` 等后缀。环境变量优先于对应的本机值，只能在环境变量中移除。
- 上传并发仍按每路耗时和限流反馈自动调整。工作台在上传前预留名额，取得任务号后继续占用同一个名额。服务端首次确认开始解析、转换或直接完成时即可补一篇，不必等结果下载。一个渠道可以同时有几十篇正在解析和 8 篇提前排队。手动配置的上传并发限制由同一渠道的全部令牌共享。
- 「已提交」表示等待服务确认处理状态。「云端排队」表示服务报告仍在排队，计入排队数。上次留下任务号的文献标为「待续跑」，在 OCR 渠道列悬停可看上次提交时间。打开工作台不自动提交或查询。再次选中这些文献取数时，有效任务号按原令牌续查。若原令牌已移除，恢复该令牌后再续查。
- 新提交的 Paddle 任务默认用 PaddleOCR-VL-1.8。升级前用 1.6 提交的有效任务继续按 1.6 查询。完整的旧缓存仍复用，新下载的结果在 `raw/paddle_api/api_model.txt` 记录请求模型。dots 在连接中断时按原事件编号重连。
- 渠道明确拒收并返回 429 时，只有未受理的那一路退回队列。在配置的等待时间内，工作台按服务要求暂缓并逐步恢复提交。已受理任务仍继续查询和下载。已取得任务编号或受理状态不明的请求不自动重发。
- 「停止排队」取消尚未提交的工作，已发出的 OCR 请求继续取回并保存结果。部分渠道被取消的文档下次可续跑。任务状态或历史列悬停可看最近记录和待续跑阶段，质检列悬停可看缺项。实体视图可将当前工作区的全部文档导出为 Excel。
- 同一时间只开一个桌面工作台。升级时先等当前任务结束再重启。重启会中断任务并清理本地上传票据，未确认开工的有效云端任务仍计入预排。旧队列超过限额时暂停新增上传，续查和下载照常进行。请在有「待续跑」文献的工作区选中它们重新取数以续查原任务。异常退出后，本地上传票据最多保留两分钟，云端任务按渠道的排队超时配置处理。

## 按篇识别与 AI 复核

在「渠道配置 → MinerU → 识别语言」选择「自动检测」。新取数时，工作台在本机抽读 PDF 的文字层。韩语使用 `korean`，俄语使用 `east_slavic`，法语和葡萄牙语都使用 `latin`，中文和英文分别使用 `ch` 和 `en`。混合文献、纯扫描件或文本不足时省略语言参数，使用服务端默认值。也可手动指定语言包。切换设置不会重新下载已有 OCR 结果。

桌面「AI 复核」只对已识别为韩语且专属二分类模型校验通过的文献开放。选中俄语、法语、葡萄牙语、混合或语种未知的文献时，复核按钮、预设和自定义选项会置灰。批量复核要求每篇都符合条件。右键单篇预设只看该篇。复核不可用时，全流程仍执行 OCR、NER 和本地字段提取。俄法葡的 OCR 分歧只在本地筛查。

「NER 抽取」独立运行。需要同时复核时，在自定义阶段中选择 NER、字段抽取和 AI 复核。实体与复核共用模型渠道，各自使用独立的输入。关闭复核后，重新提取可能替换之前在线订正的结果。参见[复核范围、证据和恢复](../reference/fieldgate.md)。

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
