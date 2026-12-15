#!/usr/bin/env python3
"""Query the real source-cell ↔ data-key ↔ SVG-mark indexes."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", required=True, help="Generated data_map.json")
    direction = parser.add_mutually_exclusive_group(required=True)
    direction.add_argument("--mark", help="Exact SVG mark/segment/missing-indicator ID")
    direction.add_argument("--cell", help="Exact index key: source_id|sheet|cell, or sheet!cell when unique")
    args = parser.parse_args()
    mapping = json.loads(Path(args.map).read_text(encoding="utf-8"))
    records = {r["data_key"]: r for r in mapping.get("records", [])}
    if args.mark:
        key = mapping.get("mark_to_data_key", {}).get(args.mark)
        keys=mapping.get("mark_to_data_keys",{}).get(args.mark,[key] if key else [])
        for segment in mapping.get("segments",[]):
            if segment["segment_id"]==args.mark:
                keys=[segment["from"],segment["to"]]
                break
        key=keys[0] if len(keys)==1 else None
        result = {"query": {"mark": args.mark}, "found": bool(keys), "data_key": key,
                  "record": records.get(key),"data_keys":keys,"records":[records[k] for k in keys]}
    else:
        key = args.cell if args.cell in mapping.get("source_cell_to_marks", {}) else None
        if key is None:
            matches = [k for k in mapping.get("source_cell_to_marks", {}) if
                       k.split("|", 2)[-1] == args.cell or
                       k.split("|", 1)[-1].replace("|", "!", 1) == args.cell]
            if len(matches) == 1:
                key = matches[0]
            elif len(matches) > 1:
                result = {"query": {"cell": args.cell}, "found": False, "error": "ambiguous cell; use full source_id|sheet|cell",
                          "matches": matches}
                print(json.dumps(result, ensure_ascii=False, indent=2))
                raise SystemExit(2)
        marks = mapping.get("source_cell_to_marks", {}).get(key) if key else None
        result = {"query": {"cell": args.cell}, "found": key is not None, "index_key": key, "mark_ids": marks,
                  "records": [r for r in mapping.get("records", []) if
                              key and any("|".join([r["source_id"], r["sheet"], c["cell"]]) == key for c in r.get("cells", {}).values())]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["found"] else 1)


if __name__ == "__main__":
    main()
