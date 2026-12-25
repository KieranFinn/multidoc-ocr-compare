# Multilingual document workbench

[简体中文](workbench.md)

This project runs OCR extraction, document inspection, and field comparisons against ODPS.

## Workbench

```powershell
python -m pip install -r requirements.txt
python gui.py
python stages.py --ws main list
python stages.py --ws main 13563525 m3,layoutx_live,viewer
```

Open the main workspace's browser workbench from the desktop menu or run `python stages.py serve`. For an external workspace, use `python stages.py --ws <workspace-path> ui`. See the [workbench instructions](../reference/RULES.md) and [channel configuration](../reference/channels.md).

### PySide6 desktop controls

- The desktop starts in dark mode. Select 深色 (dark) or 浅色 (light) at the bottom left. Narrow windows show a sun or moon button. The choice persists in .gui_prefs.json and applies without restarting the queue.
- Press Ctrl+F to search document IDs and F5 to refresh. Use the header checkbox to select all filtered rows. In the table, F2 edits a note, Enter opens the viewer and Ctrl+C copies selected IDs.
- 一键重跑 resumes seven stages by default with NER and AI review disabled. Choose the stage count to edit the selection. Shift-click the run button to force the selected stages. Menu presets submit immediately.
- 一键重试缺失渠道, next to Refresh, lists missing OCR channels for the entire workspace before confirmation. Both the count and the 缺渠道 filter include every paper with a PDF and at least one missing OCR output, including new and failed papers. Retry reuses existing outputs and skips NER, regardless of the current selection or filters.
- The sidebar's 预排 count covers all workspaces. Up to 24 OCR requests may be ahead of processing, with up to eight per provider shared across all its credentials. Sending one document to two providers counts as two requests. Uploads, unconfirmed submissions and jobs queued on the server count toward this budget. Local work, processing, conversion and downloads are excluded. Hover for details. Batch progress covers the selected workspace.
- Open 渠道配置, choose MinerU or PaddleOCR, and click 添加 Token to add each credential. Hold the eye button to reveal a local value. Use 删除 to remove an entry and 保存配置 to apply your changes. Cancel discards the edits. Existing A and B settings work as before. Removing a row leaves the other labels unchanged. The browser workbench shares this list. There, leaving a saved value blank retains it. Use 删除 to remove it.
- The desktop assigns different documents to different credentials in parallel. Waiting uploads use the new settings after saving. Submitted requests finish with their original credential. The sidebar shows ×N for multiple distinct credentials. Hover to inspect uploads, queues, processing and throttling by credential. Duplicate values count once. Service quotas may still be shared.
- On Windows, newly added or edited tokens are encrypted for the current user. Environment variables take precedence over their corresponding local values. Use `MINERU_API_TOKEN` or `PADDLE_API_TOKEN` for the first token and add `_2`, `_3` and so on for subsequent tokens. Remove environment overrides in the environment.
- Each lane adapts upload concurrency to demand, latency and throttling. An upload reserves one place and keeps it after receiving a job ID. When the server first reports processing, conversion or immediate completion, the next upload can start. A provider can have dozens of jobs processing alongside eight waiting jobs. Any explicit provider upload limit applies across all its credentials.
- 已提交 means the workbench is waiting for the first status. 云端排队 means the server reports queued work. Saved receipts appear under 待续跑. Opening the desktop leaves them idle. When you run acquisition again, it uses the original credential to check valid receipts for matching documents. Restore a missing original token to resume that job.
- Fresh Paddle submissions default to PaddleOCR-VL-1.8. Pending 1.6 jobs keep their original model. Complete caches remain reusable. New results record the requested model in `raw/paddle_api/api_model.txt`. Dots reconnects to interrupted streams using the same event ID.
- A 429 before acceptance returns only that provider's request to its queue. New submissions back off and gradually recover within the configured wait time. Polls and downloads continue. Requests with a server job ID or uncertain acceptance are never resubmitted automatically.
- 停止排队 withdraws unsent work. Submitted requests continue to save their results for reuse. Hover over task status or history to inspect pending stages and over quality to see missing fields. Excel export in the entity view covers all documents in the workspace.

- For upgrades, let the batch finish before restarting. Restarting interrupts work and clears local upload tickets. Valid remote receipts still awaiting a start count toward the shared budget. When older jobs exceed the budget, new uploads pause while lookups and downloads continue. Select 待续跑 documents in each affected workspace and run acquisition to check those receipts. After a crash, local upload tickets expire within two minutes. Each provider's queue timeout governs remote receipts.

### Per-document language and field review

Choose 自动检测 under 渠道配置 → MinerU → 识别语言 to sample native PDF text locally on new acquisitions. A fixed language pack overrides detection. When the text layer is missing, mixed or inconclusive, the request omits the language option. Existing OCR results stay cached.

Desktop AI 复核 requires a verified language-specific classifier for every selected document. Only Korean is currently supported. Review controls are disabled for Russian, French, Portuguese, mixed or unidentified texts. A right-click preset checks just the clicked paper. The full workflow still runs OCR, NER and local extraction. For Russian, French and Portuguese it checks OCR disagreements locally.

NER 抽取 runs independently. To use both features, select NER, metadata extraction and AI review. They share provider settings and use separate inputs. Local re-extraction may replace earlier online corrections. See the [field review guide](../reference/fieldgate.md) for evidence and recovery.

`out/` contains document caches, layout inputs, and active metadata. The layoutx mirror lives in `out/_layoutx/` and entity results in `out/_ner/`. The first publication saves previous metadata with the document under `_legacy_metadata/`.

## ODPS comparison

```powershell
python -m pip install -r odps/requirements.txt
python -m odps.build_report --workbook "kci-odps.xlsx" --output "kci-layoutx-vs-odps.html"
python -m odps.odps_cmp "odps-export.csv" --ws KCI11_17 --sample 30
```

The HTML report compares local extraction data with the ODPS workbook. Its filters cover workspace, field, difference status, and language. Use `--main-map` for an existing document-to-ART mapping and `--workspace NAME=PATH` to override a workspace path. The CSV command reads active workbench metadata from `out/`. Use the source document to adjudicate differences.

## Corpus health check

```powershell
python corpus_health.py --out out --html corpus_health_report.html --csv corpus_health_summary.csv --json corpus_health.json
```

The read-only audit scans `out/<doc>/`, reuses the required-field check from `qc.qc_of`, and adds engineering warnings for replacement characters (U+FFFD), missing viewers, and image/merged page-count mismatches. It writes JSON, CSV, and a filterable HTML report. `--fail-on-bad` exits non-zero when any document fails quality control, which makes the command suitable for scheduled checks. Generated report files are ignored by Git.

## Repository layout

- `layoutx/` and `metapy/` contain extraction, shared parsing rules, and viewer support.
- `web/static/` contains the browser workbench assets.
- `odps/` contains the comparison tools, HTML template, and export preparation files.
- `tests/` contains regression tests and offline OCR fixtures. Run `python -m unittest discover -s tests` locally or in CI.
- Run `python -m unittest -v tests.artifact_checks` to verify saved comparison files and local OCR artifacts. Set `KCI_LAYOUTX_V13_ROOT` to the archive containing `out_layout_v13` and `out_layout_kci11_v13`, and `KCI_KCI11_ROOT` to the KCI11_17 workspace if it differs from the local default. Run `tests.artifact_checks.HistoricalV13Checks` or `tests.artifact_checks.LocalOcrChecks` individually to check only the inputs you have.
- [Architecture](../reference/architecture.md), [layout rules](../reference/layoutx/LAYOUT_PROFILE.md), and [license](../../LICENSE).
