"""The reconciliation report: everything a person needs to check the run without opening code."""
import json
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

FONT = "Arial"
HEAD_FILL = PatternFill("solid", fgColor="24473A")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")


def _num(d):
    if d is None:
        return None
    d = Decimal(d)
    return int(d) if d == d.to_integral_value() else float(d)


def _sheet(wb, title, header, rows, widths=None, wrap=(), input_cols=()):
    ws = wb.create_sheet(title)
    ws.append(header)
    for r in rows:
        ws.append(r)
    for c in ws[1]:
        c.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
        c.fill = HEAD_FILL
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.font = Font(name=FONT, size=10)
            c.alignment = Alignment(vertical="top", wrap_text=(c.column - 1) in wrap)
            if (c.column - 1) in input_cols:
                c.fill = INPUT_FILL
    for i, h in enumerate(header):
        w = (widths or {}).get(i, min(max(len(str(h)) + 2, 12), 40))
        ws.column_dimensions[get_column_letter(i + 1)].width = w
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = ws.dimensions
    return ws


def _cands(cs):
    return "\n".join(f"{c.row.key} | {c.row.name} | {c.row.pack_label} | {c.score:.0%}"
                     + (f" | {c.note}" if c.note else "") for c in cs)


def build_report(path, summary, outcomes, catalogue_rows, touched_keys, dq_items, dry_run):
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"

    rows = [("Run", summary["run_id"] + ("  (DRY RUN - no product file written)" if dry_run else "")),
            ("Product file", summary["product_file"]), ("Farmer extract", summary["farmer_file"]),
            ("Updated product file", summary.get("output_file") or "-")]
    rows.append(("", ""))
    for k, v in summary["counts"].items():
        rows.append((k, v))
    rows += [("", ""), ("How to read this workbook", ""),
             ("Applied Changes", "every cell that was changed: old value, new value, which farmer line, how it matched"),
             ("Needs Review", "lines that were NOT (or only partly) applied because a person should decide"),
             ("Unmatched", "farmer products with no counterpart in the catalogue"),
             ("Catalogue Not In Extract", "catalogue rows the farmer file did not mention (left untouched)"),
             ("Data Quality", "blank, unreadable or inconsistent values found in either file"),
             ("To resolve an item", "type the item_code (or id) of the right product in 'Chosen key (fill in)' on "
                                    "Needs Review / Unmatched, then run:  python -m product_sync --learn <this report> "
                                    "--product <product file>. The mapping is remembered for future runs.")]
    for r in rows:
        ws.append(list(r))
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 110
    for row in ws.iter_rows():
        for c in row:
            c.font = Font(name=FONT, size=10, bold=(c.column == 1 and bool(c.value)))
            c.alignment = Alignment(wrap_text=True, vertical="top")

    changes = []
    for o in outcomes:
        for ch in o.changes:
            changes.append([ch.row.excel_row, ch.row.item_code or ch.row.key, ch.row.product_id, ch.row.name,
                            ch.row.pack_label, {"sale_price": "Sale Price", "mrp": "MRP", "stock": "Stock"}[ch.field],
                            _num(ch.old), _num(ch.new), ch.farmer_rows, o.match.method, round(o.match.score, 3),
                            " | ".join(o.notes)])
    _sheet(wb, "Applied Changes",
           ["Excel row", "Item code", "Product id", "Catalogue product", "Pack", "Field", "Old value", "New value",
            "Farmer line", "Match method", "Match score", "Notes"],
           changes, widths={3: 38, 11: 12, 8: 22, 11: 70}, wrap=(3, 11))

    review, unmatched = [], []
    for o in outcomes:
        l = o.line
        base = [l.name, l.category, _num(l.ordered), _num(l.delivered), l.unit_raw, _num(l.pack_size),
                _num(l.sale_price), _num(l.mrp), l.where]
        if o.status in ("REVIEW", "PARTIAL"):
            held = "NOT APPLIED" if o.status == "REVIEW" else "PARTLY APPLIED"
            sug = o.match.suggestion
            review.append(base + [held, o.reason, _cands(o.match.candidates),
                                  f"{sug.key} ({sug.pack_label})" if sug else "", o.ai_suggestion, None,
                                  " | ".join(o.notes)])
        elif o.status in ("UNMATCHED", "SKIPPED"):
            unmatched.append(base + [o.reason, _cands(o.match.candidates), o.ai_suggestion, None,
                                     " | ".join(o.notes)])
    common = ["Farmer product name", "Category", "Ordered", "Delivered", "Unit", "Pack size", "Sale price", "MRP",
              "Farmer line"]
    _sheet(wb, "Needs Review", common + ["Status", "Why", "Candidates (key | product | pack | score)",
                                         "Rule-based suggestion", "AI suggestion (unverified)",
                                         "Chosen key (fill in)", "Other notes"],
           review, widths={0: 26, 8: 24, 9: 16, 10: 55, 11: 60, 12: 22, 13: 45, 14: 20, 15: 50}, wrap=(10, 11, 13, 15),
           input_cols=(14,))
    _sheet(wb, "Unmatched", common + ["Why", "Closest catalogue rows (key | product | pack | score)",
                                      "AI suggestion (unverified)", "Chosen key (fill in)", "Other notes"],
           unmatched, widths={0: 26, 8: 24, 9: 45, 10: 60, 11: 45, 12: 20, 13: 50}, wrap=(9, 10, 11, 13), input_cols=(12,))

    rest = [[r.excel_row, r.item_code or r.key, r.product_id, r.name, r.pack_label, _num(r.sale_price), _num(r.mrp),
             _num(r.stock)] for r in catalogue_rows if r.key not in touched_keys]
    _sheet(wb, "Catalogue Not In Extract",
           ["Excel row", "Item code", "Product id", "Catalogue product", "Pack", "Sale price", "MRP", "Stock"],
           rest, widths={3: 40})
    _sheet(wb, "Data Quality", ["Where", "File", "Issue"], dq_items, widths={0: 28, 1: 12, 2: 120}, wrap=(2,))
    wb.save(path)


def write_summary_json(path, summary):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, default=str)
