"""Strict, source-bound tabular readers. Values are never inferred from labels."""
import csv
import datetime
import json
import math
from pathlib import Path

from .core import inside


def raw_text(value):
    """Stable source-cell representation without locale-dependent formatting."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, float):
        if not math.isfinite(value):
            return str(value)
        return repr(value)
    return str(value)


def column_letter(index):
    """One-based spreadsheet column number to A, B, ..., AA."""
    result = ""
    while index:
        index, rem = divmod(index - 1, 26)
        result = chr(65 + rem) + result
    return result


def _rows_from_matrix(matrix, header_row=1):
    if not isinstance(header_row, int) or header_row < 1:
        raise ValueError("header_row must be a positive one-based integer")
    if len(matrix) < header_row:
        raise ValueError("Table ends before its header row")
    headers = [raw_text(v).strip() for v in matrix[header_row - 1]]
    if not headers or any(not h for h in headers):
        raise ValueError("Blank header cells are unsupported; name the actual source columns")
    if len(headers) != len(set(headers)):
        raise ValueError("Duplicate source headers require a source correction, not positional guessing")
    rows = []
    for offset, values in enumerate(matrix[header_row:], header_row + 1):
        padded = list(values) + [None] * max(0, len(headers) - len(values))
        if len(padded) > len(headers) and any(raw_text(v) for v in padded[len(headers):]):
            raise ValueError("Data extend beyond the declared header at source row " + str(offset))
        row = {h: raw_text(padded[i]) for i, h in enumerate(headers)}
        if any(v != "" for v in row.values()):
            rows.append({"row": offset, "values": row,
                         "cells": {h: column_letter(i + 1) + str(offset) for i, h in enumerate(headers)}})
    if not rows:
        raise ValueError("No data rows after the selected header")
    return {"columns": headers, "rows": rows}


def load_table(source, root, sheet=None, header_row=1):
    """Read CSV/TSV, JSON records, or a real XLSX sheet with source locators.

    JSON rows use one-based array positions as `row`; their cell locator is a
    JSON Pointer. XLSX formulas are rejected unless the workbook supplies a
    cached numeric value, because this Skill never evaluates spreadsheet code.
    """
    path = inside(root, source["path"])
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        with path.open(encoding="utf-8-sig", newline="") as handle:
            matrix = list(csv.reader(handle, delimiter=delimiter))
        table = _rows_from_matrix(matrix, header_row)
        selected = sheet or path.name
    elif suffix == ".json":
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        if sheet:
            if not isinstance(value, dict) or sheet not in value:
                raise ValueError("JSON sheet/key not found: " + str(sheet))
            value = value[sheet]
        elif isinstance(value, dict) and isinstance(value.get("records"), list):
            value = value["records"]
        if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
            raise ValueError("JSON table must be an array of flat record objects")
        columns = []
        for record in value:
            for key in record:
                if key not in columns:
                    columns.append(key)
        if not columns or any(not isinstance(k, str) or not k for k in columns):
            raise ValueError("JSON records need nonempty string field names")
        rows = []
        for index, record in enumerate(value, 1):
            rows.append({"row": index,
                         "values": {c: raw_text(record.get(c)) for c in columns},
                         "cells": {c: "/" + str(index - 1) + "/" + c.replace("~", "~0").replace("/", "~1")
                                   for c in columns}})
        table = {"columns": columns, "rows": rows}
        selected = sheet or "records"
    elif suffix == ".xlsx":
        try:
            import openpyxl
        except ImportError as exc:
            raise ValueError("XLSX input requires host-installed openpyxl") from exc
        # Keep formulas and cached values separate; never execute formulas.
        formula_book = openpyxl.load_workbook(path, read_only=True, data_only=False)
        value_book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            if sheet is None:
                if len(formula_book.sheetnames) != 1:
                    raise ValueError("Multi-sheet XLSX requires an explicit sheet name")
                selected = formula_book.sheetnames[0]
            else:
                selected = sheet
            if selected not in formula_book.sheetnames:
                raise ValueError("XLSX sheet not found: " + str(selected))
            formula_ws = formula_book[selected]
            value_ws = value_book[selected]
            matrix, formulas = [], {}
            for row_index, (frow, vrow) in enumerate(zip(formula_ws.iter_rows(), value_ws.iter_rows()), 1):
                values = []
                for col_index, (fc, vc) in enumerate(zip(frow, vrow), 1):
                    value = vc.value if isinstance(fc.value, str) and fc.value.startswith("=") else fc.value
                    if isinstance(fc.value, str) and fc.value.startswith("="):
                        if vc.value is None:
                            raise ValueError("XLSX formula has no cached value at " + selected + "!" +
                                             column_letter(col_index) + str(row_index) + "; formulas are never evaluated or treated as NA")
                        formulas[column_letter(col_index) + str(row_index)] = fc.value
                    values.append(value)
                matrix.append(values)
            table = _rows_from_matrix(matrix, header_row)
            table["formulas"] = formulas
        finally:
            formula_book.close()
            value_book.close()
    else:
        raise ValueError("Supported source tables: .csv, .tsv, .json records, .xlsx; got " + suffix)
    table.update(path=path, source_id=source["id"], sheet=selected)
    return table


def numeric(raw, missing_tokens, locator):
    """Parse a complete numeric cell; NA is not zero and units are not guessed."""
    if raw is None or raw in missing_tokens:
        return None
    if not isinstance(raw, str):
        raw = raw_text(raw)
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ValueError("Non-numeric value at " + locator + ": " + repr(raw) +
                         "; select a numeric source column or define a source-backed cell correction") from exc
    if not math.isfinite(value):
        raise ValueError("Nonfinite numeric value at " + locator + ": " + repr(raw))
    return value
