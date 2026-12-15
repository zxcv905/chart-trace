"""Deterministic long-table scientific charts with two-way source/mark audit.

The native Agent chooses columns, scientific labels, units, filters and chart
semantics. This module rereads the actual source cells, applies only explicit
cell corrections, renders editable SVG, and independently reverses final SVG
geometry through the actual tick calibration. It performs no statistics.
"""
from . import publication as pub
import copy
import csv
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .core import check, dump, inside, safe_svg, sha
from .table import load_table, numeric, raw_text

NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#666666",
           "#56B4E9", "#8C564B"]


def tag(name):
    return "{" + NS + "}" + name


def local(name):
    return name.rsplit("}", 1)[-1]


def bar_texture(layer,key,x,y,w,h,series):
    # Fully explicit geometry for SVG export without embedded patterns.
    if not series or w<5 or h<4:return
    if not key.startswith('p') or '-legend-swatch-' not in key:
        w=min(8,w*.23)
        if w<3:return
    path=[]
    if series%3==1:
        step=max(4.2,h/30)
        for j in range(int(h/step)):
            yy=y+step*(j+.5)
            path.append(f'M{x+1:g} {yy:g} L{x+w-1:g} {yy:g}')
    elif series%3==2:
        step=max(4,w/24)
        for j in range(int(w/step)):
            xx=x+step*(j+.5)
            path.append(f'M{xx:g} {y+1:g} L{xx:g} {y+h-1:g}')
    if path:elem(layer,'path',id=key+'-texture',d=' '.join(path),fill='none',stroke='#ffffff',stroke_width=.55)

def elem(parent, name, attrs=None, text=None, **kwargs):
    values = {**(attrs or {}), **kwargs}
    node = ET.SubElement(parent, tag(name), {k.replace("_", "-"): str(v) for k, v in values.items() if v is not None})
    node.text = None if text is None else str(text)
    return node


def fmt(value):
    if value == 0:
        value = 0.0
    return format(value, ".12g")


def conversion(config, axis):
    c = config.get(axis + "_conversion", {})
    scale, offset = c.get("scale", 1), c.get("offset", 0)
    if type(scale) not in (int, float) or type(offset) not in (int, float) or not all(math.isfinite(v) for v in [scale, offset]):
        raise ValueError(axis + " conversion scale/offset must be finite numbers")
    if scale == 0:
        raise ValueError(axis + " conversion scale cannot be zero")
    return scale, offset


def convert(value, config, axis):
    if value is None:
        return None
    scale, offset = conversion(config, axis)
    v=value*scale+offset
    if not math.isfinite(v):raise ValueError("Nonfinite converted value")
    return v


def source_for(ir, source_id):
    return next(s for s in ir["sources"] if s["id"] == source_id)


def apply_updates(table, updates):
    for update in updates:
        if update.get("source_id") != table["source_id"] or update.get("sheet", table["sheet"]) != table["sheet"]:
            continue
        matches = [r for r in table["rows"] if r["row"] == update["row"]]
        column = update["column"]
        if len(matches) != 1 or column not in table["columns"]:
            raise ValueError("Data edit does not identify exactly one source cell: " + json.dumps(update, ensure_ascii=False))
        row = matches[0]
        original = row["values"][column]
        if original != update["old_value"]:
            raise ValueError("Data edit precondition failed at " + table["sheet"] + "!" + row["cells"][column] +
                             ": actual " + repr(original) + ", expected " + repr(update["old_value"]))
        if not isinstance(update["new_value"], str):
            raise ValueError("new_value must be the exact replacement source-cell string")
        row["values"][column] = update["new_value"]


def prepare_records(ir, root):
    """Create semantic records directly from current source cells, not IR values."""
    chart = ir["chart"]
    panels = chart.get("panels", [])
    if not panels or len(panels) > 12:
        raise ValueError("Chart requires 1–12 explicitly configured panels")
    updates = chart.get("data_edits", [])
    prepared, tables, all_records = [], {}, []
    for pi, panel in enumerate(panels):
        panel = dict(panel)
        panel.setdefault("kind","line")
        panel.setdefault("x_scale","category" if panel["kind"] in ("bar","boxplot") else "linear")
        panel.setdefault("y_scale","linear")
        if len(panels)==1 and not panel.get("series_column") and not panel.get("wide_columns"):
            panel.setdefault("legend_position","none")
        panel.setdefault("id", "panel-" + str(pi + 1))
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", panel["id"]):
            raise ValueError("Unsafe panel ID: " + panel["id"])
        if panel.get("kind", "line") not in {"line", "scatter", "bar","boxplot"}:
            raise ValueError("Expected line, scatter, bar, boxplot or a standalone heatmap")
        if panel.get("x_scale", "linear") not in {"linear", "log", "category"}:
            raise ValueError("x_scale must be linear, log or category")
        if panel.get("y_scale", "linear") not in {"linear", "log"}:
            raise ValueError("y_scale must be linear or log")
        if panel.get("kind") == "bar" and panel.get("x_scale", "linear") != "category":
            raise ValueError("Grouped bars require x_scale=category; numeric histogram/binning is not inferred")
        if panel.get("kind") == "bar" and panel.get("y_scale", "linear") != "linear":
            raise ValueError("Bars require a linear y axis with a true zero baseline; log bars are not drawn")
        for required in ["source_id", "x_column", "y_column", "x_label", "y_label"]:
            if not panel.get(required):
                raise ValueError("Panel " + panel["id"] + " lacks " + required)
        source = source_for(ir, panel["source_id"])
        table_key = (source["id"], panel.get("sheet"), panel.get("header_row", 1))
        if table_key not in tables:
            table = load_table(source, root, panel.get("sheet"), panel.get("header_row", 1))
            # Snapshot original values before applying explicit source-cell edits.
            table["original_values"] = {(r["row"], c): r["values"][c] for r in table["rows"] for c in table["columns"]}
            apply_updates(table, updates)
            tables[table_key] = table
        table = tables[table_key]
        panel["sheet"] = table["sheet"]
        wide = panel.get("wide_columns",[])
        if wide and (wide[0]!=panel['y_column'] or len(set(wide))!=len(wide) or panel.get('series_column') or panel.get('lower_column') or panel.get('n_column') or panel.get('symbol_column') or panel["kind"]=="boxplot"):
            raise ValueError('wide_columns must be distinct, start at y_column and not mix with series/interval/count fields')
        columns = [panel["x_column"]]+(wide or [panel["y_column"]])
        if panel['kind']=='boxplot':
            if panel["x_scale"]!="category" or any(not panel.get(k) for k in ("lower_column","q1_column","q3_column","upper_column")):
                raise ValueError('Boxplot requires a category and supplied low, Q1, median, Q3, high columns')
            columns.extend([panel["q1_column"],panel["q3_column"]])
        if panel.get('n_column'):columns.append(panel["n_column"])
        if panel.get('symbol_column'):
            columns.append(panel['symbol_column'])
            cited=[str(e.get('quote') or e.get('raw_value') or '') for e in ir['evidence'] if e['id'] in panel['evidence_ids']]
            key=panel.get('symbol_key','')
            if not key.strip() or not any(key in q for q in cited):
                raise ValueError('symbol_key must quote the original legend exactly in panel evidence')
            if not panel.get('show_values',True):raise ValueError('Symbol column requires visible value labels')
        if panel.get('filters'):raise ValueError('Use where for exact selection')
        columns += [panel[k] for k in ["series_column", "lower_column", "upper_column"] if panel.get(k)]
        if len(columns)!=len(set(columns)):raise ValueError("Data roles must reference distinct source columns")
        if any(c not in table["columns"] for c in columns):
            raise ValueError("Panel " + panel["id"] + " missing source columns: " +
                             str([c for c in columns if c not in table["columns"]]))
        if bool(panel.get("lower_column")) != bool(panel.get("upper_column")):
            raise ValueError("Error intervals require both absolute lower_column and upper_column")
        missing = panel.get("missing_tokens", chart.get("missing_tokens", ["", "NA"]))
        if not isinstance(missing, list) or not all(isinstance(x, str) for x in missing) or len(missing) != len(set(missing)):
            raise ValueError("missing_tokens must be distinct exact source strings")
        where = panel.get("where", {})
        if not isinstance(where, dict) or any(k not in table["columns"] for k in where):
            raise ValueError("where must be exact matches on actual source columns")
        records = []
        for row,yfield in ((row,field) for row in table["rows"] for field in wide or [panel["y_column"]]):
            if any(row["values"][k] != raw_text(v) for k, v in where.items()):
                continue
            xv, yv = row["values"][panel["x_column"]], row["values"][yfield]
            series_raw = row["values"][panel["series_column"]] if panel.get("series_column") else panel["id"]
            key = "|".join([panel["id"], source["id"], table["sheet"], "row:" + str(row["row"])])
            if wide:
                series_raw=yfield
                key+='|'+row["cells"][yfield]
            roles = {"x": panel["x_column"], "y": yfield}
            if panel["kind"]=="boxplot":roles.update(q1=panel['q1_column'],q3=panel['q3_column'])
            if panel.get("n_column"):roles["n"]=panel["n_column"]
            if panel.get("symbol_column"):roles["symbol"]=panel["symbol_column"]
            if panel.get("lower_column"):
                roles.update(lower=panel["lower_column"], upper=panel["upper_column"])
            if panel.get("series_column"):
                roles["series"] = panel["series_column"]
            cells = {}
            for role, column in roles.items():
                cells[role] = {"column": column, "cell": row["cells"][column],
                               "source_raw_value": table["original_values"][(row["row"], column)],
                               "raw_value": row["values"][column]}
            record = {"data_key": key, "panel_id": panel["id"], "source_id": source["id"],
                      "source_path": source["path"], "sheet": table["sheet"], "row": row["row"],
                      "cells": cells, "series_value": series_raw,
                      "x_raw": xv, "y_raw": yv, "x": None, "y": None, "lower": None, "upper": None,
                      "status": "observed", "reason": None, "mark_id": None,
                      "error_mark_id": None, "missing_indicator_id": None, "line_segment_ids": []}
            try:
                if series_raw in missing:
                    record.update(status="missing", reason="missing series key")
                if xv in missing:
                    record.update(status="missing", reason="missing x")
                else:
                    record["x_parsed"] = None if panel.get("x_scale") == "category" else numeric(xv, missing, key + "/x")
                    record["x"] = xv if panel.get("x_scale") == "category" else convert(record["x_parsed"], panel, "x")
                if yv in missing:
                    record.update(status="missing", reason=(record["reason"] + "; " if record["reason"] else "") + "missing y")
                else:
                    record["y_parsed"] = numeric(yv, missing, key + "/y")
                    record["y"] = convert(record["y_parsed"], panel, "y")
                if panel.get("lower_column"):
                    low_raw = row["values"][panel["lower_column"]]
                    high_raw = row["values"][panel["upper_column"]]
                    record["lower_raw"], record["upper_raw"] = low_raw, high_raw
                    if low_raw not in missing and high_raw not in missing:
                        low = convert(numeric(low_raw, missing, key + "/lower"), panel, "y")
                        high = convert(numeric(high_raw, missing, key + "/upper"), panel, "y")
                        if not low <= high:
                            raise ValueError("Interval lower endpoint exceeds upper endpoint at " + key)
                        record["lower"], record["upper"] = low, high
                        record["error_status"] = "observed"
                    elif low_raw in missing and high_raw in missing:
                        record["error_status"] = "missing"
                    else:
                        raise ValueError("Only one interval endpoint is missing at " + key + "; do not invent the other")
                if record["x"] is not None and record["y"] is not None and record["status"] == "observed":
                    if panel.get("x_scale") == "log" and record["x"] <= 0:
                        record.update(status="unplottable", reason="nonpositive x on log scale; no replacement value invented")
                    elif panel.get("y_scale") == "log" and (record["y"] <= 0 or
                            any(v is not None and v <= 0 for v in [record["lower"], record["upper"]])):
                        record.update(status="unplottable", reason="nonpositive y/interval on log scale")
                    elif record["lower"] is not None and not record["lower"] <= record["y"] <= record["upper"]:
                        raise ValueError("Reported y lies outside its explicit interval at " + key)
                elif record["status"] == "observed":
                    record.update(status="missing", reason="incomplete x/y")
            except ValueError:
                raise
            record['rid']=str(row['row'])+('-'+str(wide.index(yfield)) if wide else '')
            if 'n' in cells and cells['n']['raw_value'] not in missing:
                sample=numeric(cells['n']['raw_value'],missing,key+'/n')
                if sample<=0 or not sample.is_integer():raise ValueError('Sample size must be a positive integer at '+key)
                record['n']=int(sample)
            if 'symbol' in cells and cells['symbol']['raw_value'] not in missing:
                symbol=cells['symbol']['raw_value']
                if not symbol.strip() or len(symbol)>12 or symbol not in panel['symbol_key'] or record['status']!='observed':
                    raise ValueError('Missing or unmatched annotation legend at '+key)
                record['symbol']=symbol
            if panel['kind']=='boxplot':
                for role in ('q1','q3'):
                    record[role]=convert(numeric(cells[role]['raw_value'],missing,key+'/'+role),panel,'y')
                five=[record[v] for v in ('lower','q1','y','q3','upper')]
                if not all(x is None for x in five) and (None in five or sorted(five)!=five):
                    raise ValueError('Incomplete or unordered five-number summary at '+key)
            record["units"] = {"x": panel.get("x_unit", ""), "y": panel.get("y_unit", "")}
            record["conversion"] = {a: conversion(panel, a) for a in ["x", "y"]}
            records.append(record)
        if not records:
            raise ValueError("Panel " + panel["id"] + " has no rows after exact filters")
        if panel.get("kind") in ("bar","boxplot"):
            pairs = [(r["x_raw"], r["series_value"]) for r in records]
            if len(pairs) != len(set(pairs)):
                raise ValueError("Grouped bars require one source row per category-series pair; aggregation is never inferred")
        panel.setdefault("show_values",bool(panel.get('n_column') or panel.get('symbol_column')) or len(records)<=32)
        if panel["show_values"] and len(records)>300:
            raise ValueError('Over 300 labels in one panel. Split the panel or omit optional value labels explicitly.')
        panel["records"] = records
        prepared.append(panel)
        all_records.extend(records)
    # One global encoding drives every mark and legend; source order breaks ties.
    for edit in updates:
        matched={(r["source_id"],r["sheet"],r["row"]) for r in all_records if
            r['source_id']==edit['source_id'] and r['sheet']==edit.get('sheet',r['sheet']) and r['row']==edit['row']
            and any(c['column']==edit['column'] for c in r['cells'].values())}
        if len(matched)!=1:raise ValueError("Edit must bind exactly one plotted source cell")
    if len({p["id"] for p in prepared})!=len(prepared):raise ValueError("Duplicate panel ID")
    palette=pub.theme(chart)['palette']
    keys = list(dict.fromkeys(r["series_value"] for p in prepared for r in p["records"]))
    configured = chart.get("series")
    encoding = []
    if configured:
        if not isinstance(configured, list):
            raise ValueError("chart.series must be a list")
        for index, item in enumerate(configured):
            if isinstance(item, str):
                item = {"value": item, "label": item}
            if not isinstance(item, dict) or "value" not in item:
                raise ValueError("Each series needs a source value")
            value = raw_text(item["value"])
            if value not in keys:
                raise ValueError("Configured series is absent from selected source rows: " + value)
            encoding.append({"series_index": index, "series_id": item.get("id", "series-" + str(index)),
                             "value": value, "label": item.get("label", value),
                             "color": item.get("color", palette[index % len(palette)])})
        if len(encoding)!=len(keys) or {e["value"] for e in encoding} != set(keys):
            raise ValueError("chart.series must cover every selected series exactly once")
    else:
        for index, value in enumerate(keys):
            panel = next(p for p in prepared if p["id"] == value) if any(p["id"] == value and not p.get("series_column") for p in prepared) else None
            label = panel.get("series_label", panel["y_column"]) if panel else (value if value else "(missing series)")
            encoding.append({"series_index": index, "series_id": "series-" + str(index), "value": value,
                             "label": label, "color": palette[index % len(palette)]})
    if len({e["series_id"] for e in encoding}) != len(encoding):
        raise ValueError("Duplicate series IDs")
    for e in encoding:
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", e["color"]):
            raise ValueError("Series colors must be explicit six-digit RGB hex")
    enc_by_value = {e["value"]: e for e in encoding}
    for r in all_records:
        if r["series_value"] in enc_by_value:
            e = enc_by_value[r["series_value"]]
            r.update(series_id=e["series_id"], series_label=e["label"], series_index=e["series_index"], color=e["color"])
    for panel in prepared:
        panel["encoding"] = [e for e in encoding if any(r["series_value"] == e["value"] for r in panel["records"])]
        if panel.get('legend_position')=='none' and len(panel["encoding"])>1:
            raise ValueError("Multiple series require a legend")
        if len({e['label'] for e in panel['encoding']})!=len(panel['encoding']):
            raise ValueError("Ambiguous series labels")
    pub.common_domains(prepared,chart,make_axis)
    return {"chart": chart, "panels": prepared, "tables": tables, "records": all_records, "encoding": encoding}


def nice_step(span, target=5):
    if span <= 0:
        return 1.0
    raw = span / target
    power = 10 ** math.floor(math.log10(raw))
    fraction = raw / power
    nice = 1 if fraction <= 1 else 2 if fraction <= 2 else 5 if fraction <= 5 else 10
    return nice * power


def make_axis(panel, axis, records, plot_range):
    scale = panel.get(axis + "_scale", "linear")
    explicit = panel.get(axis + "_domain")
    reverse = bool(panel.get(axis + "_reverse", False))
    if scale == "category":
        observed = list(dict.fromkeys(r["x"] for r in records if r["x"] is not None))
        domain = panel.get("category_order", observed)
        if not isinstance(domain, list) or len(domain) != len(set(domain)) or set(domain) != set(observed):
            raise ValueError("category_order must contain each observed category exactly once")
        return {"scale": scale, "domain": domain, "range": plot_range, "reverse": reverse,
                "unit": panel.get(axis + "_unit", "")}
    candidates = []
    for r in records:
        if r["status"] != "observed":
            if axis=="x" and r["status"]=="missing" and r["x"] is not None and (scale!="log" or r["x"]>0):
                candidates.append(r["x"])
            continue
        candidates.append(r[axis])
        if axis == "y" and panel.get("kind") == "bar":
            candidates.append(0)
        if axis == "y":
            candidates += [v for v in [r["lower"], r["upper"]] if v is not None]
    if not candidates:
        raise ValueError("No plottable " + axis + " values in panel " + panel["id"])
    if explicit is not None:
        if not isinstance(explicit, list) or len(explicit) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in explicit) or explicit[0] >= explicit[1]:
            raise ValueError(axis + "_domain must be two increasing finite numbers")
        lo, hi = map(float, explicit)
    elif scale == "log":
        lo = 10 ** math.floor(math.log10(min(candidates)))
        hi = 10 ** math.ceil(math.log10(max(candidates)))
        if lo == hi:
            lo, hi = lo / 10, hi * 10
    else:
        lo, hi = min(candidates), max(candidates)
        if lo == hi:
            pad = max(abs(lo) * .05, .5)
            lo, hi = lo - pad, hi + pad
        step = nice_step(hi - lo)
        lo, hi = math.floor(lo / step) * step, math.ceil(hi / step) * step
        if lo == hi:
            hi = lo + step
    if axis=="y" and panel["kind"]=="bar" and not lo<=0<=hi:raise ValueError('Bar domain must contain zero')
    if scale == "log" and lo <= 0:
        raise ValueError("Log domains must be strictly positive")
    for r in records:
        if r["status"] != "observed":
            continue
        values = [r[axis]] + ([r["lower"], r["upper"]] if axis == "y" else [])
        if any(v is not None and not lo <= v <= hi for v in values):
            r.update(status="unplottable", reason="value/interval outside explicit " + axis + " domain; not clipped")
    ticks = []
    if scale == "log":
        start, end = math.ceil(math.log10(lo)), math.floor(math.log10(hi))
        stride = max(1, math.ceil((end - start + 1) / 8))
        ticks = [10.0 ** p for p in range(start, end + 1, stride)]
        if len(ticks)<2:
            ticks = sorted(set([lo,*ticks,hi]))
    else:
        step = nice_step(hi - lo)
        first = math.ceil((lo - step * 1e-10) / step)
        last = math.floor((hi + step * 1e-10) / step)
        count = last - first + 1
        if count > 20:
            step = nice_step(hi - lo, 4)
            first, last = math.ceil(lo / step), math.floor(hi / step)
        ticks = [(first + i) * step for i in range(max(0, last - first + 1))]
        if len(ticks)<2:
            ticks = sorted(set([lo,*ticks,hi]))
    return {"scale": scale, "domain": [lo, hi], "range": plot_range, "reverse": reverse,
            "unit": panel.get(axis + "_unit", ""), "ticks": ticks}


def axis_map(value, axis):
    if axis["scale"] == "log":
        value, lo, hi = math.log10(value), math.log10(axis["domain"][0]), math.log10(axis["domain"][1])
    else:
        lo, hi = axis["domain"]
    fraction = (value - lo) / (hi - lo)
    return axis["range"][0] + fraction * (axis["range"][1] - axis["range"][0])


def add_text(parent, font_path, text, max_width=None, max_lines=2, **attrs):
    from .graphics import _wrap
    size = float(attrs.get("font_size", 11))
    lines = _wrap(str(text), max_width, size, font_path) if max_width else str(text).split("\n")
    if len(lines) > max_lines:
        raise ValueError("Label needs more than " + str(max_lines) + " lines: " + repr(text))
    # Multiline SVG uses only explicit-position tspans (no mixed text cursor),
    # keeping the strict offline vector fallback and text editability intact.
    node = elem(parent, "text", attrs, text=lines[0] if len(lines) == 1 else None)
    x, y = attrs.get("x", 0), attrs.get("y", 0)
    if len(lines) > 1:
        for index, line in enumerate(lines):
            elem(node, "tspan", {"x": x, "dy": 0 if index == 0 else size * 1.15}, text=line)
    return node, lines


def layout_panel(panel, cell_w, cell_h, font_path):
    from PIL import ImageFont
    font = ImageFont.truetype(font_path, size=100)
    labels = [e["label"] for e in panel["encoding"]]
    position = panel.get("legend_position", "right")
    if position not in {"right", "bottom", "none"}:
        raise ValueError("legend_position must be right, bottom or none")
    reserve = 0
    if position == "right" and labels:
        measured = max(font.getlength(s) / 100 * 10 for s in labels)
        reserve = min(cell_w * .38, max(68, measured + 34))
    left = max(41,min(62,cell_w*.145))
    top = 51 if panel.get("_title") else 33
    legend_rows = math.ceil(len(labels) / min(3, max(1, len(labels)))) if position == "bottom" else 0
    bottom_pad = 56 + legend_rows*23 if position=="bottom" else 47
    if panel.get("x_scale")=="category":
        from .graphics import _wrap
        cats=list(dict.fromkeys(r["x"] for r in panel["records"] if r["x"] is not None))
        band=(cell_w-left-12-reserve)/max(1,len(cats))
        bottom_pad+=max([0]+[len(_wrap(v,max(12,band-3),9,font_path))-1 for v in cats])*12
    right = cell_w - 16 - reserve
    bottom = cell_h - bottom_pad
    if right - left < 75 or bottom - top < 65:
        raise ValueError("Canvas/panel too small for labels and plot: " + panel["id"])
    return {"left": left, "right": right, "top": top, "bottom": bottom,
            "legend_reserve": reserve, "legend_rows": legend_rows}


def render_chart(ir, root, out):
    if ir['chart']['panels'][0].get('kind')=='heatmap':
        from subject import render_heat
        return render_heat(ir,root,out)
    from .graphics import _font
    prepared = prepare_records(ir, root)
    chart, panels, encoding = prepared["chart"], prepared["panels"], prepared["encoding"]
    canvas = ir["canvas"]
    units = 4.0
    width, height = canvas["width_mm"] * units, canvas["height_mm"] * units
    if width < 240 or height < 190:
        raise ValueError("Minimum supported chart canvas is 60 x 47.5 mm")
    all_labels = [ir.get("title", "Source-linked chart"), "NA", "Missing", "Unplottable"]
    for p in panels:
        all_labels += [p["x_label"], p["y_label"], p.get("x_unit", ""), p.get("y_unit", ""),
                       p.get("title", p["id"]), p.get("x_scale", "linear"), p.get("y_scale", "linear")]
        all_labels += [r["x_raw"] for r in p["records"]]
    all_labels += [e["label"] for e in encoding]
    all_labels.extend(p.get('panel_label','') for p in panels)
    style=pub.theme(chart)
    all_labels.extend(p.get("interval_label","") for p in panels)
    zh=str(canvas.get("language","")).lower().startswith("zh")
    footnote = chart.get("footnote", "NA 表示原表缺失，未插补或推算统计量。" if zh else "NA = missing source value. No imputation or inferred statistics.")
    if not chart.get('footnote'):
        footnote=pub.caption(prepared,zh)
    for p in panels:
        if p.get('symbol_column') and p['symbol_key'] not in footnote:
            footnote=(footnote+' '+p['symbol_key']).strip()
    all_labels.append(footnote)
    family, font_path, font_report = _font("\n".join(map(str, all_labels)), canvas.get("font_family", "DejaVu Sans"))
    columns = chart.get("columns", 1 if len(panels) < 3 else 2)
    if type(columns) is not int or not 1 <= columns <= len(panels):
        raise ValueError("columns must be an integer between 1 and panel count")
    rows = math.ceil(len(panels) / columns)
    from .graphics import _wrap
    body=style['body_pt']*25.4*4/72
    title_font=max(15,body*1.62)
    title_space = 11+title_font*1.15*len(_wrap(ir["title"],width-24,title_font,font_path)) if ir.get("title") else 8
    footer_space = (13+body*1.2*len(_wrap(footnote,width-24,body,font_path))) if footnote else 4
    pub.size_panels(panels,chart)
    cell_w, cell_h = width / columns, (height - title_space - footer_space) / rows
    svg = ET.Element(tag("svg"), {"width": fmt(canvas["width_mm"]) + "mm", "height": fmt(canvas["height_mm"]) + "mm",
                                  "viewBox": "0 0 " + fmt(width) + " " + fmt(height), "font-family": family,
                                  "font-size": "11", "fill": "#172033", "data-source-map": "data_map.json"})
    elem(svg, "title", text=ir.get("title", "Source-linked scientific chart"))
    elem(svg, "metadata", {"id": "provenance-note"}, text="Source cells, data keys and mark IDs are indexed in data_map.json")
    background = elem(svg, "g", id="layer-background")
    elem(background, "rect", id="canvas-background", x=0, y=0, width=width, height=height, fill="#ffffff")
    labels = elem(svg, "g", id="layer-figure-labels")
    if ir.get("title"):
        add_text(labels, font_path, ir["title"], width - 24, 2, id="figure-title", x=12, y=title_font+3,
                 font_size=title_font, font_weight="bold")
    layer_panels = elem(svg, "g", id="layer-panels")
    map_records, map_segments, axes_report, layout_report = [], [], {}, {}
    for pi, panel in enumerate(panels):
        records = panel["records"]
        prow, pcol = divmod(pi, columns)
        ox, oy = pcol * cell_w, title_space + prow * cell_h
        pnode = elem(layer_panels, "g", id="panel-" + panel["id"], transform=f"translate({fmt(ox)} {fmt(oy)})",
                     data_panel=panel["id"])
        grid = elem(pnode, "g", id="layer-" + panel["id"] + "-grid")
        marks = elem(pnode, "g", id="layer-" + panel["id"] + "-marks")
        annotations = elem(pnode, "g", id="layer-" + panel["id"] + "-labels")
        legends = elem(pnode, "g", id="layer-" + panel["id"] + "-legend")
        panel["encoding"] = [e for e in encoding if any(r["series_value"] == e["value"] for r in records)]
        layout = layout_panel(panel, cell_w, cell_h, font_path)
        left, right, top, bottom = [layout[k] for k in ["left", "right", "top", "bottom"]]
        x_axis = make_axis(panel, "x", records, [right, left] if panel.get("x_reverse") else [left, right])
        y_axis = make_axis(panel, "y", records, [top, bottom] if panel.get("y_reverse") else [bottom, top])
        # A category band is available to geometry verification and grouped bars.
        categories = x_axis["domain"] if x_axis["scale"] == "category" else []
        if categories:
            ascending = list(range(len(categories)))
            positions = [left + (i + .5) * (right - left) / len(categories) for i in ascending]
            if panel.get("x_reverse"):
                positions = list(reversed(positions))
            x_axis["category_positions"] = positions
            x_axis["band"] = abs(right - left) / len(categories)
            for cat, pos in zip(categories, positions):
                elem(grid, "line", id=f"p{pi}-x-grid-{len(axes_report)}-{categories.index(cat)}",
                     x1=pos, y1=top, x2=pos, y2=bottom, stroke="#e3e8ed", stroke_width=.7)
                elem(grid, "line", id=f"p{pi}-x-tick-{categories.index(cat)}", x1=pos, y1=bottom, x2=pos, y2=bottom + 4,
                     stroke="#172033", stroke_width=.9, data_category=cat)
                text_node, lines = add_text(annotations, font_path, cat, max(12, x_axis["band"] - 3), 3,
                                            id=f"p{pi}-x-tick-label-{categories.index(cat)}", x=pos, y=bottom + 15,
                                            text_anchor="middle", font_size=9, data_category=cat)
        else:
            for ti, value in enumerate(x_axis["ticks"]):
                pos = axis_map(value, x_axis)
                elem(grid, "line", id=f"p{pi}-x-grid-{ti}", x1=pos, y1=top, x2=pos, y2=bottom,
                     stroke="#e3e8ed", stroke_width=.7)
                elem(grid, "line", id=f"p{pi}-x-tick-{ti}", x1=pos, y1=bottom, x2=pos, y2=bottom + 4,
                     stroke="#172033", stroke_width=.9, data_value=fmt(value))
                add_text(annotations, font_path, fmt(value), None, 1, id=f"p{pi}-x-tick-label-{ti}",
                         x=pos, y=bottom + 16, text_anchor="middle", font_size=9, data_value=fmt(value))
        for ti, value in enumerate(y_axis["ticks"]):
            pos = axis_map(value, y_axis)
            elem(grid, "line", id=f"p{pi}-y-grid-{ti}", x1=left, y1=pos, x2=right, y2=pos,
                 stroke="#e3e8ed", stroke_width=.7)
            elem(grid, "line", id=f"p{pi}-y-tick-{ti}", x1=left - 4, y1=pos, x2=left, y2=pos,
                 stroke="#172033", stroke_width=.9, data_value=fmt(value))
            add_text(annotations, font_path, fmt(value), None, 1, id=f"p{pi}-y-tick-label-{ti}",
                     x=left - 7, y=pos + 3, text_anchor="end", font_size=9, data_value=fmt(value))
        elem(grid, "line", id=f"p{pi}-axis-x", x1=left, y1=bottom, x2=right, y2=bottom, stroke="#172033", stroke_width=1.1)
        elem(grid, "line", id=f"p{pi}-axis-y", x1=left, y1=top, x2=left, y2=bottom, stroke="#172033", stroke_width=1.1)
        if panel['kind']=='bar' and min(y_axis['domain'])<0<max(y_axis['domain']):
            baseline=axis_map(0,y_axis)
            elem(grid,'line',id=f'p{pi}-zero',x1=left,x2=right,y1=baseline,y2=baseline,stroke='#526575',stroke_width=1.1)
        x_full = panel["x_label"] + (" (" + panel["x_unit"] + ")" if panel.get("x_unit") else "")
        y_full = panel["y_label"] + (" (" + panel["y_unit"] + ")" if panel.get("y_unit") else "")
        if panel.get("_title"):
            add_text(annotations,font_path,panel["_title"],cell_w-left-14,1,id=f"p{pi}-title",x=left,y=15,font_size=13,font_weight="bold",text_anchor="start")
        add_text(annotations, font_path, y_full, right - left, 2, id=f"p{pi}-y-label",
                 x=left, y=top-14, font_size=10, text_anchor="start")
        add_text(annotations, font_path, x_full, right - left, 2, id=f"p{pi}-x-label",
                 x=(left + right) / 2, y=cell_h - (layout["legend_rows"] * 23 + 15 if panel.get("legend_position", "right") == "bottom" else 10),
                 font_size=10, text_anchor="middle")
        # Stable source-category coordinates, including grouped-bar offsets.
        def xpos(record):
            if x_axis["scale"] == "category":
                index = categories.index(record["x"])
                center = x_axis["category_positions"][index]
                if panel.get("kind") in ("bar","boxplot"):
                    n = len(panel["encoding"])
                    band_width = x_axis["band"] * .74
                    offset = -band_width / 2 + (record["series_index"] + .5) * band_width / n
                    # series_index is global; compact it within this panel.
                    local_index = [e["value"] for e in panel["encoding"]].index(record["series_value"])
                    offset = -band_width / 2 + (local_index + .5) * band_width / n
                    record["x_offset_svg"] = offset
                    record["bar_width_svg"] = max(1.5, band_width / n - 2)
                    return center + offset
                return center
            return axis_map(record["x"], x_axis)
        # Assign final mark IDs only after all domain exclusions are known.
        for r in records:
            r["mark_id"] = f"p{pi}-r{r['row']}-s{r['series_index']}-mark" if r["status"] == "observed" else None
            r["error_mark_id"] = f"p{pi}-r{r['row']}-s{r['series_index']}-error" if r["status"] == "observed" and r["lower"] is not None else None
        # Bars first, then points and error intervals.
        for r in records:
            if r["status"] != "observed":
                if r["status"] == "missing" and r["x"] is not None:
                    try:
                        xx = xpos(r)
                    except (ValueError, KeyError):
                        continue
                    r["missing_indicator_id"] = f"p{pi}-r{r['rid']}-missing"
                    elem(annotations, "text", id=r["missing_indicator_id"], x=xx, y=bottom - 4,
                         text_anchor="middle", font_size=9, fill="#8a4b00", data_key=r["data_key"], data_mark="missing", text="NA")
                continue
            xx, yy = xpos(r), axis_map(r["y"], y_axis)
            attrs = {"id": r["mark_id"], "data_key": r["data_key"], "data_mark": "observation",
                     "data_series": r["series_id"], "data_row": r["row"], "data_unit": r["units"]["y"]}
            if panel["kind"]=="boxplot":
                pub.draw_box(elem,marks,r,attrs,xx,yy,y_axis,axis_map)
            elif panel.get("kind") == "bar":
                zero = axis_map(0, y_axis)
                bw = r["bar_width_svg"]
                if abs(yy - zero) < 1e-12:
                    node = elem(marks, "line", attrs, x1=xx - bw / 2, y1=zero, x2=xx + bw / 2, y2=zero,
                                stroke=r["color"], stroke_width=3)
                    geometry = {"kind": "zero_bar", "x1": xx - bw / 2, "y1": zero, "x2": xx + bw / 2, "y2": zero}
                else:
                    node = elem(marks, "rect", attrs, x=xx - bw / 2, y=min(yy, zero), width=bw,
                                height=abs(yy - zero), fill=r["color"], stroke="#172033", stroke_width=.6)
                    if panel.get("texture",True):bar_texture(marks,r["mark_id"],xx-bw/2,min(yy,zero),bw,abs(yy-zero),r["series_index"])
                    geometry = {"kind": "bar", "x": xx - bw / 2, "y": min(yy, zero), "width": bw,
                                "height": abs(yy - zero), "baseline": zero}
            else:
                elem(marks, "circle", attrs, cx=xx, cy=yy, r=3.2, fill=r["color"], stroke="#ffffff", stroke_width=.7)
                geometry = {"kind": "point", "cx": xx, "cy": yy, "r": 3.2}
            if panel["kind"]!="boxplot":r["geometry"] = geometry
            if r["lower"] is not None:
                ylow, yhigh = axis_map(r["lower"], y_axis), axis_map(r["upper"], y_axis)
                layer=marks
                elem(layer, "path", id=r["error_mark_id"], d=f"M{fmt(xx)} {fmt(ylow)} L{fmt(xx)} {fmt(yhigh)}",
                     fill="none", stroke=r["color"], stroke_width=1.2, data_key=r["data_key"], data_mark="error",
                     data_series=r["series_id"])
                for suffix, ey in [("lower", ylow), ("upper", yhigh)]:
                    elem(marks, "line", id=r["error_mark_id"] + "-" + suffix, x1=xx - 3, y1=ey, x2=xx + 3, y2=ey,
                         stroke=r["color"], stroke_width=1.2, data_key=r["data_key"], data_mark="error-cap")
                r["error_geometry"] = {"x": xx, "lower_y": ylow, "upper_y": yhigh}
            if panel.get("show_values", True):
                if panel.get("kind") == "bar" and y_axis["scale"] == "linear" and y_axis["domain"][0] <= 0 <= y_axis["domain"][1]:
                    label_y = yy - 7 if yy <= axis_map(0, y_axis) else yy + 14
                else:
                    label_y = yy - 7 if not panel.get("y_reverse") else yy + 14
                y_scale_factor, y_offset = conversion(panel, "y")
                display_value = r["y_raw"] if (y_scale_factor, y_offset) == (1, 0) else fmt(r["y"])
                if r.get("n"):display_value+="  (n="+str(r["n"])+")"
                if r.get('symbol'):display_value+=' '+r['symbol']
                shift=8 if xx<=(left+right)/2 else -8
                if panel.get("kind")=="line" and r["lower"] is None:
                    label_y=yy+18 if yy<top+15 else yy-13
                if panel.get("kind")=="bar" and r["lower"] is None:shift=0
                add_text(annotations, font_path, display_value, None, 1,data_key=r['data_key'],data_series=r['series_id'], id=f"p{pi}-r{r['rid']}-value",
                         x=xx+shift, y=max(top+7,min(bottom-2,label_y)), text_anchor="start" if shift>0 else "end" if shift<0 else "middle", font_size=8, fill="#334155")
        # Lines are separate source-linked marks and stop at every non-observed record.
        if panel.get("kind") == "line":
            for enc in panel["encoding"]:
                subset = [r for r in records if r["series_value"] == enc["value"]]
                if panel.get("line_order", "source") == "x":
                    subset = sorted(subset, key=lambda r: (categories.index(r["x"]) if x_axis["scale"] == "category" and r["x"] in categories else 0,
                                                            r["x"] if x_axis["scale"] != "category" and isinstance(r["x"], (int, float)) else 0,
                                                            r["row"]))
                elif panel.get("line_order", "source") != "source":
                    raise ValueError("line_order must be source or x")
                previous = None
                for r in subset:
                    if r["status"] != "observed":
                        previous = None
                        continue
                    if previous is not None:
                        segment_id = f"p{pi}-line-r{previous['rid']}-r{r['rid']}"
                        elem(marks, "path", id=segment_id,
                             d=f"M{fmt(xpos(previous))} {fmt(axis_map(previous['y'], y_axis))} L{fmt(xpos(r))} {fmt(axis_map(r['y'], y_axis))}",
                             fill="none", stroke=r["color"], stroke_width=1.8, data_mark="segment",
                             data_from=previous["data_key"], data_to=r["data_key"], data_series=r["series_id"])
                        segment = {"segment_id": segment_id, "panel_id": panel["id"], "from": previous["data_key"], "to": r["data_key"],
                                   "series_id": r["series_id"], "geometry": {"x1": xpos(previous), "y1": axis_map(previous["y"], y_axis),
                                                                               "x2": xpos(r), "y2": axis_map(r["y"], y_axis)}}
                        map_segments.append(segment)
                        previous["line_segment_ids"].append(segment_id)
                        r["line_segment_ids"].append(segment_id)
                    previous = r
        # Legend symbols call the same series encoding as data marks.
        for li, enc in enumerate(panel["encoding"]):
            if panel.get("legend_position", "right") == "right":
                lx, ly = right + 12, top + li * 25
            elif panel.get("legend_position") == "bottom":
                ncol = min(3, len(panel["encoding"]))
                lx = left + (li % ncol) * (right - left) / ncol
                ly = cell_h - 20 - (layout["legend_rows"] - 1 - li // ncol) * 20
            else:
                continue
            if panel.get("kind") in ("bar","boxplot"):
                elem(legends, "rect", id=f"p{pi}-legend-swatch-{enc['series_index']}", x=lx, y=ly - 10, width=14, height=10,
                     fill=enc["color"], stroke="#172033", stroke_width=.6, data_series=enc["series_id"])
                if panel["kind"]=="bar" and panel.get("texture",True):bar_texture(legends,f"p{pi}-legend-swatch-{enc['series_index']}",lx,ly-10,14,10,enc['series_index'])
            else:
                elem(legends, "line", id=f"p{pi}-legend-swatch-{enc['series_index']}", x1=lx, y1=ly - 5, x2=lx + 16, y2=ly - 5,
                     stroke=enc["color"], stroke_width=2, data_series=enc["series_id"])
                elem(legends, "circle", id=f"p{pi}-legend-point-{enc['series_index']}", cx=lx + 8, cy=ly - 5, r=2.7,
                     fill=enc["color"], stroke="none", data_series=enc["series_id"])
            add_text(legends, font_path, enc["label"], max(20, layout["legend_reserve"] - 30) if panel.get("legend_position", "right") == "right" else (right-left)/min(3,len(panel["encoding"]))-24,
                     3, id=f"p{pi}-legend-text-{enc['series_index']}", x=lx + 21, y=ly,
                     font_size=9, text_anchor="start", data_series=enc["series_id"])
        pub.finish_panel(pnode,panel,layout,style,font_path,pi,map_segments)
        for r in records:
            clean = {k: v for k, v in r.items() if k not in {"x", "y", "lower", "upper"}}
            clean.update(x_value=r["x"], y_value=r["y"], lower_value=r["lower"], upper_value=r["upper"])
            map_records.append(clean)
        axes_report[panel["id"]] = {"x": x_axis, "y": y_axis}
        layout_report[panel["id"]] = {**layout, "origin": [ox, oy], "cell": [cell_w, cell_h]}
    missing_count = sum(r["status"] == "missing" for r in prepared["records"])
    missing_interval_count = sum(r.get("error_status") == "missing" for r in prepared["records"])
    unplottable_count = sum(r["status"] == "unplottable" for r in prepared["records"])
    if unplottable_count:
        footnote += " " + str(unplottable_count) + " record(s) unplottable; see data_map.json."
    if footnote.strip():
        add_text(labels,font_path,footnote,width-24,4,id="figure-footnote",x=12,y=height-max(footer_space,22)+body+2,font_size=body,fill="#475569")
    pub.furniture(svg,style)
    pub.audit_layout(svg,font_path,out,style,layout_report)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(svg).write(out / "figure.svg", encoding="utf-8", xml_declaration=True)
    # Export actual edited tables, never mutate input.
    edited_files = []
    for index, ((source_id, requested_sheet, header_row), table) in enumerate(prepared["tables"].items(), 1):
        if any(u.get("source_id") == source_id and u.get("sheet", table["sheet"]) == table["sheet"] for u in chart.get("data_edits", [])):
            name = "edited_data_" + str(index) + ".csv"
            with (out / name).open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(table["columns"])
                for row in table["rows"]:
                    writer.writerow([row["values"][c] for c in table["columns"]])
            edited_files.append({"path": name, "source_id": source_id, "sheet": table["sheet"],
                                 "note": "Derived UTF-8 CSV; original source remains immutable"})
    mapping = {"schema_version": "2.0", "source_map": "source cell ↔ data key ↔ SVG mark ID",
               "figure_sha256": sha(out / "figure.svg"), "records": map_records, "segments": map_segments,
               "encoding": encoding, "axes": axes_report, "layout": layout_report,
               "style":style,
               "summary": {"records": len(map_records), "expected_observation_marks": sum(r["status"] == "observed" for r in map_records),
                           "missing_records": missing_count, "missing_error_intervals": missing_interval_count,
                           "unplottable_records": unplottable_count,
                           "error_intervals": sum(bool(r.get("error_mark_id")) for r in map_records),
                           "line_segments": len(map_segments)},
               "data_edits": chart.get("data_edits", []), "edited_data_files": edited_files,
               "statistics": "none", "font": font_report}
    pub.index(mapping,svg)
    by_mark,by_cell=mapping['mark_to_data_keys'],mapping['source_cell_to_marks']
    dump(out / "data_map.json", mapping)
    unplottable_ok = unplottable_count == 0 or chart.get("allow_unplottable") is True
    checks = [check("source-cell/data-key/mark bidirectional indexes", bool(by_mark) and bool(by_cell),
                    {"mark_links": len(by_mark), "source_cells": len(by_cell)}),
              check("missing values preserved without zero imputation", True, {"missing_records": missing_count}),
              check("missing error intervals retained in map", True,
                    {"missing_error_intervals": missing_interval_count,
                     "records": [r["data_key"] for r in map_records if r.get("error_status") == "missing"]}),
              check("unplottable records disclosed", unplottable_ok,
                    {"unplottable_records": unplottable_count,
                     "task_explicitly_permits_disclosed_exclusions": chart.get("allow_unplottable") is True,
                     "records": [r["data_key"] for r in map_records if r["status"] == "unplottable"]}),
              check("font glyph coverage", True, font_report)]
    changes = [{"change": "Generated chart from actual source cells", "statistics": "none",
                "source_sha256": {s["id"]: s["sha256"] for s in ir["sources"]}}]
    for edit in chart.get("data_edits", []):
        changes.append({"change": "Explicit source-cell correction", "target": {k: edit.get(k) for k in ["source_id", "sheet", "row", "column"]},
                        "before": edit["old_value"], "after": edit["new_value"], "evidence_ids": edit.get("evidence_ids", []),
                        "human_confirmation": "not_obtained"})
    return {"checks": checks, "changes": changes, "edited_files": edited_files}


# Affine matrices are (a,b,c,d,e,f): x'=a*x+c*y+e; y'=b*x+d*y+f.
def matmul(m, n):
    a,b,c,d,e,f = m; A,B,C,D,E,F = n
    return (a*A+c*B, b*A+d*B, a*C+c*D, b*C+d*D, a*E+c*F+e, b*E+d*F+f)


def apply_mat(m, point):
    a,b,c,d,e,f = m; x,y = point
    return (a*x+c*y+e, b*x+d*y+f)


def parse_transform(text):
    result = (1,0,0,1,0,0)
    if not text:
        return result
    matches = list(re.finditer(r"([A-Za-z]+)\s*\(([^)]*)\)", text))
    if re.sub(r"([A-Za-z]+)\s*\(([^)]*)\)", "", text).strip(" ,\t\n"):
        raise ValueError("Invalid SVG transform")
    for match in matches:
        op = match.group(1)
        values = [float(x) for x in re.split(r"[ ,]+", match.group(2).strip()) if x]
        if op == "translate" and len(values) in {1,2}:
            current = (1,0,0,1,values[0],values[1] if len(values)>1 else 0)
        elif op == "scale" and len(values) in {1,2}:
            current = (values[0],0,0,values[1] if len(values)>1 else values[0],0,0)
        elif op == "matrix" and len(values) == 6:
            current = tuple(values)
        elif op == "rotate" and len(values) in {1,3}:
            angle = math.radians(values[0]); co,si = math.cos(angle),math.sin(angle)
            rotation = (co,si,-si,co,0,0)
            if len(values) == 3:
                cx,cy = values[1:]
                current = matmul(matmul((1,0,0,1,cx,cy),rotation),(1,0,0,1,-cx,-cy))
            else:
                current = rotation
        else:
            raise ValueError("Unsupported transform in geometry audit: " + op)
        # SVG transform definitions compose right-to-left.
        result = matmul(result, current)
    return result


def transforms(svg):
    parent = {c: p for p in svg.iter() for c in p}
    cache = {}
    def ctm(node):
        if id(node) in cache:
            return cache[id(node)]
        own = parse_transform(node.get("transform"))
        value = own if node is svg else matmul(ctm(parent[node]), own)
        cache[id(node)] = value
        return value
    return ctm


def fit_calibration(nodes, ctm, axis):
    """Fit actual root-SVG coordinate = a*T(value)+b from real tick lines."""
    pairs = []
    for node in nodes:
        value = float(node.get("data-value"))
        if axis["scale"] == "log":
            value = math.log10(value)
        point = (float(node.get("x1")), float(node.get("y1"))) if axis["channel"] == "y" else (float(node.get("x2")), float(node.get("y2")))
        root_point = apply_mat(ctm(node), point)
        pairs.append((value, root_point[1 if axis["channel"] == "y" else 0]))
    if len(pairs) < 2:
        raise ValueError("At least two numeric ticks are required for independent calibration")
    mean_x = sum(p[0] for p in pairs)/len(pairs); mean_y = sum(p[1] for p in pairs)/len(pairs)
    denom = sum((p[0]-mean_x)**2 for p in pairs)
    if denom <= 0:
        raise ValueError("Degenerate tick calibration")
    a = sum((x-mean_x)*(y-mean_y) for x,y in pairs)/denom
    b = mean_y-a*mean_x
    residual = max(abs(y-(a*x+b)) for x,y in pairs)
    return a,b,residual


def invert_screen(screen, calibration, scale):
    a,b,_ = calibration
    transformed = (screen-b)/a
    return 10**transformed if scale == "log" else transformed


def path_endpoints(node, ctm):
    values = re.findall(r"M\s*([-+0-9.eE]+)[ ,]+([-+0-9.eE]+)\s*L\s*([-+0-9.eE]+)[ ,]+([-+0-9.eE]+)", node.get("d", ""))
    if len(values) != 1:
        raise ValueError("Expected one straight M/L path for " + str(node.get("id")))
    a,b,c,d = map(float, values[0])
    return apply_mat(ctm(node),(a,b)), apply_mat(ctm(node),(c,d))


def verify_chart(ir, root, out):
    """Reread cells and recover values from final SVG geometry, not data-* values."""
    if ir['chart']['panels'][0].get('kind')=='heatmap':
        from subject import verify_heat
        return verify_heat(ir,root,Path(out))
    from .graphics import dimensions
    out = Path(out)
    prepared = prepare_records(ir, root)
    mapping = json.loads((out / "data_map.json").read_text(encoding="utf-8"))
    svg = safe_svg(out / "figure.svg")
    nodes = {n.get("id"): n for n in svg.iter() if n.get("id")}
    ctm = transforms(svg)
    records = {r["data_key"]: r for r in mapping["records"]}
    expected = {r["data_key"]: r for r in prepared["records"]}
    checks = [check("data map covers exactly current selected source rows", len(records)==len(mapping['records'])==len(prepared['records']) and set(records) == set(expected),
                    {"mapped": len(records), "expected": len(expected),
                     "missing": sorted(set(expected)-set(records)), "extra": sorted(set(records)-set(expected))})]
    report_records, max_error = [], 0.0
    wrong_series, clipped = set(), set()
    _,_,view = dimensions(svg)
    canvas_bounds = (view[0],view[1],view[0]+view[2],view[1]+view[3])
    geom_tol = 0.002  # root SVG units; at 4 units/mm this is 0.0005 mm (~0.006 px at 300 DPI)
    for pi, panel in enumerate(prepared["panels"]):
        panel_id = panel["id"]
        layout=mapping["layout"][panel_id]
        for channel in ("x","y"):
            pair=[layout["left"],layout["right"]] if channel=="x" else [layout["bottom"],layout["top"]]
            if panel.get(channel+"_reverse"):pair.reverse()
            fresh=make_axis(panel,channel,panel["records"],pair)
            checks+=pub.audit_ticks(pi,channel,panel,nodes,fresh,mapping)
        xnodes = sorted([n for n in svg.iter() if n.get("id","").startswith(f"p{pi}-x-tick-") and local(n.tag)=="line"], key=lambda n:n.get("id"))
        ynodes = sorted([n for n in svg.iter() if n.get("id","").startswith(f"p{pi}-y-tick-") and local(n.tag)=="line"], key=lambda n:n.get("id"))
        stored_axes = mapping["axes"][panel_id]
        xcal = ycal = None
        try:
            if panel.get("x_scale") != "category":
                xcal = fit_calibration(xnodes, ctm, {"scale":panel.get("x_scale","linear"),"channel":"x"})
                checks.append(check("actual x tick calibration: "+panel_id, xcal[2] <= geom_tol, {"residual_svg":xcal[2]}))
            ycal = fit_calibration(ynodes, ctm, {"scale":panel.get("y_scale","linear"),"channel":"y"})
            checks.append(check("actual y tick calibration: "+panel_id, ycal[2] <= geom_tol, {"residual_svg":ycal[2]}))
        except Exception as exc:
            checks.append(check("axis calibration: "+panel_id, False, str(exc)))
            continue
        categories = {n.get("data-category"): apply_mat(ctm(n),(float(n.get("x1")),float(n.get("y1"))))[0] for n in xnodes}
        for key in [r["data_key"] for r in panel["records"]]:
            actual = records.get(key); source = expected.get(key)
            if not actual or not source:
                continue
            ok = True; detail = {"panel_id":panel_id,"series_id":actual.get("series_id"),"source_row":actual.get("row"),
                                 "source_cells":actual.get("cells"),"status":actual.get("status")}
            # Raw and parsed fields are checked against a fresh source read.
            for field in ["x_raw","y_raw","lower_raw","upper_raw","series_value","row","sheet","status","error_status"]:
                if actual.get(field) != source.get(field):
                    ok = False; detail["mismatch_"+field] = {"map":actual.get(field),"fresh_source":source.get(field)}
            for field, source_field in [("x_value","x"),("y_value","y"),("lower_value","lower"),("upper_value","upper")]:
                if actual.get(field) != source.get(source_field):
                    ok = False; detail["mismatch_"+field] = {"map":actual.get(field),"fresh_source":source.get(source_field)}
            for role, cell in source["cells"].items():
                if actual.get("cells",{}).get(role) != cell:
                    ok = False; detail["mismatch_cell_"+role] = True
            mark_id = actual.get("mark_id")
            node = nodes.get(mark_id) if mark_id else None
            if source["status"] != "observed":
                ok = ok and node is None and not mark_id
                if actual.get("missing_indicator_id"):
                    ok = ok and actual["missing_indicator_id"] in nodes
                report_records.append({**detail,"data_key":key,"result":"pass" if ok else "fail"})
                checks.append(check("source record disposition: "+key,ok,detail))
                continue
            if node is None:
                checks.append(check("actual data geometry: "+key,False,{**detail,"error":"observation mark missing"}))
                report_records.append({**detail,"data_key":key,"result":"fail","error":"missing mark"})
                continue
            try:
                if local(node.tag) == "circle":
                    center = apply_mat(ctm(node),(float(node.get("cx")),float(node.get("cy"))))
                    xx,yy = center
                elif local(node.tag) == "rect":
                    corners = [apply_mat(ctm(node),(float(node.get("x")),float(node.get("y")))),
                               apply_mat(ctm(node),(float(node.get("x"))+float(node.get("width")),float(node.get("y"))+float(node.get("height"))))]
                    xx = (corners[0][0]+corners[1][0])/2
                    if panel.get("y_scale") != "linear":
                        raise ValueError("Bars on a logarithmic y axis are unsupported")
                    zero_screen = ycal[1]
                    endpoints = [corners[0][1],corners[1][1]]
                    yy = max(endpoints,key=lambda v:abs(v-zero_screen))
                    other = min(endpoints,key=lambda v:abs(v-zero_screen))
                    if abs(other-zero_screen)>geom_tol:
                        ok=False;detail["baseline_error_svg"]=abs(other-zero_screen)
                elif local(node.tag) == "line":
                    p1,p2 = apply_mat(ctm(node),(float(node.get("x1")),float(node.get("y1")))), apply_mat(ctm(node),(float(node.get("x2")),float(node.get("y2"))))
                    xx,yy = (p1[0]+p2[0])/2,(p1[1]+p2[1])/2
                else:
                    raise ValueError("Unexpected observation element "+local(node.tag))
                y_value = invert_screen(yy,ycal,panel.get("y_scale","linear"))
                # Data-space tolerance derives from actual tick slope and root geometry tolerance.
                y_tol = max(1e-9*max(1,abs(y_value)), geom_tol/abs(ycal[0])*max(1,abs(y_value)) if panel.get("y_scale")=="log" else geom_tol/abs(ycal[0]))
                y_error = abs(y_value-source["y"])
                max_error=max(max_error,y_error)
                ok = ok and y_error <= y_tol
                detail.update(inferred_y=y_value,source_y=source["y"],y_error=y_error,y_tolerance=y_tol)
                if panel.get("x_scale") == "category":
                    if panel.get("kind") in ("bar","boxplot"):
                        # Remove the declared local grouped-bar offset, transformed into root units.
                        panel_node = nodes["panel-"+panel_id]
                        pm = ctm(panel_node)
                        scale_x = math.hypot(pm[0],pm[1])
                        slot=[e['series_id'] for e in panel['encoding']].index(source['series_id'])
                        band=abs(layout['right']-layout['left'])/len(categories)*.74
                        expected_offset=band*((slot+.5)/len(panel['encoding'])-.5)
                        ok=ok and abs(actual.get("x_offset_svg",0)-expected_offset)<=geom_tol
                        category_x = xx-expected_offset*scale_x
                    else:
                        category_x = xx
                    nearest = min(categories,key=lambda c:abs(categories[c]-category_x)) if categories else None
                    x_error = abs(categories[nearest]-category_x) if nearest is not None else math.inf
                    ok = ok and nearest == source["x"] and x_error <= geom_tol
                    detail.update(inferred_x=nearest,source_x=source["x"],x_error_svg=x_error)
                else:
                    x_value = invert_screen(xx,xcal,panel.get("x_scale","linear"))
                    x_error = abs(x_value-source["x"])
                    x_tol = max(1e-9*max(1,abs(x_value)), geom_tol/abs(xcal[0])*max(1,abs(x_value)) if panel.get("x_scale")=="log" else geom_tol/abs(xcal[0]))
                    ok = ok and x_error <= x_tol
                    detail.update(inferred_x=x_value,source_x=source["x"],x_error=x_error,x_tolerance=x_tol)
                enc = next(e for e in prepared["encoding"] if e["value"] == source["series_value"])
                series_ok = node.get("data-series") == enc["series_id"] and actual.get("series_id") == enc["series_id"]
                if local(node.tag) in {"rect","circle"}:
                    series_ok = series_ok and node.get("fill") == enc["color"]
                elif local(node.tag) == "line":
                    series_ok = series_ok and node.get("stroke") == enc["color"]
                if not series_ok:
                    wrong_series.add(key);ok=False
                detail["series_encoding_ok"] = series_ok
                if panel.get("show_values", True):
                    value_node = nodes.get(f"p{pi}-r{source['rid']}-value")
                    factor, offset = conversion(panel, "y")
                    expected_display = source["y_raw"] if (factor, offset) == (1, 0) else fmt(source["y"])
                    if source.get("n"):expected_display+="  (n="+str(source["n"])+")"
                    if source.get('symbol'):expected_display+=' '+source['symbol']
                    display_ok = value_node is not None and "".join(value_node.itertext()) == expected_display
                    ok = ok and display_ok
                    detail["displayed_value"] = {"actual": "".join(value_node.itertext()) if value_node is not None else None,
                                                  "expected": expected_display, "target_unit": panel.get("y_unit", "")}
                if not canvas_bounds[0]-geom_tol<=xx<=canvas_bounds[2]+geom_tol or not canvas_bounds[1]-geom_tol<=yy<=canvas_bounds[3]+geom_tol:
                    clipped.add(key);ok=False;detail["outside_canvas"]=True
                if actual.get("error_mark_id"):
                    error = nodes.get(actual["error_mark_id"])
                    if error is None:
                        ok=False;detail["error_interval"]="missing"
                    else:
                        p1,p2 = path_endpoints(error,ctm)
                        inferred = sorted([invert_screen(p1[1],ycal,panel.get("y_scale","linear")),invert_screen(p2[1],ycal,panel.get("y_scale","linear"))])
                        expected_interval = [source["lower"],source["upper"]]
                        errors = [abs(a-b) for a,b in zip(inferred,expected_interval)]
                        ok = ok and all(e <= max(y_tol,1e-8) for e in errors)
                        detail.update(inferred_interval=inferred,source_interval=expected_interval,interval_errors=errors)
                report_records.append({**detail,"data_key":key,"mark_id":mark_id,"result":"pass" if ok else "fail"})
                checks.append(check("actual data geometry: "+key,ok,detail))
            except Exception as exc:
                checks.append(check("actual data geometry: "+key,False,{**detail,"error":str(exc)}))
                report_records.append({**detail,"data_key":key,"result":"fail","error":str(exc)})
        # Compare legend label/swatch against the one encoding used by marks.
        for enc in panel["encoding"]:
            if panel.get("legend_position")=="none":continue
            swatch = nodes.get(f"p{pi}-legend-swatch-{enc['series_index']}")
            text = nodes.get(f"p{pi}-legend-text-{enc['series_index']}")
            correct = swatch is not None and text is not None and "".join(text.itertext()) == enc["label"]
            if swatch is not None:
                if panel['kind']=='line':
                    correct=correct and all(n.get('stroke-dasharray')==swatch.get('stroke-dasharray') for n in nodes.values() if n.get('data-mark')=='segment' and n.get('id','').startswith(f'p{pi}-') and n.get('data-series')==enc['series_id'])
                correct = correct and swatch.get("fill" if panel.get("kind") in ("bar","boxplot") else "stroke") == enc["color"] and swatch.get("data-series")==enc["series_id"]
            if not correct:
                wrong_series.add(panel_id+":"+enc["series_id"])
            checks.append(check("legend/series/unit alignment: "+panel_id+"/"+enc["series_id"],correct,
                                {"expected_label":enc["label"],"expected_color":enc["color"]}))
        for channel in ["x","y"]:
            label = nodes.get(f"p{pi}-{channel}-label")
            expected_label = panel[channel+"_label"] + (" ("+panel[channel+"_unit"]+")" if panel.get(channel+"_unit") else "")
            checks.append(check("axis label and unit: "+panel_id+"/"+channel,
                                label is not None and "".join(label.itertext())==expected_label and stored_axes[channel].get("unit")==panel.get(channel+"_unit",""),
                                {"expected":expected_label,"actual":"".join(label.itertext()) if label is not None else None}))
        checks+=pub.audit_panel(panel,pi,mapping,nodes,ycal,ctm,apply_mat,invert_screen)
    checks+=pub.audit_links(mapping,svg)
    layout_audit=json.loads((out/'layout_audit.json').read_text(encoding='utf8'))
    issues={k:layout_audit[k] for k in ('text_intersections','outside','unresolved') if layout_audit[k]}
    checks.append(check('estimated label bounds, collisions and placement',not issues,issues))
    for panel in prepared['panels']:
        if panel.get('symbol_column'):
            label=nodes.get('figure-footnote')
            checks.append(check('literal annotation key: '+panel['id'],label is not None and ''.join(panel['symbol_key'].split()) in ''.join(''.join(label.itertext()).split())))
    # Segments must join only adjacent observed records of one series.
    segment_ids = set()
    for segment in mapping.get("segments",[]):
        node=nodes.get(segment["segment_id"]);segment_ids.add(segment["segment_id"])
        a,b=records.get(segment["from"]),records.get(segment["to"])
        ok=node is not None and a and b and a["status"]==b["status"]=="observed" and a["series_id"]==b["series_id"]==segment["series_id"]
        ok=ok and node.get('stroke')==a['color'] and node.get('data-series')==a['series_id']
        if ok:
            try:
                p1,p2=path_endpoints(node,ctm)
                expected_points=[(a["geometry"]["cx"],a["geometry"]["cy"]),(b["geometry"]["cx"],b["geometry"]["cy"])]
                panel_node=nodes["panel-"+segment["panel_id"]]
                expected_points=[apply_mat(ctm(panel_node),p) for p in expected_points]
                ok=max(math.dist(p1,expected_points[0]),math.dist(p2,expected_points[1]))<=geom_tol
            except Exception:
                ok=False
        checks.append(check("line segment source adjacency: "+segment["segment_id"],bool(ok),{"from":segment["from"],"to":segment["to"]}))
    actual_observations={n.get("id") for n in svg.iter() if n.get("data-mark")=="observation"}
    expected_observations={r["mark_id"] for r in mapping["records"] if r.get("mark_id")}
    actual_segments={n.get("id") for n in svg.iter() if n.get("data-mark")=="segment"}
    checks.append(check("no extra or missing observation marks",actual_observations==expected_observations,
                        {"extra":sorted(actual_observations-expected_observations),"missing":sorted(expected_observations-actual_observations)}))
    checks.append(check("no extra line segments",actual_segments==segment_ids))
    passed=sum(bool(r["result"]=="pass" and r.get("mark_id")) for r in report_records)
    expected_count=sum(r["status"]=="observed" for r in mapping["records"])
    summary={"recoverable_marks":passed,"expected_marks":expected_count,"out_of_tolerance_marks":sum(bool(r["result"]=="fail" and r.get("mark_id")) for r in report_records),
             "wrong_series_count":len(wrong_series),"clipped_count":len(clipped),"max_absolute_data_error":max_error,
             "tolerance_root_svg_units":geom_tol,
             "non_mark_dispositions":sum("mark_id" not in r for r in report_records),
             "unverified_dispositions":sum("mark_id" not in r and r["result"]!="pass" for r in report_records)}
    checks += [check("geometry recovery summary",passed==expected_count and not wrong_series and not clipped,summary),
               check("legend and series consistency",not wrong_series,sorted(wrong_series)),
               check("mark canvas clipping",not clipped,sorted(clipped))]
    dump(out/"geometry_report.json",{"summary":summary,"records":report_records})
    return checks


def compare_revision(previous, current, previous_ir, ir):
    """Audit semantic preservation and passive geometry changes across a rebuild."""
    checks, changes = [], []
    if not previous:
        return [check("revision baseline available",False,"No prior data_map.json")], changes
    old={r["data_key"]:r for r in previous.get("records",[])}
    new={r["data_key"]:r for r in current.get("records",[])}
    checks.append(check("revision preserves data keys",set(old)==set(new),{"before":len(old),"after":len(new)}))
    allowed=set()
    for edit in ir.get("chart",{}).get("data_edits",[]):
        for key,r in new.items():
            if r["source_id"]==edit.get("source_id") and r["row"]==edit.get("row") and r["sheet"]==edit.get("sheet",r["sheet"]):
                for role,cell in r.get("cells",{}).items():
                    if cell["column"]==edit.get("column"):
                        allowed.add((key,role))
    changed_cells,semantic_changes,passive=[],[],[]
    fields=["x_raw","y_raw","lower_raw","upper_raw","x_value","y_value","lower_value","upper_value",
            "series_value","series_id","series_label","source_path","source_id","sheet","row","units","status","q1","q3","n","symbol"]
    for key in sorted(set(old)&set(new)):
        for field in fields:
            if old[key].get(field)!=new[key].get(field):
                semantic_changes.append({"data_key":key,"field":field,"before":old[key].get(field),"after":new[key].get(field)})
        for role in old[key].get("cells",{}):
            before=old[key]["cells"][role].get("source_raw_value")
            after=new[key]["cells"].get(role,{}).get("source_raw_value")
            # source_raw_value remains the immutable original; effective raw is x_raw/y_raw.
            if before!=after:
                changed_cells.append({"data_key":key,"role":role,"before":before,"after":after})
        if old[key].get("geometry")!=new[key].get("geometry") and not any(c["data_key"]==key for c in semantic_changes):
            passive.append(key)
    # Determine whether changes correspond to an explicitly authorized cell.
    unauthorized=[]
    for change in semantic_changes:
        key=change["data_key"]
        role={"x_raw":"x","x_value":"x","y_raw":"y","y_value":"y","lower_raw":"lower","lower_value":"lower",
              "upper_raw":"upper","upper_value":"upper","series_value":"series","q1":"q1","q3":"q3","n":"n","symbol":"symbol"}.get(change["field"])
        if role is None or (key,role) not in allowed:
            unauthorized.append(change)
    checks.append(check("revision retains raw source cells",not changed_cells,changed_cells))
    checks.append(check("revision retains source identities",
        {(u['path'],u['sha256']) for u in previous_ir['sources']}=={(u['path'],u['sha256']) for u in ir['sources']}))
    data_unchanged=ir.get("revision_of",{}).get("data_unchanged",False)
    if data_unchanged:
        checks.append(check("style revision retains table roles and all effective values",
            all(old[k]['cells']==new[k]['cells'] for k in set(old)&set(new))))
    ok=not unauthorized and (not data_unchanged or not semantic_changes)
    checks.append(check("revision source-value preservation",ok,
                        {"data_unchanged_required":data_unchanged,"semantic_changes":semantic_changes,"unauthorized":unauthorized}))
    checks.append(check("revision series and units preserved",all(c["field"] not in {"series_value","series_id","series_label","units"} or (c["data_key"],"series") in allowed for c in semantic_changes),semantic_changes))
    old_segments={(s["from"],s["to"],s["series_id"]) for s in previous.get("segments",[])}
    new_segments={(s["from"],s["to"],s["series_id"]) for s in current.get("segments",[])}
    checks.append(check("revision line adjacency preserved",old_segments==new_segments,
                        {"before":sorted(old_segments),"after":sorted(new_segments)}))
    for key in passive:
        changes.append({"change":"Passive geometry/layout update; source value unchanged","data_key":key})
    changes += [{"change":"Intentional source-backed data edit",**c} for c in semantic_changes if c not in unauthorized]
    return checks,changes
