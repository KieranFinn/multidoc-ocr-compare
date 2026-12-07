# KCI document workbench

[简体中文](workbench.md)

This project runs OCR extraction, document inspection, and field comparisons against ODPS.

## Workbench

```powershell
python -m pip install -r requirements.txt
python gui.py
python stages.py --ws main list
python stages.py --ws main 13563525 m3,layoutx_live,viewer,index
```

Open the main workspace's browser workbench from the desktop menu or run `python stages.py serve`. For an external workspace, use `python stages.py --ws <workspace-path> ui`. See the [workbench instructions](../reference/RULES.md) and [channel configuration](../reference/channels.md).

`out/` contains document caches, layout inputs, and active metadata. The layoutx mirror lives in `out/_layoutx/` and entity results in `out/_ner/`. The first publication saves previous metadata with the document under `_legacy_metadata/`.

## ODPS comparison

```powershell
python -m pip install -r odps/requirements.txt
python -m odps.build_report --workbook "kci-odps.xlsx" --output "kci-layoutx-vs-odps.html"
python -m odps.odps_cmp "odps-export.csv" --ws KCI11_17 --sample 30
```

The HTML report compares local extraction data with the ODPS workbook. Its filters cover workspace, field, difference status, and language. Use `--main-map` for an existing document-to-ART mapping and `--workspace NAME=PATH` to override a workspace path. The CSV command reads active workbench metadata from `out/`. Use the source document to adjudicate differences.

## Repository layout

- `layoutx/` and `metapy/` contain extraction, shared parsing rules, and viewer support.
- `web/static/` contains the browser workbench assets.
- `odps/` contains the comparison tools, HTML template, and export preparation files.
- `tests/` contains regression tests and offline OCR fixtures. Run `python -m unittest discover -s tests` locally or in CI.
- Run `python -m unittest -v tests.artifact_checks` to verify saved comparison files and local OCR artifacts. Set `KCI_LAYOUTX_V13_ROOT` to the archive containing `out_layout_v13` and `out_layout_kci11_v13`, and `KCI_KCI11_ROOT` to the KCI11_17 workspace if it differs from the local default. Run `tests.artifact_checks.HistoricalV13Checks` or `tests.artifact_checks.LocalOcrChecks` individually to check only the inputs you have.
- [Architecture](../reference/architecture.md), [layout rules](../reference/layoutx/LAYOUT_PROFILE.md), and [license](../../LICENSE).
