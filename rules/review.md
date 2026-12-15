# Real native review and bounded repair

Reread the current workorder and actual sources, then open the actual `figure.svg`, `figure.png` and a render of `figure.pdf`. For an existing-SVG edit also open `before.png`/`before.pdf`, the original XML and `edit_audit.json`. Do not review only the IR, a data map, a quote matcher or a structural check.

For every panel, verify source rows and scientific labels, x/y/series assignment, units and affine conversion, scales/direction/ticks, category order, NA versus true zero, error endpoints and meaning, line gaps/adjacency, legend identity/color, required workorder coverage and absence of invented statistics. At final physical size inspect glyph coverage/substitution, spelling, wrapping, overlap, clipping, contrast, legend position, page dimensions, editable SVG text and real PDF/PNG usability. Inspect original/effective values and passive geometry after a data correction; style-only edits require unchanged scientific values.

After actual inspection, write `review.json`:

```json
{
  "figure_sha256":"actual output/figure.svg hash",
  "ir_sha256":"actual output/figure_ir.json hash",
  "preview_sha256":"actual output/figure.png hash",
  "reviewer":"actual same-Agent or independent review, honestly described",
  "review_method":"actual files and PDF rendering tool inspected",
  "semantic_review":{"status":"supported","items":[
    {"element_id":"chart","status":"supported","reason":"specific whole-chart source judgement"},
    {"element_id":"actual panel ID","status":"supported","reason":"specific panel/source judgement"}
  ]},
  "visual_review":{"status":"pass","observations":["specific observed preview details"]},
  "coverage":{"status":"pass","detail":"every workorder element checked; unknowns explained"},
  "uncertainty":[]
}
```

Chart reviews require `chart` and every panel ID. Existing-SVG edits require every target ID instead. Items marked contradicted, ambiguous or not reviewed do not count as supported. Nonblocking limitations (for example a visually verified CJK collection-face substitution) must be explicit; unsupported required content and unreadable sources are blocking. Never claim an independent second reviewer, human approval or official baseline comparison unless it actually occurred.

Hashes bind the review to current artifacts. Any rebuild or manual change requires new previews, a new review and new hashes. A source-cell quote or schema pass never establishes scientific entailment.

For failure, retain the actual defective outputs under `work/revisions/`, identify the mark/panel/source row and exact fix, revise the native IR or authorized patch, rebuild, reopen and re-review. Default maximum: two targeted repair rounds. If a renderer cannot express the required figure, a font cannot cover its labels, the budget expires or evidence remains ambiguous, stop with an honest incomplete delivery rather than dropping data, changing units or manufacturing exports.
