## 本轮方法参考

只研究公开工作方法，统一由本地独立实现。未复制项目代码、提示词、示例资产或模板，未运行上游脚本。引用并不表示拥有再分发授权。

- [Haojae/scipilot-figure-skill](https://github.com/Haojae/scipilot-figure-skill/blob/43098ddb9e6a6d142218540c114f9ed38922fc42/SKILL.md) · 多系列读数必须保留单位、误差定义和实际样本来源。
- [dazhiyang/scientific-plotting-skill](https://github.com/dazhiyang/scientific-plotting-skill/blob/980cbf9328b4224268dd5fff99c1f2f8158e69cc/SKILL.md) · 在物理宽度下比较字级和多面板对齐。

# V4 方法来源

2026-12-15 阅读下列固定版本的 GitHub 源文件，仅研究方法，未复制上游代码、模板或资源。Matplotlib 采用其项目许可证，Vega-Lite 采用 BSD-3-Clause。运行时不访问网络。

- [lib/matplotlib/axes/_axes.py](https://github.com/matplotlib/matplotlib/blob/5a61a78b8cdb783ce582ae9c87381d486e77e3ce/lib/matplotlib/axes/_axes.py#L4570-L4770)，Git blob 24e4ca7d0a67fd0bcaaeca60d118da4e415f2fe7。五数摘要与原始样本分开处理。lib/charts.py 与 lib/publication.py 只画已报告的端点、中位数与四分位数。
- [src/compile/scale/domain.ts](https://github.com/vega/vega-lite/blob/3b5f5d4c3f084420d8abbbfc7a8dd5bdbf7b1adc/src/compile/scale/domain.ts#L173-L214)，Git blob 24e2a8097265c2009d11aea3c469ade9068fb932。区分指定范围与推导范围。lib/publication.py 对同单位的面板统一范围，拒绝冲突配置。
- [lib/matplotlib/backends/backend_svg.py](https://github.com/matplotlib/matplotlib/blob/5a61a78b8cdb783ce582ae9c87381d486e77e3ce/lib/matplotlib/backends/backend_svg.py#L1354-L1375)，Git blob 00790ab698de5c4742c0970cc53405b681751974。核对文本保留与图形路径的区别。生成的 SVG 保留可编辑 text 元素，交付前另查 PDF。
- [lib/matplotlib/transforms.py](https://github.com/matplotlib/matplotlib/blob/5a61a78b8cdb783ce582ae9c87381d486e77e3ce/lib/matplotlib/transforms.py#L1732-L1742)，Git blob 6ce4543c570d3d4de5068c86e3d9c137e91a716a。导出后重新校准。lib/trace_chart.py 使用实际刻度验证样本标签、端帽和四分位框。

## V3 method provenance

[vega/vega-lite / src/compile/scale/domain.ts](https://github.com/vega/vega-lite/blob/3b5f5d4c3f084420d8abbbfc7a8dd5bdbf7b1adc/src/compile/scale/domain.ts#L172-L223) at 3b5f5d4c3f084420d8abbbfc7a8dd5bdbf7b1adc, Git blob 24e2a8097265c2009d11aea3c469ade9068fb932. BSD-3-Clause

The distinction between explicit data domains and derived ones informed the heatmap range checks. Consulted for design only. No source files, fragments, prompts, assets or executable dependencies were imported from this repository. All new runtime logic was written locally. Runtime is offline.

## Earlier submission history (claims below refer to the earlier version only)

# Sources, internal reuse and implementation boundaries

Read 2026-12-14 from the task-provided `OPEN_SOURCE.md` and `AGENT_PROMPT.md`. No upstream source, artwork, template, font or Skill text was fetched, copied or redistributed for this task. No network access, credentials, installation, upload or publication was used. The links below are provenance references, not this entry's GitHub link.

## Independently implemented methods from provided reading cards

| Provided reference and fixed material | Method independently implemented here | Destination and verification boundary |
|---|---|---|
| Matplotlib `Transform.inverted`, commit `5a61a78b8cdb783ce582ae9c87381d486e77e3ce`, `lib/matplotlib/transforms.py#L1732-L1742`, Matplotlib license ([source](https://github.com/matplotlib/matplotlib/blob/5a61a78b8cdb783ce582ae9c87381d486e77e3ce/lib/matplotlib/transforms.py#L1732-L1742)) | Recompute final-layout geometry rather than caching a data transform; compose nested SVG affine transforms and calibrate from actual exported tick marks before inverting points/bars/intervals. | `lib/charts.py`: `parse_transform`, `transforms`, `fit_calibration`, `invert_screen`, `verify_chart`. Tested on nested panel translations, log and reversed axes, and an intentional six-unit point displacement. No Matplotlib transform source was copied. |
| Vega-Lite `parseDomainForChannel`, commit `3b5f5d4c3f084420d8abbbfc7a8dd5bdbf7b1adc`, `src/compile/scale/domain.ts#L173-L214`, BSD-3-Clause ([source](https://github.com/vega/vega-lite/blob/3b5f5d4c3f084420d8abbbfc7a8dd5bdbf7b1adc/src/compile/scale/domain.ts#L173-L214)) | Keep central values, absolute lower/upper endpoints, scale, direction and units separate; include central and interval endpoints in automatic domains; never silently shorten an interval. | `lib/charts.py`: `prepare_records`, `make_axis`, `axis_map`. Explicit-domain outliers are disclosed as unplottable rather than clipped. |
| pdfplumber `TableFinder`, commit `af4c1b149d736e876197c345a6b0378d17b3d189`, `pdfplumber/table.py#L577-L602`, MIT ([source](https://github.com/jsvine/pdfplumber/blob/af4c1b149d736e876197c345a6b0378d17b3d189/pdfplumber/table.py#L577-L602)) | Only the caution that table extraction requires header/unit/footnote and visual review was adopted. No table-finder algorithm was copied or claimed. | `run.py prepare` uses Poppler text indexing when available and `materials.json` marks PDF pages for native review. pdfplumber was unavailable and was not run. Direct chart tables are CSV/TSV/JSON/XLSX; PDF transcription remains a native/manual limitation. |
| Matplotlib SVG backend `draw_text`, commit `5a61a78b8cdb783ce582ae9c87381d486e77e3ce`, `lib/matplotlib/backends/backend_svg.py#L1354-L1375`, Matplotlib license ([source](https://github.com/matplotlib/matplotlib/blob/5a61a78b8cdb783ce582ae9c87381d486e77e3ce/lib/matplotlib/backends/backend_svg.py#L1354-L1375)) | Keep master-SVG labels as real text/tspans rather than paths, check font cmap coverage and reopen actual PDF/PNG instead of treating a font setting as proof. | `lib/charts.py` text creation; `lib/graphics.py` `_font`, export and Poppler checks; `run.py` editable-text checks. Chinese fallback and collection-face limitations are reported explicitly. |

## Author-owned internal code reuse

With the task's explicit authorization, the general input-isolation, JSON-contract, safe-SVG patch and strict export modules were copied from the author's own prior `scifigure-guard` submission for a different challenge, then adapted independently in this task. `run.py`, `lib/core.py` and `lib/graphics.py` are modified; `lib/charts.py`, `lib/table.py`, `lookup.py`, schema, chart rules and examples are task02-specific. There is no cross-task import, path, package or runtime dependency. All development tests were rerun here. The prior task's GitHub URL and submission artifacts were deliberately excluded.

## Installed libraries actually called

- **Matplotlib 3.10.9** (Agg, paths/patches/text, PDF/PNG writer, font discovery) and **Pillow 12.2.0** (font measurement, PNG decode/metadata/pixel checks) provide the strict fallback export.
- **fontTools 4.62.1** parses cmap/name tables and SVG paths for the fallback. Font collections are checked at face 0; this limitation is disclosed.
- **jsonschema 4.25.1** validates IR and actual output contracts; **openpyxl 3.1.5** reads XLSX without executing formulas. Cached formula values are required.
- **Python 3.12.4 standard library** performs deterministic CSV/TSV/JSON parsing, hashing, XML construction/parsing, affine geometry and source-preserving patches.
- **Poppler** commands actually present (`pdfinfo`, `pdffonts`, `pdfimages`, `pdftoppm`) inspect page dimensions, embedded fonts, raster-image absence and real PDF previews. CairoSVG, pdfplumber, PyMuPDF, Inkscape and rsvg-convert were unavailable in development and are not required by the tested path.

`probe` records actual runtime versions/commands instead of assuming these development versions. Licenses for installed libraries remain with those host installations; no binaries or third-party license texts are redistributed here. Exact upstream license obligations for the referenced methods were reviewed only to the extent documented in the provided reading cards. No source code from those projects is included.

No public project URL is supplied, `GITHUB_URL.txt` is intentionally absent, and no GitHub bonus or official-harness result is claimed.
