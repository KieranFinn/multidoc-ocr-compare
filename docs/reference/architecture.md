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
├── pages/                     page_N.jpg (150dpi) + .src_mtime
├── raw/
│   ├── mineru_api/            引擎原生产物(缓存; 也是重跑复用的唯一依据)
│   ├── dots_api/
│   ├── paddle_api/
│   ├── mineru/                归档副本(仅当源不在 raw/ 下时才建, 见下)
│   └── <来源目录>/_calib_key  有标记时记录实际坐标标定
├── merged/                    page_N.json + merged.json
├── merged.json                当前 merged 的文档级三渠道原文镜像
└── unified/                   page_N.json + 摘要
```

### 缓存与重跑

- 页图以 PDF 的 mtime 作标记(`pages/.src_mtime`)，与 PDF 不同才重渲染；纯元数据/查看器重跑不重渲染。
- 命中条件: 缓存页数完整。
- mineru 看 `*_content_list_v2.json`；dots/paddle 按本轮页数检查全部 `page_N.json`(`_channel_cache_ready`，半截缓存在这里就判失效，交给下游页数守卫前先重取)。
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
- `merge` / `unify` 失败不阻断查看器: 阶段按产物目录串联，缺 `merged/` 时 unify 直接跳过该篇并写明原因，页图与其余文档照常。
  `unify` 每轮清掉本页清单之外的残留 `page_N.json`(两页重跑成一页时，读取器按目录列页会看到多出来的旧页)。
- 若 `unified/` 是老产物(本次没重算), main 会用 `_unified_summary.json` 的 mtime 与本次启动时刻比对，
  过期则保留在磁盘。初版和终版查看器在本次运行中跳过这份旧归一化层。

## 元数据层

自动入库和桌面工作台在归一化后共用 `m3 → ner → layoutx_live → viewer` 顺序。跨页拼接回写 `unified/`。启用 NER 时，实体抽取先读取正文，将结果存入 `out/_ner/`。随后 `layoutx_live` 独立处理字段，在韩文分支运行二分类与疑点复核。发布工作台元数据、审计与 `out/_layoutx/` 镜像后，再将 NER 的全部 `records` 同步到正式 `metadata.json` 的 `entities` 数组。已有外部工作区仍可使用原来的平级目录。

```sh
python stages.py <doc> m3,ner,layoutx_live,viewer
```

layoutx 复用 `metapy/` 的解析规则和校验。工作台首次发布前会把原有元数据和审计保存在文档的 `_legacy_metadata/` 下。

## 并发

- `pipeline.main` 用 `ThreadPoolExecutor(max_workers=3)` 并行取三渠道(网络等待为主, GIL 不碍事)。
- 命令行批处理通过 stages.run_batch() 将不同文档放在独立子进程中。每个进程独立加载日志和渠道配置，日志和结果通过管道返回。
- PySide6 工作台使用 desktop/ocr_dispatch.py 为每个工作区维护三条独立队列。渲染和合并在独立子进程中执行。取数阶段只把缺失的渠道交给 desktop/ocr_http.py。每个工作区运行一个异步事件循环，等待云端结果期间不持有上传名额或文档进程。缓存和任务编号由当前工作区管理，每篇文档只在收齐本轮成功或失败结果后继续一次。
- ocr_capacity.py 在不同工作区间共享各渠道的上传并发状态。仅在明确设置 KCI_MINERU_PARALLEL、KCI_DOTS_PARALLEL、KCI_PADDLE_PARALLEL 或全局 KCI_API_PARALLEL 时遵守指定限额。默认从每路 3 个上传开始，有积压并且提交健康时增长，遇到限流、繁忙或持续变慢时退让。LLM 继续使用 crossproc.py 的原有调度。
- `webapp.py` 仍用 `RUN_LOCK` 串行: 它的阶段可视化依赖 `pipeline.main` 的 ①②③ 日志格式,
  改成子进程需要先重做日志协议。
