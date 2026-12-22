# 工作台操作约定

- 桌面工作台和阶段命令共用 `stages.py`。先用 `python stages.py --ws main list` 查看阶段；外部库使用工作区名或绝对路径。
- 发布正式元数据使用 `layoutx_live`。它从 `merged/` 与 `unified/` 读入，写正式元数据和审计以及工作区镜像。需要本轮跨页拼接时先执行 `m3`；只验候选时使用 `stages.extract_layoutx_candidate()`，传入该工作区的 `out` 和独立临时输出目录。
- 候选验证、字段对照和样本回归使用独立代码副本，结果写到独立目录。正式代码工作树和正式产物在异常收敛期间保持冻结；仅在用户明确要求时同步验证通过的代码改动并发布指定文档，下一轮从同步后的正式目录重新复制实验代码。正式链首次覆盖旧引擎元数据时将已有文件保存到文档的 `_legacy_metadata/`。
- NER 由 `ner_lite.py` 执行，可独立勾选。主库实体文件保存到 `out/_ner/fds_extract/ner_lite/<doc>/`，配置从 `llm.channels` 或单渠道配置读取，凭证使用对应的 `api_key_env`。实体自检可运行 `python ner_lite.py selfcheck`。
- 合跑时按 `m3 → ner → layoutx_live → viewer` 执行。NER 先保存实体。韩文字段二分类与纠错独立处理原刊和 OCR，使用与实体抽取相同的模型配置。实体抽取失败时仍会继续处理字段。
- `metadata.json` 是唯一最终交付 JSON。元数据发布后，`final_output.sync_metadata()` 将已保存的 NER `records` 同步到它的 `entities` 数组。单跑 NER 时，若已有元数据则立即同步。NER 原始产物和审计仅作内部证据。
- NER `org` 可作为 QC 机构齐全性证据，与正式元数据和作者附属机构并列；它只补齐机构缺项，不证明实体值正确。`funding`、`software`、`dataset` 不参与基础 QC。
- 修改 `unify` 或 `m3` 的算法需要单独立项。改动后运行对应回归，默认执行 `python -m unittest discover -s tests`。

更多说明见 [架构](architecture.md)、[渠道配置](channels.md) 和 [版面画像](layoutx/LAYOUT_PROFILE.md)。
