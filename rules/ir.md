# Agent-to-renderer IR (schema version 2.0)

Write UTF-8 JSON satisfying `schema/figure_ir.schema.json`. This is ChartTrace's internal handoff, not the platform case schema. The native Agent must derive it from current materials; never copy an example merely because a filename or scientific label looks familiar.

## Common identity and evidence

Required top-level fields: `schema_version:"2.0"`, `mode:"chart"` or `"edit"`, `sources`, `canvas`, `evidence`. Preserve `case_id` when supplied.

- `sources`: `{id,path,sha256,version}`. Paths are input-relative, contained and non-symlinked. Hash actual bytes; use `version:null` when unknown. Include the task when it supports constraints.
- `evidence`: `{id,source_id,locator,quote/raw_value,claim,basis}`. Text uses 1-based `line_start,line_end`; PDF uses physical `page` and still needs visual review; SVG uses `element_id`; tables use `row,column`, plus `sheet` and `header_row` where applicable. Table `row` is the physical source row (ordinary CSV header is row 1). `raw_value` must equal the actual source cell. Quote matching verifies location only, never scientific entailment.
- `canvas`: `{width_mm,height_mm,dpi,language,color_space:"RGB",font_family}`. Use the workorder's physical dimensions and language. The renderer uses four SVG units/mm and real PNG DPI metadata.
- `uncertainty`: `{element_id,detail,blocking,evidence_ids}`. Missing, ambiguous, contradicted and failed are different. Blocking uncertainty prevents completion. Human confirmation remains `not_obtained` unless actually obtained.

Every chart and panel needs `evidence_ids` covering the workorder and source semantics. The renderer verifies all actual cells even when only representative cell evidence is listed. More precise evidence is better for native review.

## Source-driven chart mode

`chart` has `evidence_ids`, `panels`, optional `columns` (panel grid columns), `missing_tokens`, `series`, `footnote`, `allow_unplottable` and `data_edits`.

Each panel supports:

```json
{
  "id":"safe_panel_id", "title":"Actual panel title",
  "source_id":"D", "sheet":"Actual sheet", "header_row":1,
  "kind":"line | scatter | bar",
  "x_column":"actual x field", "y_column":"actual numeric y field",
  "series_column":"actual group field", "series_label":"only for an ungrouped panel",
  "lower_column":"absolute lower endpoint", "upper_column":"absolute upper endpoint",
  "where":{"actual_filter_column":"exact source string"},
  "x_label":"Time", "x_unit":"h", "y_label":"Response", "y_unit":"mV",
  "x_scale":"linear | log | category", "y_scale":"linear | log",
  "x_reverse":false, "y_reverse":false,
  "x_domain":[0,10], "y_domain":[0,20],
  "category_order":["source category 1","source category 2"],
  "line_order":"source | x", "legend_position":"right | bottom | none",
  "show_values":true, "evidence_ids":["W","D-cell"]
}
```

Only `source_id,x_column,y_column,x_label,y_label,evidence_ids` are universally required; choose all scientifically consequential fields explicitly. `where` is exact row selection, not regex extraction. If a multi-sheet workbook is supplied, `sheet` is required. Empty/duplicate headers and missing selected columns fail. A JSON table is a flat record array, a `{records:[...]}` wrapper, or a key selected with `sheet`.

- **Line/scatter:** numeric linear/log or categorical x; linear/log y. Line segments join only adjacent observed rows of one series in the selected order and reset after every missing/unplottable row. Points, intervals and lines have separate stable IDs.
- **Grouped bar:** categorical x, linear y, true zero baseline, exactly one row per category-series pair. Real zero is a thick colored baseline line; negative bars extend below zero. Log bars, numeric histogram bins and aggregation are rejected.
- **Intervals:** both lower and upper columns are required together. They are absolute endpoints in the y source unit, not multipliers/SD/SEM. Missing both endpoints is retained as `error_status:"missing"`; only one missing, reversed endpoints or y outside its interval fails. All endpoints enter automatic domains; explicit-domain outliers become disclosed unplottable records instead of being clipped.
- **NA:** `missing_tokens` are exact strings, default `["","NA"]`. Missing y gets an NA indicator when x is placeable; missing x remains a mapped disposition without an invented position. NA is never zero.
- **Log/limits:** nonpositive log values and explicit-domain outliers remain in `data_map.json` with reasons. They block unless the actual workorder explicitly permits omission and `allow_unplottable:true` is set. No epsilon substitution or clipping.
- **Conversions:** `x_conversion`/`y_conversion` are `{scale,offset,source_unit,target_unit,formula}`. Only `converted = parsed * scale + offset` is supported. Original and effective cell text, parsed value and converted value are separate. Nonidentity conversions make displayed value labels use converted target-unit numbers.

`chart.series` optionally fixes order and encoding using `{value,label,id,color}` entries; `value` is the exact source series string. It must cover every selected series exactly once. For panels without `series_column`, the panel ID is the internal series value and `series_label` supplies the display label. If omitted, series are derived in actual source/panel order with an RGB palette. The same encoding object drives marks and legends. Style colors are not scientific classifications.

## Exact data edits and generated-chart revisions

`chart.data_edits` is a list of:

```json
{"source_id":"D","sheet":"optional actual sheet","row":7,"column":"actual field",
 "old_value":"exact current source text","new_value":"exact effective replacement",
 "evidence_ids":["authorized correction evidence"],"reason":"actual reason"}
```

The old value is checked against the immutable source. Both original and effective values are retained, and affected source tables are emitted as `edited_data_N.csv`. This is not permission to “correct” an inconvenient observation without explicit evidence.

For a rebuild of an existing generated chart, set:

```json
"revision_of":{"figure_sha256":"prior actual hash","data_map_sha256":"prior actual hash",
               "ir_sha256":"prior actual hash","data_unchanged":true}
```

Use `data_unchanged:false` with explicit data edits. The engine requires the exact prior output in the output directory, compares data keys/raw and converted values/status/units/series, rejects unauthorized semantic changes and logs passive geometry/layout changes. Changing source data directly does not satisfy this mechanism.

## Existing-SVG edit mode

Use `mode:"edit"`, `edit_source_id` and `edits`. The original is hashed, parsed for unsafe/active content and copied to `original.svg`; before previews are rendered. Each edit is:

- `{target_id,operation:"set_text",old_value,new_value,evidence_ids,reason}` for a leaf `text`/`tspan`; or
- `{target_id,operation:"set_attribute",attribute,old_value,new_value,evidence_ids,reason}` for a leaf shape/text. Allowed attributes: `x,y,cx,cy,width,height,fill,stroke,stroke-width,font-size,font-family`.

Preconditions are exact; absent old attributes use `old_value:null`. Shared definitions, containers, transforms and numerical path changes are rejected. Canonical ordered XML/attributes/meaningful text must remain identical outside the authorized fields. This preserves non-target scientific marks, but cannot establish the meaning of an unknown input SVG or safely coordinate arbitrary numerical edits; use actual source data and chart mode instead.

## Output adaptation

`result_bindings`, `result_fields` and `output_names` are defined in `rules/contract.md`. They expose real generated artifacts/findings only and cannot override status, evidence or checker results. The synthetic `examples/ir.json` is a renderer fixture, never a general extraction template or official answer.
