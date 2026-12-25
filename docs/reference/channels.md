# 渠道配置与获取

## 配置文件的三层结构

`pipeline.load_cfg()` 按顺序合并, 后者覆盖前者(逐段浅合并, 不做深递归):

1. `channels.json` —— 入库基线: 标定值、模型名、超时、开关。**不含任何 token。**
2. `channels.local.json` —— 本地私有覆盖, 已 `.gitignore`。只写想改的键, 其余继承基线。
3. 环境变量 `MINERU_API_TOKEN` / `PADDLE_API_TOKEN` 覆盖各渠道的第一条令牌。其他令牌按编号加后缀，例如 `MINERU_API_TOKEN_3` 覆盖 MinerU 的第三条。

桌面和浏览器工作台共用令牌列表。在「渠道配置」中可以逐条添加、修改或删除，保存时仅写入改动项。Windows 上新写入的令牌用当前用户的凭据加密。本机配置沿用 `token`、`token_2`、`token_3` 等键，允许编号不连续。列表中的 A、B、C 分别对应 1、2、3，Z 之后为 AA。

桌面调度器会让不同令牌并行处理不同文献，同一渠道共享 8 个预排名额。开始解析就释放名额。命令行和浏览器的串行取数按编号使用第一条可用令牌。令牌删除后，如要恢复已中断的云端任务，请先重新添加原令牌。

`python pipeline.py --channels <file>` 把基线整个换成指定文件, 并且**不再叠加第 2、3 层**
(离线 demo 与 CI 用它, 免得读到本机真实 token)。`cal()` 等函数每次调用都重读三层合并结果,
所以工作台改完配置下一个文档就生效。

示例:

```json
{
  "keep_api_zip": false,
  "mineru":     {"src_w": 1034, "src_h": 1012, "x_off": 17.8, "y_off": 12.3},
  "mineru_api": {"token": "", "token_2": "", "token_3": "", "enabled": true, "src_w": 1017, "src_h": 1008, "x_off": 13, "y_off": 8,
                 "model_version": "vlm", "language": "auto", "is_ocr": false,
                 "enable_formula": true, "enable_table": true,
                 "run_timeout": 300, "queue_timeout": 7200},
  "dots_api":   {"base": "https://dotsocr.xiaohongshu.com", "model": "auto",
                 "prompt": "prompt_layout_all_en", "enabled": true,
                 "timeout": 1800},
  "paddle_api": {"token": "", "enabled": true, "base": "https://paddleocr.aistudio-app.com",
                 "model": "PaddleOCR-VL-1.8", "run_timeout": 300, "queue_timeout": 7200}
}
```

要点:

- `enabled`: 各 `*_api` 段默认 `true`。置 `false` 会跳过该云端请求，显式输入、inbox 和已有缓存仍可使用。
- dots 用 `timeout` 设置等待时限，单位为秒。`model` 选 `auto` 时读取实例公布的默认值。官方实例仅提供 `dots.ocr2` 时，旧配置 `dots.mocr` 会自动映射并记录日志，不会覆写配置。显式指定的其他模型若不受支持，客户端会在上传前报错。
- MinerU 和 Paddle 用 `run_timeout` / `queue_timeout` 限制单次推理与服务端排队时间（秒）。`run_timeout` 只累计
  `running` 状态的时长, 排队久不会误杀。
- `keep_api_zip`: 是否保留 dots 下载的 `api_result.zip`(默认 `false`)。
- `src_w / src_h / x_off / y_off` 全为 `null` 或缺省时按 **identity** 处理(引擎导出的坐标已等于
  页图像素), 这是离线 demo/CI 免标定的方式, 真实引擎请按 docs/calibration.md 填实测值。
- `enable_formula/enable_table` 请写布尔值; 若写字符串, 代码会把 `"false"` 显式解析为假
  (`bool("false")` 在 Python 里是 `True`, 这是个容易踩的坑)。

**MinerU 只有云端 API 一种获取方式。** 早先的桌面版 CDP 驱动(`mineru_drive.py`、`desktop` 配置段、
`MINERU_EXE`/`MINERU_LANDING`/`MINERU_CDP_PORT` 环境变量、webapp 的 App 输出目录监视)已于
2026-11-13 全部移除: 那条路的成功依赖窗口焦点与 App 版本, 失败时表现为"卡住"而不是报错, 与并发
调度天然冲突。历史 `raw/mineru` 目录仍按它自己的标定键读取, 不受影响。

## 每个渠道怎么拿产物

优先级：**显式输入 → inbox → 已配置的自动命令 → 缓存 → 已启用的云端 API**。
该顺序是固定规则，不按场景自动重排；已有缓存不得抢在显式输入或 inbox 前生效。

| 渠道 | 缓存目录 | 命中判据 | 上游要点 |
| --- | --- | --- | --- |
| mineru | `raw/mineru_api/` | 存在 `*_content_list_v2.json` | 官方 batch 签名上传; OSS 裸 PUT 必须零额外 header, 否则 `SignatureDoesNotMatch`; `waiting-file` 超 180s 直接失败 |
| dots | `raw/dots_api/` | 已知页数时检查每页 JSON，否则检查 `page_0.json` | 先核对 `/config` 中的接口名与参数，再按服务声明调用预览和推理，使用同一会话下载 ZIP |
| paddle | `raw/paddle_api/` | 存在 `page_0.json` | 异步 jobs 轮询; 产物 page JSON 是归一化坐标 |

也可以完全离线: 把引擎产物放进当前工作区的 `inbox/<文档名>__<渠道>/`(`__mineru`/`__dots`/`__paddle`),
`pipeline.py` 会按名称或内容签名识别。**匹配是严格的**: 名称必须等于文档 ID 或以完整文档 ID 加 `__` 开头。

## 上游已知怪癖(踩过, 记下来省时间)

- **dots** 的新版预览入口为 `preview_with_prompt`，旧实例为 `load_file_for_preview`。客户端通过接口名查找服务公布的编号。非排队调用用 `/run/`，排队调用按事件编号读取 SSE。每篇论文独立使用会话，`state` 组件按对象传入。
  PDF 结果按 `page_N` 配对 JSON 和 JPG，单图结果支持唯一一对同名 JSON 和 JPG。坐标按该页 JPG 尺寸归一化。双重编码的 JSON 会解两次，损坏时尽量抢救完整块。缺页、缺图或整包无有效块时不写入新缓存。
  若工作台显示完成但缺 dots，请核对日志中的渠道来源以及 `merged.json` 的 `channels.dots.blocks`。其他渠道仍可独立完成。
- **MinerU**: 上传 URL 是预签名的, `urllib` 自动补的 `Content-Type` 就会导致验签失败;
  导出的 `content_list_v2.json` 键名随版本变化(新版有 `page_header_content` 等), 拍平函数按
  `*_content` 后缀兜底。
- **Paddle**: 单文件导出可能缺少页号, 适配器按块序号均匀推断页号 —— 这是有损的,
  能让用户手工指定页号就别依赖它。

## Web 工作台的配置面板

`python webapp.py` 后右上角"渠道配置"改的是 `channels.local.json`(不是入库的 `channels.json`),
白名单只放行 `paddle_api / mineru_api / dots_api` 三段, 按旧值类型强转, 跳过空串和 `_` 前缀键,
写盘用临时文件替换。下个文档生效, 不用重启。

## 新增一个渠道

1. 写 `adapt_xxx(path, sizes, cfg_key)`, 返回统一中间表示(`{页号: [块]}`)或整篇字符串。
2. 在 `channels.json` 加一段标定(`src_w/src_h/x_off/y_off`, 未知就先写 `null` 走 identity)。
3. `pipeline.main` 的 `chans` 分派里注册, 并在 `_resolve_xxx` 里支持现有的获取优先级。
4. 若是"能力型"插件(只做附加分析, 不参与比对), 通过独立接口挂, 不要改三家主干。
5. 用 `tests/fixtures/offline_ocr/make_demo.py` 生成离线样例，确认查看器能定位版面块，且 `merged/` 包含该渠道。
