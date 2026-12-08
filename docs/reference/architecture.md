# 架构

下图概述从 PDF 生成查看器和归一化层的主流程。每一步的产物都落盘, 因此可以中断、重跑、
单渠道替换, 而不必把整条链路重算一遍。

```
input.pdf
  │
  ├─① render_pages()       pages/page_N.jpg (150dpi) + .src_mtime
  │
  ├─② 获取(三路并行)      mineru / dots / paddle 各拿一份"引擎原生产物"
  │      优先使用显式输入、inbox 和自动命令，其余复用缓存或调用已启用的 API
  │
  ├─③ adapt_*()            统一中间表示 {页号: [{"cat","box","text","img"}]}
  │      box 一律换算到 150dpi 页图像素(见 docs/calibration.md)
  │
  ├─④ merge_out.py         逐页合并三渠道 -> merged/page_N.json + merged.json
  │
  ├─⑤ unify.py             跨渠道对齐成"归并组" -> unified/page_N.json + _unified_summary.json
  │
  └─⑥ build_compare_viewer() viewer_compare.html
```

④⑤⑥ 都在 `pipeline.main` 内按顺序调用, 任一步失败只记日志、不阻断后续查看器
(可用 `--no-merge` / `--no-unify` 显式跳过)。顺序是硬约束: `unify` 读 `merged/`。
渠道适配是主链和 `merge` 的内部步骤，不再作为独立阶段注册，也不生成单渠道查看器。

## 统一中间表示

所有适配器只认一个结构:

```python
{ 0: [ {"cat": "Text", "box": [x0, y0, x1, y1], "text": "...", "img": "..."}, ... ], 1: [...] }
```

- `box`: 页图像素, 左上原点, 与 `pages/page_N.jpg` 同尺度。
- `cat`: 归一化类别(Section-header / Text / Footnote / Picture / Caption / Page-header /
  Page-footer / Page-number / Table / Formula), 映射表见 `NS`、`TMAP_MINERU`、`TMAP_PADDLE`。
- `img`: 仅图片块有; 相对 `out/<doc>/` 的路径。前缀由 `_tag_img()` 按**实际来源目录名**补
  (`raw/mineru_api/` 或 `raw/mineru/`), 不再硬编码 `raw/mineru/` —— 否则删掉归档副本后
  所有图片断链。
- 新渠道只需实现一个 `adapt_xxx(path, sizes) -> dict|str`; 返回整篇字符串即进入"md 模式"
  (无块级联动, 只在查看器里给全文)。`pipeline.main` 里按 `chans` 字典分派。

## 产物树

```
out/<文档名>/
├── viewer_compare.html        唯一展示产物: 原图、三渠道、元数据与实体对照
├── metadata.json              唯一最终交付 JSON: 正式字段 + entities
├── metadata_audit.json        正式审计
├── pages/                     page_N.jpg (150dpi) + .src_mtime/.src_sha256
├── raw/
│   ├── mineru_api/            引擎原生产物(缓存; 也是重跑复用的唯一依据)
│   ├── dots_api/
│   ├── paddle_api/
│   ├── mineru/                归档副本(仅当源不在 raw/ 下时才建, 见下)
│   ├── <来源目录>/_calib_key  有标记时记录实际坐标标定
│   └── <渠道>_api/.source_sha256  缓存对应的 PDF 内容哈希
├── merged/                    page_N.json + merged.json + _artifact_manifest.json
├── merged.json                当前 merged 的文档级三渠道原文镜像
├── unified/                   page_N.json + 摘要 + _artifact_manifest.json
└── .staging/                  页产物暂存与中断恢复备份(成功提交后清空)
```

### 缓存与重跑

- 进入渲染/取数链时每篇只计算一次 PDF SHA-256，页图与三渠道共用；纯元数据/查看器重跑不计算。
- 命中条件: 缓存页数完整，已有 `.source_sha256` 时必须与当前 PDF 相同。无标记的历史缓存兼容使用一次并补标，避免升级后全库重取。
- mineru 看 `*_content_list_v2.json`；dots/paddle 按本轮页数检查全部 `page_N.json`。
- 强制重跑: 删掉对应 `raw/<渠道>_api` 目录。
- `keep_api_zip`(默认 `false`): dots 拿到的 `api_result.zip` 是否留盘。关掉能省下整批未引用
  的页图与中间 JSON(实测单篇省 20 MB 量级), 排查上游导出问题时可临时打开。
- `preserve_raw()` 只给"源目录不在 `out/<doc>/raw` 下"的情况(inbox 投放、命令行指定外部目录)
  复制归档副本; 源已是 `raw/<渠道>_api` 时直接跳过, 不再复制给自己。
- `fetch_mineru_api` 解压前清空目标目录, 防止 batch 复用把多个 uuid 运行目录叠加在一起。

### 标定键的判定

MinerU 现在只从云端 API 产(1017x1008 空间), 但历史目录里存在桌面版产物(1034x1012 空间),
而 `raw/mineru` 这个目录名在两种来源下都出现过。若靠目录名猜, 复制/改名就会让几何整体错位, 所以:

1. 获取/归档时把实际来源写进 `raw/<来源目录>/_calib_key`(`write_calib_marker`);
2. 读取时 `mineru_calib_key(src)` 先读该标记, 再退回目录名启发式, 最后默认 mineru(历史桌面版);
3. 查看器、`merge_out.py`、`unify.py` 走同一函数 —— 同一份字节不会得到两套坐标。

## 失败语义

- 某渠道拿不到产物: 该渠道在对照查看器标为"未提供"，其余渠道照常。
- 适配器返回 `None` 或页数对不上: 记日志并按实际页数截断(`pi >= len(sizes)` 即停), 不静默补空页。
- dots 的页 JSON 可能是双重编码/被截断(上游导出 bug): `_parse_page_json` 先 json, 失败再正则抢救
  完整块, 并在日志里写明"经抢救"。
- U+FFFD 计数写入运行日志: 它是"文本完整性"的信号, 不是渲染问题。
- `merge` / `unify` 失败不阻断查看器; 新页先写 `.staging/`，页清单和摘要完整后才替换正式目录。
  提交前失败保留旧正式版本；交换中断会回滚或从备份恢复。带 manifest 的 unified 必须引用当前
  merged generation，否则 m3、元数据和 NER 拒绝读取。无 manifest 的历史产物保持兼容。
- 若 `unified/` 是老产物(本次没重算), main 会用 `_unified_summary.json` 的 mtime 与本次启动时刻比对，
  过期则保留在磁盘。初版和终版查看器在本次运行中跳过这份旧归一化层。

## 元数据层

自动入库和桌面工作台都在归一化后运行 `m3 → layoutx_live`。跨页拼接回写 `unified/`。layoutx 使用 `merged/` 和 `unified/`，发布工作台元数据与审计，同时写入 `out/_layoutx/` 镜像。NER 原始结果保存在 `out/_ner/`，其全部 `records` 同步到正式 `metadata.json` 的 `entities` 数组。已有外部工作区仍可使用原来的平级目录。

```sh
python stages.py <doc> m3,layoutx_live,ner,viewer
```

layoutx 复用 `metapy/` 的解析规则和校验。工作台首次发布前会把原有元数据和审计保存在文档的 `_legacy_metadata/` 下。

## 并发

- `pipeline.main` 用 `ThreadPoolExecutor(max_workers=3)` 并行取三渠道(网络等待为主, GIL 不碍事)。
- 多篇之间用 `stages.run_batch()` 一篇一子进程并发(默认 5 篇), 日志经 `mp.Queue` 回流主进程。
  子进程隔离是必要的: `pipeline.log` / `pipeline.CFG` 是模块级全局, 多线程跑不同文档会串台。
- 共享且失败静默的外部资源由 `crossproc.py` 的跨进程名额限流: LLM 2 路、渠道 API 3 路。
- `webapp.py` 仍用 `RUN_LOCK` 串行: 它的阶段可视化依赖 `pipeline.main` 的 ①②③ 日志格式,
  改成子进程需要先重做日志协议。
