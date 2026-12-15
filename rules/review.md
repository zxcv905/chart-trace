# Current review protocol

Use the generated /app/output/review_template.json as the complete list of fields and element IDs. Copy it to /app/work/review.json only after rendering. Preserve all four hashes including proof_sha256. Open the real PNG, thumbnail and PDF (pdf-view.png is its local raster when available). For edits open original XML, before PNG/PDF, edit audit and the delta. Compare each ID with actual evidence in trace.json and original materials.
Record reviewer, review_method, semantic_review.status and one item per listed ID with concrete reason and source location. Only supported items can pass. Record visual_review, pdf_review and, for edits, before_review with status and specific observations arrays. Set coverage.status and coverage.detail against the requested outputs. Disclose uncertainty. A clean review uses supported for semantics and pass for checked views and coverage. Leave incomplete work unresolved. Never auto-sign. The first build deliberately awaits review. Run verify after inspection. A changed source, render, map or evidence file requires a fresh build, inspection and review. Use an empty output directory for a new case. For revision_of keep the prior SVG, data map and IR in the same output directory until build reads and archives them.

# Real native review and bounded repair

Reread the current workorder and actual sources, then open the actual `figure.svg`, `figure.png` and a render of `figure.pdf`. For an existing-SVG edit also open `before.png`/`before.pdf`, the original XML and `edit_audit.json`. Do not review only the IR, a data map, a quote matcher or a structural check.

For every panel, verify source rows and scientific labels, x/y/series assignment, units and affine conversion, scales/direction/ticks, category order, NA versus true zero, error endpoints and meaning, line gaps/adjacency, legend identity/color, required workorder coverage and absence of invented statistics. At final physical size inspect glyph coverage/substitution, spelling, wrapping, overlap, clipping, contrast, legend position, page dimensions, editable SVG text and real PDF/PNG usability. Inspect original/effective values and passive geometry after a data correction; style-only edits require unchanged scientific values.

After actual inspection, write `review.json`:

Use every field in the emitted review_template.json, including proof_sha256, pdf_review and the edit-specific before_review.

Chart reviews require `chart` and every panel ID. Existing-SVG edits require every target ID instead. Items marked contradicted, ambiguous or not reviewed do not count as supported. Nonblocking limitations (for example a visually verified CJK collection-face substitution) must be explicit; unsupported required content and unreadable sources are blocking. Never claim an independent second reviewer, human approval or official baseline comparison unless it actually occurred.

Hashes bind the review to current artifacts. Any rebuild or manual change requires new previews, a new review and new hashes. A source-cell quote or schema pass never establishes scientific entailment.

For failure, retain the actual defective outputs under `work/revisions/`, identify the mark/panel/source row and exact fix, revise the native IR or authorized patch, rebuild, reopen and re-review. Default maximum: two targeted repair rounds. If a renderer cannot express the required figure, a font cannot cover its labels, the budget expires or evidence remains ambiguous, stop with an honest incomplete delivery rather than dropping data, changing units or manufacturing exports.
