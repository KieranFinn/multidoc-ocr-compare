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
- 停止排队 cancels waiting documents while running jobs finish. Hover over task status or history to inspect pending stages and over quality to see missing fields. Excel export in the entity view covers all documents in the workspace.

### Korean field review

AI 复核 reuses OCR and runs the local metadata stages, reviews flagged fields and rebuilds the viewer. NER 抽取 extracts entities and rebuilds the viewer. To do both, select ner and layoutx_live in the stage editor and enable AI review. The workbench extracts entities first, then independently extracts and scores the metadata fields. Entity output is excluded from the classifier and the review prompt. Up to three flagged fields share one review request with full-page OCR from the relevant pages. Review uses the same model configuration as NER. If entity extraction fails, the workbench reports the failure and continues field review. After publishing metadata, it synchronizes saved entities and refreshes the viewer. With AI review disabled, a metadata run scores locally and can replace previous online corrections with the newly extracted values. An entity-only run updates entities. See the [field review guide](../reference/fieldgate.md) for switches, evidence and recovery.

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
