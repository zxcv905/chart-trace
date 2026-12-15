# ChartTrace

ChartTrace is an offline Agent Skill for **source-value scientific charts**, not a prepared answer set. A native Agent reads the real workorder/materials and writes a source-bound IR; deterministic Python rereads source cells, renders editable SVG and real vector PDF/PNG, reverses final SVG geometry through actual ticks, and requires a hash-bound native scientific/visual review before completion.

## Install/load and dependencies

Install the text Skill at `/skills/weekly-skill` in the evaluation environment. It never installs packages or accesses the network. Python 3.10+ and host-provided Matplotlib, Pillow, fontTools and jsonschema are required for the tested complete path; openpyxl is additionally required only for XLSX. Poppler `pdfinfo`, `pdffonts`, `pdfimages` and `pdftoppm` are optional but recommended for independent PDF inspection. CairoSVG is preferred when already present; otherwise the included strict SVG-DOM adapter uses Matplotlib for vector PDF and raster PNG.

The actual development runtime was Python 3.12.4, Matplotlib 3.10.9, Pillow 12.2.0, fontTools 4.62.1, jsonschema 4.25.1 and openpyxl 3.1.5; CairoSVG, Inkscape and rsvg-convert were unavailable. These are observations, not evaluator-environment guarantees. Run the probe and preserve its actual output.

No fonts, binaries, upstream code, credentials, external models or personal files are bundled. Font discovery checks cmap coverage and records internal names/substitution. Font collections can expose only face 0 to the strict fallback; inspect the PDF and disclose this limitation.

## Production commands

```bash
python /skills/weekly-skill/run.py prepare --case /input/case.json --work /app/work --out /app/output
# Native Agent reads actual inputs/materials.json and writes /app/work/figure_ir.json.
python /skills/weekly-skill/run.py build --case /input/case.json --ir /app/work/figure_ir.json --work /app/work --out /app/output
# Native Agent opens real SVG/PNG and a rendered PDF, then writes hash-bound review.json.
python /skills/weekly-skill/run.py verify --case /input/case.json --work /app/work --out /app/output --review /app/work/review.json
```

`prepare` exits 0 after indexing but deliberately leaves the case incomplete. `build`/`verify` exit 0 only for a complete, reviewed delivery; 1 denotes real incomplete output (including review pending or a failed validation); 2 denotes blocked/failed execution. Always inspect `result.json` and `diagnostics.json`. Actual artifacts survive late failures, and every invocation records measured seconds/arguments in `run_history.json`.

## Clearly synthetic minimal example

`examples/` contains one invented four-row interface example. It is **not** an official case, biological finding, prepared official output or native end-to-end extraction test. The prewritten `examples/ir.json` exercises the renderer/validator interface only. In a real case the native Agent must derive a new IR from actual materials.

From any working directory, with local paths substituted:

```bash
SKILL=/absolute/path/to/unpacked-skill
python "$SKILL/run.py" prepare --case "$SKILL/examples/case.json" --work LOCAL_WORK --out LOCAL_OUTPUT
python "$SKILL/run.py" build --case "$SKILL/examples/case.json" --ir "$SKILL/examples/ir.json" --work LOCAL_WORK --out LOCAL_OUTPUT
```

The example plots synthetic Control/Treatment response in mV against time in h, includes absolute interval endpoints and preserves one NA. The build produces `figure.svg`, `figure.pdf`, `figure.png`, `figure_ir.json`, `data_map.json`, `geometry_report.json`, `export_report.json`, `artifact_manifest.json`, `result.json` and `diagnostics.json`. It exits 1 until a native Agent actually views the new outputs and supplies `review.json` according to `rules/review.md`. A text-only review fabricated from the example is not valid.

Bidirectional lookups against the generated map:

```bash
python "$SKILL/lookup.py" --map LOCAL_OUTPUT/data_map.json --mark p0-r2-s0-mark
python "$SKILL/lookup.py" --map LOCAL_OUTPUT/data_map.json --cell 'D1|source.csv|C2'
```

The first resolves a mark to its data key and real source row/cells; the second resolves a cell to its marks and records. Missing records can legitimately map to no observation and instead have a missing-indicator/disposition.

## Inputs, IR and revisions

Read `rules/ir.md` for the complete internal format and `schema/figure_ir.schema.json` for machine validation. Supported tables are UTF-8 CSV, TSV, flat JSON record arrays and XLSX with an explicit sheet for multi-sheet workbooks. Header rows and source rows are one-based physical rows; XLSX cell references (for example C7) are retained. Formula cells require cached values and are never evaluated. CSV formulas/macros/external links are not executed.

The chart IR explicitly selects columns and exact row filters. `lower_column`/`upper_column` are absolute endpoints. `x_conversion`/`y_conversion` support only a declared affine `scale`/`offset`; original text, parsed value, converted value and target unit are retained. `NA` never becomes zero. Log-nonpositive and explicit-domain exclusions are not silently clipped or replaced.

For a second generated-chart revision, keep the prior output and set `revision_of` to its exact `figure.svg`, `data_map.json` and `figure_ir.json` hashes. `data_unchanged:true` requires style-only semantics; `chart.data_edits` permits only explicit exact-precondition source-cell corrections and emits a derived CSV. For an input SVG, `mode:"edit"` performs minimal ID-targeted patches and canonical non-target XML comparison; see `rules/ir.md`.

## Checks and boundaries

The validator independently rereads current sources and actual SVG marks. It fits each numeric axis from the exported tick geometry, composes nested affine transforms, and recovers points, bars, intervals and line adjacency. The default geometry tolerance is 0.002 root SVG units (0.0005 mm at 4 units/mm, approximately 0.006 px at 300 DPI), with data tolerance derived from the measured tick slope. `geometry_report.json` reports recoverable/expected marks, out-of-tolerance marks, wrong-series count, clipping and maximum absolute data error. `non_mark_dispositions` counts source-verified NA/unplottable records for which geometric recovery is not applicable; `unverified_dispositions` counts only failed non-mark checks.

Other checks cover exact source hash/cell evidence, editable text/layers, source/map completeness, missing and unplottable dispositions, axis labels/units, converted display labels, legend labels/colors/series, physical PNG pixels/DPI, PDF page size/fonts/vector content, artifact hashes, output contract and native review. Color-space/ICC intent and scientific semantics are not inferred from a structural pass.

Current boundaries: no heatmap/boxplot/histogram/pie renderer, no automatic PDF table extraction/OCR digitization, no arbitrary CSS/SVG renderer, no shared-definition or unprovenanced numerical SVG edits, no statistical method selection, no certified CMYK/ICC/journal compliance and no claim of official-harness validation or baseline score gain. Complex/dense labels can require a larger canvas or native redesign; failures remain disclosed. The supplied `GITHUB_URL.txt` is intentionally absent: no public project URL or GitHub bonus is claimed.
